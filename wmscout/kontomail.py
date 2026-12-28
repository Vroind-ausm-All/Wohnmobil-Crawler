"""Konto-Mails der Plattform (P8b-01, ADR-073): Einladung, E-Mail-Bestätigung, Passwort zurücksetzen, Testmail.

Nur Mails an Nutzer der App – **nie an Verkäufer** (Regel 10); es gibt nur die festen Vorlagen aus ``vorlagen/konto_mails/``. Eine Anfrage
reiht die Mail nur ein (``Warteschlange.einreihen``, kein Netz); gesendet wird im Hintergrund über SMTP mit TLS, bei vorübergehenden
Fehlern mit wachsendem Abstand erneut. Zugangsdaten kommen nur aus Umgebungsvariablen.

Die Warteschlange (``daten/konto-mails.sqlite``, Rechte 600) enthält bis zum Versand Adresse und Einmal-Link. Danach werden beide gelöscht;
übrig bleiben Art, Zeitpunkte, Ergebnis und ein Hash der Adresse (Mengengrenze) für 30 Tage. Im Log stehen weder Adressen noch Links.
"""
from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import re
import secrets
import smtplib
import sqlite3
import ssl
import threading
import time
import unicodedata
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, formatdate
from pathlib import Path
from urllib.parse import urlparse

from jinja2 import Environment, FileSystemLoader, StrictUndefined

log = logging.getLogger("scout.kontomail")

DATEI = "konto-mails.sqlite"                         # unter daten/ der Plattform; bewusst nicht Teil der Sicherungen (enthält Einmal-Links)
ARTEN = {"einladung": 7 * 24, "bestaetigung": 24, "passwort": 1, "test": 1,
         "konto_vorhanden": 24, "freigeschaltet": 7 * 24, "registrierung_neu": 72, "geloescht": 7 * 24}  # Stunden, die Mail bzw. Link höchstens gilt
WARTEZEITEN = (60, 300, 900, 3600, 4 * 3600)         # Sekunden bis zum nächsten Versuch; danach gilt die Mail als fehlgeschlagen
HAENGT_NACH = 600                                    # „in Arbeit“ ohne Ergebnis (Prozess abgebrochen) → erneut versuchen
AUFBEWAHRUNG = 30 * 86400
MAX_JE_ADRESSE = 5                                   # Mails derselben Art an dieselbe Adresse in 24 h
MAX_JE_LAUF = 100
OFFEN, IN_ARBEIT, GESENDET, FEHLGESCHLAGEN, VERFALLEN = "offen", "in_arbeit", "gesendet", "fehlgeschlagen", "verfallen"
_ADRESSE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._%+-]{0,62}[A-Za-z0-9_%+-])?@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}")
_wecker = threading.Event()                          # neue Mail in diesem Prozess: Versand sofort statt beim nächsten Takt


class KontoMailFehler(ValueError):
    """Verständliche Meldung; es wurde nichts eingereiht bzw. gesendet."""


class Mengengrenze(KontoMailFehler):
    """Grenze des Absenders (Mandant bzw. Plattform) erreicht – anders als die Grenze je Empfängeradresse."""


@dataclass(frozen=True)
class Einstellungen:
    aktiv: bool
    server: str
    port: int
    sicherheit: str              # „starttls“ oder „ssl“ – unverschlüsselt gibt es nicht
    absender: str
    absender_name: str
    benutzer_variable: str
    passwort_variable: str
    max_je_tag: int              # je Mandant in 24 h


def adresse_pruefen(wert) -> str:
    a = str(wert or "").strip()
    if len(a) > 254 or ".." in a or not _ADRESSE.fullmatch(a):
        raise KontoMailFehler("Bitte eine gültige E-Mail-Adresse angeben")
    return a


def einstellungen(cfg: dict) -> Einstellungen:
    """``config.yaml → konto_mails`` geprüft; ausgeschaltet ist gültig."""
    p = cfg.get("konto_mails") or {}
    wo = "config.yaml → konto_mails"
    if not isinstance(p, dict):
        raise KontoMailFehler(f"{wo}: erwartet wird ein Abschnitt mit Einträgen")

    def zahl(name: str, standard: int, maxi: int) -> int:
        w = p.get(name, standard)
        if isinstance(w, bool) or not isinstance(w, int) or not 1 <= w <= maxi:
            raise KontoMailFehler(f"{wo} → {name}: ganze Zahl von 1 bis {maxi} erwartet")
        return w

    sicherheit = str(p.get("sicherheit") or "starttls").strip().lower()
    if sicherheit not in ("starttls", "ssl"):
        raise KontoMailFehler(f"{wo} → sicherheit: starttls oder ssl erwartet")
    e = Einstellungen(aktiv=p.get("aktiv") is True, server=str(p.get("server") or "").strip(), port=zahl("port", 587, 65535),
                      sicherheit=sicherheit, absender=str(p.get("absender") or "").strip(),
                      absender_name=_einzeilig(p.get("absender_name") or "Wohnmobil-Scout"),
                      benutzer_variable=str(p.get("benutzer_variable") or "SCOUT_KONTOMAIL_BENUTZER"),
                      passwort_variable=str(p.get("passwort_variable") or "SCOUT_KONTOMAIL_PASSWORT"),
                      max_je_tag=zahl("max_je_tag", 50, 10_000))
    for name in ("benutzer_variable", "passwort_variable"):
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{2,63}", getattr(e, name)):
            raise KontoMailFehler(f"{wo} → {name}: Name einer Umgebungsvariablen erwartet (kein Passwort eintragen)")
    if e.absender:
        try:
            adresse_pruefen(e.absender)
        except KontoMailFehler:
            raise KontoMailFehler(f"{wo} → absender: E-Mail-Adresse erwartet") from None
    if e.aktiv and not (e.server and e.absender):
        raise KontoMailFehler(f"{wo}: für aktiv: true werden server und absender gebraucht")
    return e


# ---------- Vorlagen ----------
def _einzeilig(wert, laenge: int = 80) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in str(wert or "")).split())[:laenge]


def anzeigetext(wert) -> str:
    """Namen und Firmen kommen von Nutzern: Sie dürfen in einer Mail der Plattform keine fremde Adresse als Link erscheinen lassen."""
    t = unicodedata.normalize("NFKC", _einzeilig(wert)).replace("\u3002", ".")       # auch „evil。com“ und „evil．com“
    t = re.sub(r"[/\\:@<>]+", " ", t)
    return " ".join(re.sub(r"\.(?=[^\W\d])", ". ", t).split())


def _link_pruefen(link: str) -> str:
    u = urlparse(link)
    if u.scheme != "https" or not u.hostname or "@" in u.netloc or re.search(r"\s", link) or len(link) > 1000:
        raise KontoMailFehler("Links in Konto-Mails brauchen eine öffentliche https-Adresse (config.yaml → app → oeffentliche_url)")
    return link


def erstelle(basis: Path, art: str, werte: dict) -> tuple[str, str]:
    """(Betreff, Text) aus ``vorlagen/konto_mails/<art>.txt``; die erste Zeile der Vorlage ist der Betreff."""
    if art not in ARTEN:
        raise KontoMailFehler(f"Unbekannte Konto-Mail: {art}")
    sauber = {k: _link_pruefen(str(v)) if k == "link" else anzeigetext(v) for k, v in werte.items()}
    env = Environment(loader=FileSystemLoader(str(basis / "vorlagen" / "konto_mails")), autoescape=False, undefined=StrictUndefined)  # nur Text
    kopf, _, text = env.get_template(f"{art}.txt").render(**sauber).partition("\n")
    return _einzeilig(kopf.removeprefix("Betreff:"), 200), text.strip() + "\n"


# ---------- Warteschlange ----------
class Warteschlange:
    """Je Zugriff eine eigene, kurze Verbindung – App-Anfragen, Versand-Thread und Kommandozeile dürfen gleichzeitig zugreifen."""

    def __init__(self, basis: Path, wartezeit: float = 5):
        self.basis, self.pfad, self.wartezeit = basis, basis / "daten" / DATEI, wartezeit

    @contextlib.contextmanager
    def _db(self):
        if not self.pfad.exists():
            self.pfad.parent.mkdir(parents=True, exist_ok=True)
            with contextlib.suppress(FileExistsError):
                os.close(os.open(self.pfad, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        con = sqlite3.connect(self.pfad, timeout=self.wartezeit, isolation_level=None)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA secure_delete=ON")               # Links und Adressen nicht in freien Seiten zurücklassen
            con.execute("CREATE TABLE IF NOT EXISTS konto_mails (id INTEGER PRIMARY KEY, art TEXT NOT NULL, mandant TEXT NOT NULL, "
                        "bezug TEXT NOT NULL, kopf_id TEXT NOT NULL, an TEXT, an_hash TEXT NOT NULL, betreff TEXT, text TEXT, "
                        "status TEXT NOT NULL, versuche INTEGER NOT NULL DEFAULT 0, "
                        "faellig REAL NOT NULL, gueltig_bis REAL NOT NULL, erstellt REAL NOT NULL, erledigt REAL, fehler TEXT)")
            con.execute("BEGIN IMMEDIATE")
            yield con
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise
        finally:
            con.close()

    def einreihen(self, art: str, an: str, werte: dict, mandant: str = "", max_je_tag: int = 50, bezug: str = "",
                  jetzt: float | None = None, max_je_adresse: int = MAX_JE_ADRESSE, je_stunde: bool = False) -> int:
        """Mail prüfen, aus der Vorlage erstellen und einreihen. ``KontoMailFehler`` bei falscher Adresse oder erreichter Mengengrenze.
        ``bezug`` (z. B. Nutzer-ID): eine noch nicht gesendete Mail derselben Art dazu wird ersetzt – ihr Link gilt nicht mehr.
        ``je_stunde``: Die Grenze je Adresse gilt je Stunde und Mandant statt je Tag und überall – für „Passwort vergessen“, das jeder auslösen
        kann: Fremde Anfragen sperren den Nutzer so höchstens so lange aus, wie die ihm dabei zugestellten Links gelten."""
        jetzt = time.time() if jetzt is None else jetzt
        an = adresse_pruefen(an)
        betreff, text = erstelle(self.basis, art, werte)
        h = hashlib.sha256(an.lower().encode()).hexdigest()
        with self._db() as con:
            seit = jetzt - 86400
            if con.execute("SELECT COUNT(*) FROM konto_mails WHERE mandant=? AND erstellt>?", (mandant, seit)).fetchone()[0] >= max_je_tag:
                raise Mengengrenze(f"Mehr als {max_je_tag} Mails in 24 Stunden sind nicht möglich")
            if con.execute("SELECT COUNT(*) FROM konto_mails WHERE an_hash=? AND art=? AND erstellt>? AND (mandant=? OR ?)",
                           (h, art, jetzt - 3600 if je_stunde else seit, mandant, not je_stunde)).fetchone()[0] >= max_je_adresse:
                raise KontoMailFehler(f"An diese Adresse gingen in {'einer Stunde' if je_stunde else '24 Stunden'} schon {max_je_adresse} Mails")
            if bezug:
                con.execute("UPDATE konto_mails SET status=?, erledigt=?, an=NULL, betreff=NULL, text=NULL WHERE status=? AND art=? AND mandant=? "
                            "AND bezug=?", (VERFALLEN, jetzt, OFFEN, art, mandant, bezug))
            nr = con.execute("INSERT INTO konto_mails (art, mandant, bezug, kopf_id, an, an_hash, betreff, text, status, faellig, gueltig_bis, erstellt) "
                             "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                             (art, mandant, bezug, secrets.token_hex(16), an, h, betreff, text, OFFEN, jetzt, jetzt + ARTEN[art] * 3600, jetzt)).lastrowid
        log.info("Konto-Mail %d (%s) eingereiht", nr, art)
        _wecker.set()
        return nr

    def vergessen(self, mandant: str) -> None:
        """Kunde gelöscht (P8b-08): keine Adressen, Links und Prüfwerte seiner Mails behalten."""
        if self.pfad.exists():
            with self._db() as con:
                con.execute("DELETE FROM konto_mails WHERE mandant IN (?, ?)", (mandant, f"{mandant}/passwort"))

    def leeren(self) -> None:
        """Versand ausgeschaltet: nichts mehr senden und keine Adressen und Links liegen lassen (QA M2)."""
        if self.pfad.exists():
            with self._db() as con:
                n = con.execute("DELETE FROM konto_mails").rowcount
            if n:
                log.info("Konto-Mails sind ausgeschaltet – Warteschlange geleert (%d Einträge)", n)

    def _naechste(self, jetzt: float) -> dict | None:
        """Aufräumen und die nächste fällige Mail für diesen Prozess reservieren."""
        with self._db() as con:
            con.execute("DELETE FROM konto_mails WHERE erledigt IS NOT NULL AND erledigt<?", (jetzt - AUFBEWAHRUNG,))
            con.execute("UPDATE konto_mails SET status=?, erledigt=?, an=NULL, betreff=NULL, text=NULL WHERE erledigt IS NULL AND gueltig_bis<=? "
                        "AND (status=? OR faellig<=?)", (VERFALLEN, jetzt, jetzt, OFFEN, jetzt))
            # Versuche ohne Ergebnis (Absturz, Datei dauerhaft gesperrt) sind ebenso begrenzt – sonst ginge dieselbe Mail immer wieder raus (QA M1)
            con.execute("UPDATE konto_mails SET status=?, erledigt=?, fehler=COALESCE(fehler, 'kein Ergebnis'), an=NULL, betreff=NULL, text=NULL "
                        "WHERE erledigt IS NULL AND faellig<=? AND versuche>?", (FEHLGESCHLAGEN, jetzt, jetzt, len(WARTEZEITEN)))
            r = con.execute("SELECT * FROM konto_mails WHERE erledigt IS NULL AND faellig<=? ORDER BY faellig, id LIMIT 1", (jetzt,)).fetchone()
            if not r:
                return None
            # bis „faellig“ gehört die Mail diesem Lauf; bricht er ab, wird sie danach erneut versucht
            con.execute("UPDATE konto_mails SET status=?, versuche=versuche+1, faellig=? WHERE id=?", (IN_ARBEIT, jetzt + HAENGT_NACH, r["id"]))
            return {**dict(r), "versuche": r["versuche"] + 1}

    def _ergebnis(self, m: dict, fehler: str | None, endgueltig: bool, jetzt: float) -> str:
        """Ergebnis eintragen; bei gesperrter Datei beharrlich, denn ohne Eintrag ginge eine gesendete Mail noch einmal raus (QA M1)."""
        for rest in (4, 3, 2, 1, 0):
            try:
                return self._ergebnis_eintragen(m, fehler, endgueltig, jetzt)
            except sqlite3.OperationalError:
                if not rest:
                    raise
        raise AssertionError

    def _ergebnis_eintragen(self, m: dict, fehler: str | None, endgueltig: bool, jetzt: float) -> str:
        """Nur, wenn die Mail noch diesem Versuch gehört."""
        if fehler and not endgueltig and m["versuche"] <= len(WARTEZEITEN):
            with self._db() as con:
                con.execute("UPDATE konto_mails SET status=?, faellig=?, fehler=? WHERE id=? AND status=? AND versuche=?",
                            (OFFEN, jetzt + WARTEZEITEN[m["versuche"] - 1], fehler, m["id"], IN_ARBEIT, m["versuche"]))
            return OFFEN
        status = FEHLGESCHLAGEN if fehler else GESENDET
        with self._db() as con:
            con.execute("UPDATE konto_mails SET status=?, erledigt=?, fehler=?, an=NULL, betreff=NULL, text=NULL WHERE id=? AND status=? AND versuche=?",
                        (status, jetzt, fehler, m["id"], IN_ARBEIT, m["versuche"]))
        return status

    def unzugestellt(self, jetzt: float, wartezeit: float) -> int:
        """Für die Überwachung: Mails, die länger als ``wartezeit`` hängen oder in 24 h aufgegeben wurden, ohne dass seither eine hinausging.
        Lehnt ein Server nur Empfänger oder Inhalt endgültig ab, ist der Versand selbst in Ordnung."""
        if not self.pfad.exists():
            return 0
        with self._db() as con:
            return con.execute(
                "SELECT COUNT(*) FROM konto_mails WHERE (erledigt IS NULL AND erstellt<?) OR (status IN (?, ?) AND fehler IS NOT NULL AND erledigt>? "
                "AND fehler NOT GLOB 'SMTPRecipientsRefused 5*' AND fehler NOT GLOB 'SMTPDataError 5*' "
                "AND erledigt>COALESCE((SELECT MAX(erledigt) FROM konto_mails WHERE status=?), 0))",
                (jetzt - wartezeit, FEHLGESCHLAGEN, VERFALLEN, jetzt - 86400, GESENDET)).fetchone()[0]

    def uebersicht(self) -> dict:
        """Anzahlen je Status und die letzten Fehler – ohne Adressen und Inhalte."""
        if not self.pfad.exists():
            return {"anzahl": {}, "fehler": []}
        with self._db() as con:
            return {"anzahl": {r[0]: r[1] for r in con.execute("SELECT status, COUNT(*) FROM konto_mails GROUP BY status ORDER BY status")},
                    "fehler": [dict(r) for r in con.execute("SELECT id, art, status, versuche, fehler FROM konto_mails WHERE fehler IS NOT NULL "
                                                            "AND status<>? ORDER BY id DESC LIMIT 10", (GESENDET,))]}


# ---------- Versand ----------
def nachricht(e: Einstellungen, an: str, betreff: str, text: str, kopf_id: str | None = None) -> EmailMessage:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = formataddr((e.absender_name, e.absender)), an, betreff
    m["Date"], m["Message-ID"] = formatdate(), f"<{kopf_id or secrets.token_hex(16)}@{e.absender.rpartition('@')[2]}>"
    m["Auto-Submitted"] = "auto-generated"               # keine Abwesenheitsantworten
    m.set_content(text, cte="quoted-printable")          # nur ASCII unterwegs: keine Umkodierung, die DKIM bräche
    return m


def zugangsdaten(e: Einstellungen, umgebung=None) -> tuple[str, str]:
    umgebung = os.environ if umgebung is None else umgebung
    benutzer, passwort = umgebung.get(e.benutzer_variable), umgebung.get(e.passwort_variable)
    if not benutzer or not passwort:
        raise KontoMailFehler(f"Zugangsdaten fehlen: Umgebungsvariablen {e.benutzer_variable} und {e.passwort_variable} setzen")
    return benutzer, passwort


def verbinden(e: Einstellungen, umgebung=None):
    """Angemeldete SMTP-Verbindung, immer über TLS mit geprüftem Zertifikat."""
    benutzer, passwort = zugangsdaten(e, umgebung)
    kontext = ssl.create_default_context()
    s = smtplib.SMTP_SSL(e.server, e.port, timeout=30, context=kontext) if e.sicherheit == "ssl" else smtplib.SMTP(e.server, e.port, timeout=30)
    try:
        if e.sicherheit == "starttls":
            s.starttls(context=kontext)
        s.login(benutzer, passwort)
    except BaseException:
        s.close()
        raise
    return s


def _einordnen(ex: Exception) -> tuple[str, bool]:
    """(Kurztext ohne Adresse und Servertext, endgültig?). Endgültig nur, wenn der Server Empfänger oder Inhalt dauerhaft ablehnt –
    falsche Zugangsdaten oder ein abgelehnter Absender sind Fehler der Einrichtung und werden erneut versucht."""
    if isinstance(ex, KontoMailFehler):
        return str(ex), False                            # eigener Text (Einrichtung), ohne Geheimnisse
    code = getattr(ex, "smtp_code", None)
    if isinstance(ex, smtplib.SMTPRecipientsRefused):
        code = next(iter(ex.recipients.values()), (None,))[0]
    endgueltig = (isinstance(ex, (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError)) and isinstance(code, int) and 500 <= code < 600)
    return type(ex).__name__ + (f" {code}" if code else ""), endgueltig


def lauf(e: Einstellungen, w: Warteschlange, verbinde=verbinden, uhr=time.time) -> dict:
    """Fällige Mails senden. Ist der Server nicht erreichbar, endet der Lauf – der Rest bleibt für den nächsten liegen."""
    stat = {GESENDET: 0, OFFEN: 0, FEHLGESCHLAGEN: 0}
    if not e.aktiv or not w.pfad.exists():
        return stat
    s = None
    try:
        for _ in range(MAX_JE_LAUF):
            m = w._naechste(uhr())
            if m is None:
                break
            fehler, endgueltig, weiter = None, False, True
            try:
                s = s or verbinde(e)
                s.send_message(nachricht(e, m["an"], m["betreff"], m["text"], m["kopf_id"]))
            except Exception as ex:  # noqa: BLE001 – eine Mail darf die übrigen nicht aufhalten
                fehler, endgueltig = _einordnen(ex)
                # nur dieser Empfänger (auch vorübergehend, z. B. 450): weiter mit der nächsten; 421 = Server beendet die Verbindung
                weiter = endgueltig or (isinstance(ex, smtplib.SMTPRecipientsRefused) and not fehler.endswith(" 421"))
            status = w._ergebnis(m, fehler, endgueltig, uhr())
            stat[status] += 1
            (log.warning if fehler else log.info)("Konto-Mail %d (%s): %s%s", m["id"], m["art"], status, f" – {fehler}" if fehler else "")
            if not weiter:
                break
    finally:
        if s is not None:
            with contextlib.suppress(Exception):
                s.quit()
    return stat


class Versand:
    """Hintergrund-Thread der laufenden App (einer je Prozess); startet nur bei ``konto_mails.aktiv: true``."""

    def __init__(self, cfg: dict, basis: Path, takt: float = 60, verbinde=verbinden):
        self.e, self.w, self.takt, self.verbinde = einstellungen(cfg), Warteschlange(basis), takt, verbinde
        self.halt = False

    def starte(self) -> threading.Thread | None:
        if not self.e.aktiv:
            try:
                self.w.leeren()
            except (OSError, sqlite3.Error) as ex:
                log.warning("Konto-Mails: Warteschlange nicht geleert (%s)", type(ex).__name__)
            return None
        try:
            zugangsdaten(self.e)
        except KontoMailFehler as ex:
            log.warning("Konto-Mails: %s – bis dahin wird nichts versendet", ex)
        t = threading.Thread(target=self._schleife, daemon=True, name="konto-mails")
        t.start()
        return t

    def beende(self):
        self.halt = True
        _wecker.set()

    def _schleife(self):
        while not self.halt:
            _wecker.clear()                              # vor dem Lauf: eine Mail, die währenddessen kommt, weckt erneut
            try:
                lauf(self.e, self.w, self.verbinde)
            except Exception as ex:  # noqa: BLE001 – der Versand läuft weiter (z. B. Warteschlange kurz belegt)
                log.warning("Konto-Mails: Durchgang fehlgeschlagen (%s) – nächster Versuch in %g s", type(ex).__name__, self.takt)
            if not self.halt:
                _wecker.wait(self.takt)
