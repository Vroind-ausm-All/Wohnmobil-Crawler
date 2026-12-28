"""Plattform-Datenbank (P8b-02, ADR-074): Kundenverzeichnis – Status, Hostnamen, Tarif, Zustimmungen. **Keine Fachdaten** (ADR-033).

``mandanten/plattform.sqlite`` liegt neben den Mandantenordnern, zu denen sie gehört. Die laufende App findet darüber neue Mandanten ohne
Neustart. Name und Hostnamen stammen aus ``mandant.yaml``; ``abgleich`` überträgt sie beim Start und per ``scout.py mandant abgleich``.
Die Mandantenordner werden dabei nur gelesen. Ein Kunde ohne Ordner behält seinen Eintrag, gibt aber seine Hostnamen frei.
"""
from __future__ import annotations

import contextlib
import logging
import os
import secrets
import sqlite3
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from . import mandanten
from .sicherung import SicherungsFehler, sichere

log = logging.getLogger("scout.plattform")

DATEI = "plattform.sqlite"
SICHERUNGEN = "_sicherungen"            # im Mandantenordner; keine gültige Kennung, also nie mit einem Mandanten zu verwechseln
WARTET, TEST, AKTIV, UEBERFAELLIG = "wartet", "test", "aktiv", "ueberfaellig"
GESPERRT, GEKUENDIGT, GELOESCHT = "gesperrt", "gekuendigt", "geloescht"      # die ersten beiden: nur lesen; „gekuendigt“: Vertrag beendet
STATUS = (WARTET, TEST, AKTIV, UEBERFAELLIG, GESPERRT, GEKUENDIGT, GELOESCHT)
SCHREIBBAR = (TEST, AKTIV, UEBERFAELLIG)
BEDIENT = (*SCHREIBBAR, GESPERRT, GEKUENDIGT)
# Erlaubte Wechsel (P8c-02, ADR-080); gelöscht ist endgültig
UEBERGAENGE = {WARTET: (TEST, AKTIV), TEST: (AKTIV, GESPERRT, GEKUENDIGT), AKTIV: (UEBERFAELLIG, GESPERRT, GEKUENDIGT),
               UEBERFAELLIG: (AKTIV, GESPERRT, GEKUENDIGT), GESPERRT: (TEST, AKTIV, GEKUENDIGT), GEKUENDIGT: (AKTIV, GELOESCHT), GELOESCHT: ()}
KOMMANDOZEILE = "Kommandozeile"         # „wer“ im Protokoll, wenn die Aktion nicht aus der Betreiber-Verwaltung kommt
ANLAGE = "anlage"                       # Anlegen begonnen, Ordner noch nicht bestätigt – nur intern; nach einem Abbruch „anlegen“ wiederholen
# Nie als Kennung (= Subdomain) für neue Kunden: Adressen der Plattform, der Technik und solche, die nach dem Betreiber aussehen
RESERVIERT = frozenset("""admin administrator api app autoconfig autodiscover betrieb betreiber blog cdn dev dns eingang email en de ftp help hilfe
    host hostmaster imap info intern kontakt konto kunde kunden localhost login mail mandant mandanten mx ns ns1 ns2 plattform pop pop3 portal
    postmaster rechnung registrieren registrierung root scout security server service shop smtp ssl staging static status support system test
    verkauf verkaufen webmail webmaster www zahlung""".split())
# Schritt n bringt das Schema auf Version n (PRAGMA user_version); vor jedem Schritt an einer bestehenden Datei: Sicherung
SCHRITTE = {
    1: ("CREATE TABLE kunden (kennung TEXT PRIMARY KEY, name TEXT NOT NULL, status TEXT NOT NULL, tarif TEXT, angelegt TEXT NOT NULL, "
        "geaendert TEXT NOT NULL)",
        "CREATE TABLE hostnamen (host TEXT PRIMARY KEY, kennung TEXT NOT NULL REFERENCES kunden(kennung))",
        "CREATE TABLE zustimmungen (id INTEGER PRIMARY KEY, kennung TEXT NOT NULL REFERENCES kunden(kennung), dokument TEXT NOT NULL, "
        "version TEXT NOT NULL, nutzer TEXT NOT NULL, zeit TEXT NOT NULL)"),
    # Registrierungen (P8b-03): je E-Mail-Adresse höchstens ein bestätigter oder freigegebener Antrag, je Kennung höchstens einer
    2: ("CREATE TABLE registrierungen (id INTEGER PRIMARY KEY AUTOINCREMENT, firma TEXT NOT NULL, name TEXT NOT NULL, "
        "email TEXT NOT NULL COLLATE NOCASE, passwort_hash TEXT, token_hash TEXT UNIQUE, status TEXT NOT NULL, kennung TEXT UNIQUE, "
        "agb TEXT NOT NULL, av TEXT NOT NULL, erstellt TEXT NOT NULL, ablauf TEXT NOT NULL, bestaetigt TEXT, entschieden TEXT)",
        "CREATE UNIQUE INDEX registrierung_email ON registrierungen(email) WHERE status IN ('bestaetigt', 'freigegeben')"),
    # Betreiber-Verwaltung (P8b-07): eigene Zugänge, Protokoll jeder Aktion (nur anfügbar)
    3: ("CREATE TABLE betreiber (name TEXT PRIMARY KEY COLLATE NOCASE, passwort_hash TEXT NOT NULL, geaendert TEXT NOT NULL)",
        "CREATE TABLE protokoll (id INTEGER PRIMARY KEY AUTOINCREMENT, zeit TEXT NOT NULL, wer TEXT NOT NULL, aktion TEXT NOT NULL, objekt TEXT)",
        "CREATE TRIGGER protokoll_nur_anfuegen_u BEFORE UPDATE ON protokoll BEGIN SELECT RAISE(ABORT, 'Protokoll ist nur anfügbar'); END",
        "CREATE TRIGGER protokoll_nur_anfuegen_d BEFORE DELETE ON protokoll BEGIN SELECT RAISE(ABORT, 'Protokoll ist nur anfügbar'); END"),
    # Lebenszyklus (P8c-02): ``frist`` = Ende von Testzeit, Zahlungsfrist oder Nur-Lesen-Zeit je nach Status; ``ende_am`` = letzter
    # Vertragstag, ``ende_von`` = wer gekündigt hat (der Kunde nimmt nur seine eigene Kündigung zurück)
    4: ("ALTER TABLE kunden ADD COLUMN frist TEXT", "ALTER TABLE kunden ADD COLUMN ende_am TEXT",
        "ALTER TABLE kunden ADD COLUMN ende_von TEXT", "ALTER TABLE kunden ADD COLUMN export_am TEXT",
        "ALTER TABLE kunden ADD COLUMN geloescht_am TEXT"),
    # Bezahlung (P8c-03, ``zahlung.py``): nur Kennungen und Status von Stripe, keine Zahlungsdaten. ``sperrgrund`` „zahlung“: Eine eingegangene
    # Zahlung hebt nur diese Sperre auf, nie eine des Betreibers
    5: ("ALTER TABLE kunden ADD COLUMN sperrgrund TEXT",
        "CREATE TABLE zahlungen (kennung TEXT PRIMARY KEY REFERENCES kunden(kennung), stripe_kunde TEXT NOT NULL UNIQUE, stripe_abo TEXT, "
        "abo_status TEXT, abo_tarif TEXT, abo_anzahl INTEGER, art TEXT, bis TEXT, ende INTEGER, ende_gesetzt INTEGER, sitzung TEXT, "
        "neu_bestellt INTEGER NOT NULL DEFAULT 0, stand REAL)"),
}
SCHEMA = max(SCHRITTE)


def _jetzt() -> str:
    return datetime.now().isoformat(timespec="seconds")


class StatusKonflikt(mandanten.MandantenFehler):
    """Der Kunde hat inzwischen einen anderen Status."""


class Plattform:
    """Je Zugriff eine eigene, kurze Verbindung – App und Kommandozeile dürfen gleichzeitig zugreifen."""

    def __init__(self, grund_cfg: dict, basis: Path):
        self.cfg, self.basis = grund_cfg, basis
        self.wurzel = mandanten.wurzel(grund_cfg, basis)
        self.pfad = self.wurzel / DATEI

    # ---------- Verbindung und Schema ----------
    @contextlib.contextmanager
    def db(self, schreiben: bool = False, wartezeit: float = 5):
        con = None
        try:
            if not self.pfad.exists():
                self._neue_datei()
            con = sqlite3.connect(self.pfad, timeout=wartezeit, isolation_level=None)
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA foreign_keys=ON")
            con.execute("PRAGMA secure_delete=ON")               # gelöschte Anträge und Passwort-Hashes nicht in freien Seiten lassen
            self._migriere(con)
            if schreiben:
                con.execute("BEGIN IMMEDIATE")
            yield con
            if schreiben:
                con.execute("COMMIT")
        except (sqlite3.Error, SicherungsFehler, OSError) as e:
            raise mandanten.MandantenFehler(f"Plattform-Datenbank {self.pfad}: {e}") from e
        finally:
            if con is not None:
                if con.in_transaction:
                    con.execute("ROLLBACK")
                con.close()

    def _neue_datei(self) -> None:
        """Fertig vorbereitet an ihren Platz gestellt: Eine vorhandene leere Datei ist deshalb immer ein Schaden, nie ein Neuanfang."""
        self.wurzel.mkdir(parents=True, exist_ok=True)
        teil = self.wurzel / f".{DATEI}.{secrets.token_hex(6)}.teil"
        os.close(os.open(teil, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        try:
            con = sqlite3.connect(teil, isolation_level=None)
            try:
                self._schritte(con)
            finally:
                con.close()
            with contextlib.suppress(FileExistsError):           # ein anderer Prozess war schneller
                os.link(teil, self.pfad)
        finally:
            teil.unlink(missing_ok=True)

    @staticmethod
    def _schritte(con: sqlite3.Connection) -> None:
        con.execute("BEGIN IMMEDIATE")
        for n in range(con.execute("PRAGMA user_version").fetchone()[0] + 1, SCHEMA + 1):   # unter der Sperre gelesen
            for sql in SCHRITTE[n]:
                con.execute(sql)
            con.execute(f"PRAGMA user_version={n}")
        con.execute("COMMIT")

    def _migriere(self, con: sqlite3.Connection) -> None:
        v = con.execute("PRAGMA user_version").fetchone()[0]
        if v == SCHEMA:
            return
        if v > SCHEMA:
            raise mandanten.MandantenFehler(f"{self.pfad} hat Version {v}, dieses Programm kennt nur {SCHEMA} – bitte das Programm aktualisieren")
        if v == 0:
            raise mandanten.MandantenFehler(f"{self.pfad} ist leer oder kein Kundenverzeichnis – bitte aus {self.wurzel / SICHERUNGEN} zurückspielen")
        self.sichere(f"vor-v{SCHEMA}", aufraeumen=False)         # öffnen mehrere Prozesse zugleich, verdrängten ihre Kopien sonst ältere
        self._schritte(con)

    def sichere(self, zusatz: str = "", aufraeumen: bool = True) -> Path:
        return sichere(self.pfad, self.wurzel / SICHERUNGEN, zusatz=zusatz, aufraeumen=aufraeumen)

    # ---------- Lesen ----------
    def kunden(self) -> dict[str, dict]:
        if not self.pfad.exists():
            return {}
        with self.db() as con:
            return {r["kennung"]: dict(r) for r in con.execute("SELECT * FROM kunden ORDER BY kennung")}

    def hostnamen(self) -> dict[str, list[str]]:
        if not self.pfad.exists():
            return {}
        erg: dict[str, list[str]] = {}
        with self.db() as con:
            for r in con.execute("SELECT host, kennung FROM hostnamen ORDER BY host"):
                erg.setdefault(r["kennung"], []).append(r["host"])
        return erg

    def kunde(self, kennung: str) -> dict | None:
        if not self.pfad.exists():
            raise mandanten.MandantenFehler(f"{self.pfad} fehlt")
        with self.db(wartezeit=0.3) as con:
            r = con.execute("SELECT * FROM kunden WHERE kennung=?", (kennung,)).fetchone()
        return dict(r) if r else None

    def status(self, kennung: str) -> str | None:
        if not self.pfad.exists():
            raise mandanten.MandantenFehler(f"{self.pfad} fehlt")
        with self.db(wartezeit=0.3) as con:
            r = con.execute("SELECT status FROM kunden WHERE kennung=?", (kennung,)).fetchone()
        return r[0] if r else None

    def bedienter_mandant(self, host: str) -> tuple[str, bool] | None:
        """(Kennung, nur lesen) zum Hostnamen, nur für Kunden, die bedient werden."""
        if not self.pfad.exists():
            raise mandanten.MandantenFehler(f"{self.pfad} fehlt")
        with self.db(wartezeit=0.3) as con:                     # läuft bei jeder Anfrage
            r = con.execute("SELECT kennung, status FROM hostnamen JOIN kunden USING (kennung) WHERE host=?", (host,)).fetchone()
        return (r["kennung"], r["status"] not in SCHREIBBAR) if r and r["status"] in BEDIENT else None

    # ---------- Abgleich mit den Mandantenordnern ----------
    def abgleich(self, streng: bool = True) -> dict:
        """Neue Ordner aufnehmen (Status „aktiv“), Name und Hostnamen übernehmen. Ohne Unterschied wird nichts geschrieben.

        ``streng``: ein fehlerhafter Mandant bricht ab (Start). Sonst bleibt sein bisheriger Eintrag stehen und er wird gemeldet –
        ein kaputter Mandant soll das Anlegen eines anderen nicht verhindern. Doppelte Hostnamen brechen immer ab."""
        with self.db() as con:
            neu, umbenannt, weg, dazu, ohne_ordner, fehler = self._unterschied(con, streng)
        if neu or umbenannt or weg or dazu:
            with self.db(schreiben=True) as con:
                # Ordner unter der Schreibsperre neu lesen: Sonst gälte ein gerade angelegter Mandant als „ohne Ordner“ und verlöre seinen Host
                neu, umbenannt, weg, dazu, ohne_ordner, fehler = self._unterschied(con, streng)
                if umbenannt or weg:                             # bestehende Einträge ändern sich: Stand davor sichern
                    self.sichere("vor-abgleich")
                z = _jetzt()
                con.executemany("INSERT INTO kunden (kennung, name, status, angelegt, geaendert) VALUES (?,?,?,?,?)",
                                [(k, n, AKTIV, z, z) for k, n in neu.items()])
                con.executemany("UPDATE kunden SET name=?, geaendert=? WHERE kennung=?", [(n, z, k) for k, n in umbenannt.items()])
                con.executemany("DELETE FROM hostnamen WHERE host=?", [(h,) for h in weg])
                con.executemany("INSERT INTO hostnamen (host, kennung) VALUES (?,?)", list(dazu.items()))
        for k in ohne_ordner:
            log.warning("Kunde „%s“ steht in der Plattform-Datenbank, sein Ordner fehlt – er wird nicht bedient", k)
        for k, grund in fehler.items():
            log.warning("Mandant „%s“ nicht abgeglichen: %s", k, grund)
        return {"neu": sorted(neu), "geaendert": sorted((set(umbenannt) | set(weg.values()) | set(dazu.values())) - set(neu) - set(ohne_ordner)),
                "ohne_ordner": ohne_ordner, "fehler": fehler}

    def _unterschied(self, con: sqlite3.Connection, streng: bool) -> tuple[dict, dict, dict, dict, list, dict]:
        """(neue Kunden, neue Namen, Hostnamen weg, Hostnamen dazu, Kunden ohne Ordner, fehlerhafte Mandanten)"""
        soll, fehler = {}, {}
        if streng:
            soll = {m["mandant"]["kennung"]: m for m in mandanten.alle(self.cfg, self.basis)}
        else:
            for k in mandanten.kennungen(self.cfg, self.basis):
                try:
                    m = mandanten.mandant_cfg(self.cfg, self.basis, k)
                    if not mandanten.hosts(m):
                        raise mandanten.MandantenFehler("keine Adresse (mandant.yaml → app → oeffentliche_url)")
                    soll[k] = m
                except Exception as e:  # noqa: BLE001 – ``abgleich`` meldet es
                    fehler[k] = str(e)
        for r in con.execute("SELECT kennung FROM kunden WHERE status=?", (ANLAGE,)):
            soll.pop(r[0], None)                                 # gehört dem laufenden (oder abgebrochenen) „anlegen“
            fehler[r[0]] = f"Anlegen nicht abgeschlossen – wiederholen mit: python scout.py mandant anlegen {r[0]} …"
        kunden = {r["kennung"]: r["name"] for r in con.execute("SELECT kennung, name FROM kunden")}
        geloescht = {r[0] for r in con.execute("SELECT kennung FROM kunden WHERE status=?", (GELOESCHT,))}
        for k in geloescht:
            soll.pop(k, None)                                    # Ordner noch oder wieder da (Rückspielen): nie wieder bedienen
        hosts = {r["host"]: r["kennung"] for r in con.execute("SELECT host, kennung FROM hostnamen")}
        namen = {k: m["mandant"]["name"] for k, m in soll.items()}
        neu_hosts = {h: k for h, k in hosts.items() if k in fehler}                 # fehlerhafte behalten ihre Hostnamen
        for k, m in soll.items():
            for h in mandanten.hosts(m):
                if h in neu_hosts:
                    raise mandanten.MandantenFehler(f"Hostname {h} gehört zu „{neu_hosts[h]}“ und „{k}“ – jeder Hostname nur einmal")
                neu_hosts[h] = k
        return ({k: n for k, n in namen.items() if k not in kunden},
                {k: n for k, n in namen.items() if k in kunden and kunden[k] != n},
                {h: k for h, k in hosts.items() if neu_hosts.get(h) != k},
                {h: k for h, k in neu_hosts.items() if hosts.get(h) != k},
                sorted(set(kunden) - set(namen) - set(fehler) - geloescht), fehler)

    # ---------- Ändern ----------
    def anlegen(self, kennung: str, name: str, url: str, status: str = AKTIV) -> Path:
        """Mandant anlegen – mit „aktiv“ sofort erreichbar. Erst wird der Kunde als „anlage“ eingetragen, dann der Ordner geschrieben, zuletzt
        der Status gesetzt: Bricht es dazwischen ab, ist der Kunde nie versehentlich freigeschaltet und ``anlegen`` lässt sich wiederholen."""
        self._pruefe_status(status)
        ziel = mandanten.ordner(self.cfg, self.basis, kennung)               # prüft die Kennung
        teile = urlparse(url or "")
        host, z = teile.netloc.lower(), _jetzt()
        if teile.scheme != "https" or not host:
            raise mandanten.MandantenFehler("Adresse als https://… angeben (ein eigener Hostname je Mandant)")
        self.pruefe_kennung(kennung)
        self.abgleich(streng=False)
        with self.db(schreiben=True) as con:
            da = con.execute("SELECT status FROM kunden WHERE kennung=?", (kennung,)).fetchone()
            if da and da[0] != ANLAGE:
                raise mandanten.MandantenFehler(f"Mandant „{kennung}“ gibt es schon oder die Kennung war schon vergeben")
            if r := con.execute("SELECT kennung FROM hostnamen WHERE host=? AND kennung<>?", (host, kennung)).fetchone():
                raise mandanten.MandantenFehler(f"Hostname {host} gehört schon zu „{r[0]}“ – jeder Hostname nur einmal")
            con.execute("DELETE FROM hostnamen WHERE kennung=?", (kennung,))
            con.execute("INSERT INTO kunden (kennung, name, status, angelegt, geaendert) VALUES (?,?,?,?,?) "
                        "ON CONFLICT(kennung) DO UPDATE SET name=excluded.name", (kennung, name or kennung, ANLAGE, z, z))
            con.execute("INSERT INTO hostnamen (host, kennung) VALUES (?,?)", (host, kennung))
        try:
            with self.db(schreiben=True) as con:                             # zwei gleichzeitige Versuche nacheinander
                if not con.execute("SELECT 1 FROM kunden JOIN hostnamen USING (kennung) WHERE kennung=? AND status=? AND host=?",
                                   (kennung, ANLAGE, host)).fetchone():
                    raise mandanten.MandantenFehler(f"Mandant „{kennung}“ wird gerade von anderer Stelle angelegt")
                if not (ziel / "mandant.yaml").exists():
                    mandanten.anlegen(self.cfg, self.basis, kennung, name, url)
                elif mandanten.hosts(mandanten.mandant_cfg(self.cfg, self.basis, kennung)) != {host}:
                    raise mandanten.MandantenFehler(f"{ziel} gibt es schon mit einer anderen Adresse")
                con.execute("UPDATE kunden SET status=?, geaendert=? WHERE kennung=?", (status, _jetzt(), kennung))
                if status == AKTIV:                                          # „wartet“ gehört zu einer Freischaltung, die selbst protokolliert
                    self.protokolliere(con, KOMMANDOZEILE, "angelegt", kennung)
        except Exception:
            if not (ziel / "mandant.yaml").exists():                          # nichts entstanden: Kennung und Adresse wieder freigeben
                with contextlib.suppress(mandanten.MandantenFehler), self.db(schreiben=True) as con:
                    con.execute("DELETE FROM hostnamen WHERE kennung IN (SELECT kennung FROM kunden WHERE kennung=? AND status=?)", (kennung, ANLAGE))
                    con.execute("DELETE FROM kunden WHERE kennung=? AND status=?", (kennung, ANLAGE))
            raise
        return ziel

    @staticmethod
    def pruefe_kennung(kennung: str) -> None:
        if kennung in RESERVIERT or kennung.startswith("xn--") or kennung.endswith("-"):
            raise mandanten.MandantenFehler(f"Kennung „{kennung}“ ist reserviert oder als Adresse nicht möglich")

    @staticmethod
    def _pruefe_status(status: str) -> None:
        if status not in STATUS:
            raise mandanten.MandantenFehler(f"Unbekannter Status {status!r} – möglich: {', '.join(STATUS)}")

    def status_setzen(self, kennung: str, status: str) -> None:
        self._pruefe_status(status)
        with self.db(schreiben=True) as con:
            if not con.execute("UPDATE kunden SET status=?, geaendert=? WHERE kennung=?", (status, _jetzt(), kennung)).rowcount:
                raise mandanten.MandantenFehler(f"Mandant „{kennung}“ unbekannt")

    def wechseln(self, kennung: str, von: str, nach: str, wer: str, aktion: str | None = None, erwartet: dict | None = None,
                 **felder) -> None:
        """Statuswechsel: nur erlaubte (``UEBERGAENGE``) und nur vom erwarteten Status aus, mit Protokoll in derselben Transaktion. Wirkt ab
        der nächsten Anfrage. ``felder``: weitere Spalten (frist, ende_am, …), die mit dem Wechsel gelten;
        ``erwartet``: Spalten, die noch diesen Wert haben müssen (gleichzeitige Kündigung oder Rücknahme)."""
        if nach not in UEBERGAENGE.get(von, ()):
            raise mandanten.MandantenFehler(f"Wechsel von „{von}“ zu „{nach}“ ist nicht möglich")
        with self.db(schreiben=True) as con:
            r = con.execute("SELECT * FROM kunden WHERE kennung=?", (kennung,)).fetchone()
            if not r:
                raise mandanten.MandantenFehler(f"Mandant „{kennung}“ unbekannt")
            if r["status"] != von:
                raise StatusKonflikt(f"Kunde „{kennung}“ ist „{r['status']}“, nicht „{von}“ – bitte neu laden")
            if any(r[f] != w for f, w in (erwartet or {}).items()):
                raise StatusKonflikt(f"Kunde „{kennung}“ wurde gleichzeitig geändert – bitte neu laden")
            self.aendern(con, kennung, status=nach, **felder)
            self.protokolliere(con, wer, aktion or ("gesperrt" if nach == GESPERRT else "entsperrt"), kennung)
        log.info("Kunde „%s“: %s → %s", kennung, von, nach)

    @staticmethod
    def aendern(con: sqlite3.Connection, kennung: str, **felder) -> None:
        """Spalten eines Kunden setzen (Namen kommen nur aus dem Programm)."""
        felder["geaendert"] = _jetzt()
        con.execute(f"UPDATE kunden SET {', '.join(f'{f}=?' for f in felder)} WHERE kennung=?", (*felder.values(), kennung))

    # ---------- Protokoll der Betreiber-Aktionen (P8b-07) ----------
    @staticmethod
    def protokolliere(con: sqlite3.Connection, wer: str, aktion: str, objekt: str | None = None) -> None:
        """In der laufenden Transaktion: ohne Eintrag keine Aktion. ``objekt`` ist Kennung oder Nummer, nie Angaben des Kunden."""
        con.execute("INSERT INTO protokoll (zeit, wer, aktion, objekt) VALUES (?,?,?,?)", (_jetzt(), wer, aktion, objekt))

    def protokoll(self, limit: int = 100) -> list[dict]:
        if not self.pfad.exists():
            return []
        with self.db() as con:
            return [dict(r) for r in con.execute("SELECT zeit, wer, aktion, objekt FROM protokoll ORDER BY id DESC LIMIT ?", (limit,))]

    def zustimmung_merken(self, kennung: str, dokument: str, version: str, nutzer: str) -> None:
        """Zustimmung zu AGB/AV-Vertrag mit Fassung (P8b-03); Einträge werden nur ergänzt, nie geändert."""
        with self.db(schreiben=True) as con:
            con.execute("INSERT INTO zustimmungen (kennung, dokument, version, nutzer, zeit) VALUES (?,?,?,?,?)",
                        (kennung, dokument, version, nutzer, _jetzt()))

    def zustimmen(self, kennung: str, fassungen: dict[str, str], nutzer: str) -> None:
        """Mehrere Zustimmungen des Kunden mit Protokolleintrag, zusammen oder gar nicht (P8c-05)."""
        with self.db(schreiben=True) as con:
            z = _jetzt()
            con.executemany("INSERT INTO zustimmungen (kennung, dokument, version, nutzer, zeit) VALUES (?,?,?,?,?)",
                            [(kennung, dok, fassung, nutzer, z) for dok, fassung in fassungen.items()])
            self.protokolliere(con, "Kunde", "zustimmung", kennung)

    def zustimmungen(self, kennung: str) -> list[dict]:
        with self.db() as con:
            return [dict(r) for r in con.execute("SELECT dokument, version, nutzer, zeit FROM zustimmungen WHERE kennung=? ORDER BY id", (kennung,))]
