"""Lebenszyklus eines Kunden (P8b-08, P8c-02, ADR-080): Test → aktiv → überfällig → gesperrt → gekündigt → gelöscht.

Fristen stehen in ``config.yaml → kunden``. ``wartung`` (täglich, ``scout.py betrieb wartung``) führt fällige Wechsel aus, löscht aber nie:
Die Daten eines Kunden löscht nur der Betreiber mit ausdrücklicher Bestätigung nach Ablauf der Nur-Lesen-Zeit. Jeder Schritt lässt sich
nach einem Abbruch wiederholen und steht im Protokoll.
"""
from __future__ import annotations

import logging
import shutil
import sqlite3
import threading
import time
from collections.abc import Callable, Collection
from contextlib import closing
from datetime import date, datetime, timedelta

from . import kontomail, mandanten, tarife
from .plattform import AKTIV, BEDIENT, GEKUENDIGT, GELOESCHT, GESPERRT, SCHREIBBAR, TEST, UEBERFAELLIG, Plattform, StatusKonflikt

log = logging.getLogger("scout.lebenszyklus")

FRISTEN = {"test_tage": 0, "zahlungsfrist_tage": 14, "kuendigungsfrist_tage": 14, "loeschen_nach_tagen": 30}
AUTOMATISCH, KUNDE = "automatisch", "Kunde"                 # „wer“ im Protokoll; Namen von Mitarbeitern des Kunden kommen nie hinein
# Aktion der Betreiber-Verwaltung → (von, nach)
AKTIONEN = {"sperren": (SCHREIBBAR, GESPERRT), "entsperren": ((GESPERRT,), AKTIV), "aktivieren": ((TEST, UEBERFAELLIG, GEKUENDIGT), AKTIV),
            "ueberfaellig": ((AKTIV,), UEBERFAELLIG)}
PROTOKOLL = {"sperren": "gesperrt", "entsperren": "entsperrt", "aktivieren": "aktiviert", "ueberfaellig": "ueberfaellig"}


# Status eines Abos bei Stripe, in denen noch abgerechnet wird (``zahlung.py``)
ABO_LAEUFT = ("trialing", "active", "past_due", "unpaid", "incomplete", "paused")
# Tabelle → Bedingung: Hier stecken Kaufunterlagen, die der Kunde aufbewahren muss
KAEUFE = {"ankaeufe": "1", "anzeigen": "status='gekauft'", "verkaufsanfragen": "status='gekauft'", "besichtigungen": "endpreis IS NOT NULL"}


class LebenszyklusFehler(mandanten.MandantenFehler):
    """Verständliche Meldung; nichts wurde geändert."""


class Kontingent(ValueError):
    """Harte Grenze des Tarifs erreicht."""


def einstellungen(cfg: dict) -> dict:
    roh = cfg.get("kunden") or {}
    if not isinstance(roh, dict) or set(roh) - set(FRISTEN):
        raise LebenszyklusFehler(f"kunden: erlaubt sind {', '.join(FRISTEN)}")
    e = {**FRISTEN, **roh}
    for f, w in e.items():
        if isinstance(w, bool) or not isinstance(w, int) or not 0 <= w <= 3650:
            raise LebenszyklusFehler(f"kunden → {f}: ganze Zahl von 0 bis 3650 (Tage) erwartet, nicht {w!r}")
    return e


class Lebenszyklus:
    def __init__(self, plattform: Plattform, heute: Callable[[], date] = date.today):
        self.plattform, self.heute, self.e = plattform, heute, einstellungen(plattform.cfg)
        self.tarife = tarife.einstellungen(plattform.cfg)

    def _in(self, tage: int, ab: date | None = None) -> str:
        return ((ab or self.heute()) + timedelta(days=tage)).isoformat()

    def _kunde(self, kennung: str) -> dict:
        if not (k := self.plattform.kunde(kennung)):
            raise LebenszyklusFehler(f"Kunde „{kennung}“ unbekannt")
        return k

    def beginn(self) -> dict:
        """Spalten für einen neu freigeschalteten Kunden: Testzeit, wenn eingestellt, und der Standardtarif."""
        test = self.e["test_tage"]
        return {"status": TEST if test else AKTIV, "frist": self._in(test) if test else None, "tarif": self.tarife["standard"]}

    def zahlungsfrist(self) -> str:
        return self._in(self.e["zahlungsfrist_tage"])

    # ---------- Betreiber ----------
    def aktion(self, kennung: str, aktion: str, wer: str) -> str:
        von, nach = AKTIONEN[aktion]
        k = self._kunde(kennung)
        if k["status"] not in von:
            raise StatusKonflikt(f"Kunde „{kennung}“ ist „{k['status']}“ – „{aktion}“ ist nicht möglich, bitte neu laden")
        felder = {"frist": None}
        if aktion == "ueberfaellig":
            felder["frist"] = self.zahlungsfrist()
        elif aktion == "sperren" and k["status"] == TEST:
            felder = {}                                          # die Testzeit läuft weiter und gilt nach dem Entsperren wieder
        elif aktion == "entsperren" and k["frist"] and k["frist"] >= self.heute().isoformat():
            nach, felder = TEST, {}
        elif k["status"] == GEKUENDIGT:
            felder.update(ende_am=None, ende_von=None)                             # Kündigung zurückgenommen
        self.plattform.wechseln(kennung, k["status"], nach, wer, PROTOKOLL[aktion], sperrgrund=None, **felder)
        return nach

    def tarif_setzen(self, kennung: str, tarif: str | None, wer: str) -> None:
        if tarif is not None and tarif not in self.tarife["liste"]:
            raise LebenszyklusFehler(f"Tarif „{tarif}“ gibt es nicht (config.yaml → tarife → liste)")
        self._kunde(kennung)
        with self.plattform.db(schreiben=True) as con:
            self.plattform.aendern(con, kennung, tarif=tarif)
            self.plattform.protokolliere(con, wer, "tarif_gesetzt", f"{kennung}: {tarif or 'ohne'}")

    # ---------- Kündigung (Betreiber oder Inhaber des Kunden) ----------
    def fruehestes_ende(self) -> str:
        return self._in(self.e["kuendigungsfrist_tage"])

    def kuendigen(self, kennung: str, wer: str, ende: str | None = None, sofort: bool = False) -> str:
        """Kündigung zum ``ende`` (letzter Vertragstag, Standard: frühestmöglich). Bis dahin ändert sich nichts. ``sofort`` nur für den
        Betreiber: heute ist der letzte Vertragstag."""
        fruehestens = self.heute().isoformat() if sofort else self.fruehestes_ende()
        ende = ende or fruehestens
        try:
            tag = date.fromisoformat(ende)
        except (TypeError, ValueError):
            raise LebenszyklusFehler("Vertragsende als Datum angeben (JJJJ-MM-TT)") from None
        if not fruehestens <= tag.isoformat() <= self._in(3650):
            raise LebenszyklusFehler(f"Vertragsende frühestens am {date.fromisoformat(fruehestens):%d.%m.%Y}")
        with self.plattform.db(schreiben=True) as con:
            k = con.execute("SELECT status, ende_am FROM kunden WHERE kennung=?", (kennung,)).fetchone()
            if not k or k["status"] not in (*SCHREIBBAR, GESPERRT) or k["ende_am"]:
                raise StatusKonflikt(f"Kunde „{kennung}“ ist schon gekündigt oder nicht aktiv")
            self.plattform.aendern(con, kennung, ende_am=tag.isoformat(), ende_von=KUNDE if wer == KUNDE else "Betreiber")
            con.execute("UPDATE zahlungen SET neu_bestellt=0 WHERE kennung=?", (kennung,))                 # hebt eine offene Bestellung auf
            self.plattform.protokolliere(con, wer, "kuendigung", f"{kennung} zum {tag:%d.%m.%Y}")
        log.info("Kunde „%s“ gekündigt zum %s (%s)", kennung, tag, wer)
        return tag.isoformat()

    def kuendigung_zuruecknehmen(self, kennung: str, wer: str) -> None:
        with self.plattform.db(schreiben=True) as con:
            k = con.execute("SELECT status, ende_am, ende_von FROM kunden WHERE kennung=?", (kennung,)).fetchone()
            if not k or not k["ende_am"] or k["status"] not in (*SCHREIBBAR, GESPERRT):
                raise StatusKonflikt(f"Für „{kennung}“ gibt es keine offene Kündigung")
            if wer == KUNDE and k["ende_von"] != KUNDE:
                raise LebenszyklusFehler("Der Anbieter hat den Vertrag gekündigt – bitte wenden Sie sich an ihn")
            self.plattform.aendern(con, kennung, ende_am=None, ende_von=None)
            self.plattform.protokolliere(con, wer, "kuendigung_zurueck", kennung)

    # ---------- Fällige Wechsel ----------
    def faelliger_wechsel(self, k: dict) -> tuple[str, str, dict] | None:
        """(neuer Status, Aktion fürs Protokoll, Spalten) oder None. Fristen gelten einschließlich des genannten Tages."""
        heute, frist = self.heute().isoformat(), k["frist"]
        abgelaufen = bool(frist) and frist < heute
        ende = None
        if k["status"] in (*SCHREIBBAR, GESPERRT) and k["ende_am"] and k["ende_am"] < heute:
            ende, aktion = k["ende_am"], "vertrag_beendet"
        elif k["status"] == TEST and abgelaufen:
            ende, aktion = frist, "test_abgelaufen"
        if ende:
            # Nur-Lesen-Zeit ab dem Wechsel, nicht ab dem Vertragsende: Lief die Wartung eine Weile nicht, verlöre der Kunde sonst Zeit für den Export
            return GEKUENDIGT, aktion, {"ende_am": ende, "export_am": None, "frist": self._in(self.e["loeschen_nach_tagen"])}
        if k["status"] == UEBERFAELLIG and abgelaufen:
            return GESPERRT, "zahlungsfrist_abgelaufen", {"frist": None, "sperrgrund": "zahlung"}
        return None

    def loeschung_faellig(self, k: dict) -> bool:
        if k["status"] == GELOESCHT:
            return k["geloescht_am"] is None                      # begonnen, nicht zu Ende gebracht
        return k["status"] == GEKUENDIGT and bool(k["frist"]) and k["frist"] < self.heute().isoformat()

    def wartung(self, zahlung_unklar: Collection[str] = ()) -> dict:
        """Fällige Wechsel ausführen und fällige Löschungen melden. Ein Fehler bei einem Kunden hält die anderen nicht auf.
        ``zahlung_unklar``: Kunden ohne Abgleich mit Stripe – Testzeit und Zahlungsfrist laufen für sie nicht ab, sie könnten bezahlt haben."""
        erg = {"gewechselt": [], "loeschen": [], "fehler": []}
        for kennung, k in self.plattform.kunden().items():
            try:
                w = self.faelliger_wechsel(k)
                if w and kennung in zahlung_unklar and w[1] != "vertrag_beendet":
                    continue
                if w:
                    self.plattform.wechseln(kennung, k["status"], w[0], AUTOMATISCH, w[1], erwartet={"frist": k["frist"], "ende_am": k["ende_am"]}, **w[2])
                    erg["gewechselt"].append((kennung, k["status"], w[0]))
                elif self.loeschung_faellig(k):
                    erg["loeschen"].append(kennung)
            except StatusKonflikt:
                continue                                         # gleichzeitig von Hand geändert: gilt
            except mandanten.MandantenFehler as e:
                log.error("Wartung: Kunde „%s“: %s", kennung, e)
                erg["fehler"].append(kennung)
        return erg

    # ---------- Löschen ----------
    def _kaeufe(self, kennung: str) -> int | None:
        """Anzahl der Käufe mit Unterlagen (F10), auch ältere ohne Ankaufsvorgang; None: Datenbank nicht lesbar."""
        pfad = mandanten.ordner(self.plattform.cfg, self.plattform.basis, kennung) / "daten" / "anzeigen.sqlite"
        if not pfad.is_file():
            return 0
        try:
            with closing(sqlite3.connect(pfad.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as con:
                da = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                return sum(con.execute(f"SELECT COUNT(*) FROM {t} WHERE {b}").fetchone()[0] for t, b in KAEUFE.items() if t in da)
        except sqlite3.Error:
            return None

    def unterlagen_offen(self, k: dict) -> bool:
        """Es gibt Kaufunterlagen (oder das lässt sich nicht feststellen) und der Kunde hat in der Nur-Lesen-Zeit keinen
        Export geladen. Frühere Exporte zählen nicht (``export_am`` wird beim Wechsel geleert): Danach konnten noch Käufe hinzukommen."""
        return self._kaeufe(k["kennung"]) != 0 and not k["export_am"]

    def loeschen(self, kennung: str, wer: str, unterlagen_uebergeben: bool = False) -> dict:
        """Alle Daten des Kunden endgültig löschen. Zuerst gilt „gelöscht“ (nicht mehr erreichbar), dann verschwinden die Dateien, zuletzt
        Registrierung, Adressen und Mails. Bleiben: Firma, Kennung, Zeiten, Zustimmungen und Protokoll als Nachweis, außerdem Kundendaten und Rechnungen
        bei Stripe (Aufbewahrungspflicht des Betreibers; Löschung dort von Hand)."""
        k = self._kunde(kennung)
        if not self.loeschung_faellig(k):
            if k["status"] == GEKUENDIGT and k["frist"]:
                raise LebenszyklusFehler(f"Der Kunde kann bis {date.fromisoformat(k['frist']):%d.%m.%Y} noch lesen und exportieren – danach löschen")
            raise LebenszyklusFehler(f"Kunde „{kennung}“ ist „{k['status']}“ – gelöscht wird nur nach dem Vertragsende")
        with self.plattform.db() as con:
            z = con.execute("SELECT abo_status, sitzung FROM zahlungen WHERE kennung=?", (kennung,)).fetchone()
        if z and (z["abo_status"] in ABO_LAEUFT or z["sitzung"]):
            raise LebenszyklusFehler("Bei Stripe ist noch ein Abo oder eine Bezahlseite offen – erst die Wartung ausführen (sie beendet beides), "
                                     "dann löschen")
        ordner = mandanten.ordner(self.plattform.cfg, self.plattform.basis, kennung)
        rest = ordner.parent / f"_geloescht-{kennung}"           # keine gültige Kennung: nie wieder als Mandant erkannt
        if ordner.is_symlink() or rest.is_symlink():
            raise LebenszyklusFehler(f"{ordner} ist eine Verknüpfung – bitte von Hand prüfen")
        if k["status"] == GEKUENDIGT:
            if self.unterlagen_offen(k) and not unterlagen_uebergeben:
                raise LebenszyklusFehler("Der Kunde hat Käufe, aber seit Vertragsende keinen Export geladen. Kaufunterlagen muss er 10 Jahre "
                                         "aufbewahren – erst klären, dann mit ausdrücklicher Bestätigung löschen")
            self.plattform.wechseln(kennung, GEKUENDIGT, GELOESCHT, wer, "loeschung_begonnen")
        try:
            if rest.exists():
                shutil.rmtree(rest)
            if ordner.exists():
                ordner.rename(rest)                              # in einem Schritt weg, auch wenn das Löschen danach abbricht
                shutil.rmtree(rest)
        except OSError as e:
            log.error("Dateien von „%s“ nicht vollständig gelöscht: %s", kennung, e)
            raise LebenszyklusFehler(f"Dateien von „{kennung}“ nicht vollständig gelöscht ({type(e).__name__}) – App neu starten und das "
                                     "Löschen wiederholen; erreichbar ist der Kunde nicht mehr") from None
        mails = kontomail.Warteschlange(self.plattform.basis)
        mails.vergessen(kennung)
        z = datetime.now().isoformat(timespec="seconds")
        with self.plattform.db(schreiben=True) as con:
            r = con.execute("SELECT name, email FROM registrierungen WHERE kennung=?", (kennung,)).fetchone()
            con.execute("DELETE FROM registrierungen WHERE kennung=?", (kennung,))
            con.execute("DELETE FROM hostnamen WHERE kennung=?", (kennung,))
            self.plattform.aendern(con, kennung, geloescht_am=z, frist=None)
            self.plattform.protokolliere(con, wer, "geloescht", kennung)
        log.info("Kunde „%s“ gelöscht (%s)", kennung, wer)
        return {"kennung": kennung, "name": k["name"], "geloescht_am": z, "mail": self._bestaetigen(mails, r, k["name"])}

    def _bestaetigen(self, mails: kontomail.Warteschlange, r, firma: str) -> bool:
        try:
            if r and kontomail.einstellungen(self.plattform.cfg).aktiv:
                mails.einreihen("geloescht", r["email"], {"name": r["name"], "firma": firma, "datum": f"{self.heute():%d.%m.%Y}"}, mandant="_plattform",
                                max_je_tag=1000)
                return True
        except Exception as e:  # noqa: BLE001 – gelöscht ist gelöscht; der Betreiber bestätigt dann selbst
            log.error("Bestätigung der Löschung nicht eingereiht (%s)", type(e).__name__)
        return False


class KundenKonto:
    """Sicht des Kunden auf seinen Vertrag, in der App und im Ankaufsportal. Ist das Verzeichnis gestört, gilt der letzte bekannte Stand."""
    SPEICHER_ALTER = 600                                         # Sekunden: der Ordner wird nicht bei jedem Seitenaufruf durchlaufen

    def __init__(self, plattform: Plattform, kennung: str, heute: Callable[[], date] = date.today):
        self.leben, self.kennung = Lebenszyklus(plattform, heute), kennung
        self.zahlung = None                                      # ``Zahlung`` in der App, wenn eingerichtet (P8c-03)
        self.ordner = mandanten.ordner(plattform.cfg, plattform.basis, kennung)
        self._stand: dict | None = None
        self._speicher, self._sperre = (0.0, 0), threading.Lock()

    def stand(self) -> dict:
        try:
            self._stand = self.leben.plattform.kunde(self.kennung) or self._stand
        except mandanten.MandantenFehler as e:
            log.warning("Vertragsstand von „%s“ nicht lesbar, letzter Stand gilt (%s)", self.kennung, e)
        k = self._stand or {"status": AKTIV, "tarif": None, "frist": None, "ende_am": None, "ende_von": None, "export_am": None}
        return {f: k[f] for f in ("status", "tarif", "frist", "ende_am", "ende_von", "export_am")}

    def tarif(self) -> dict | None:
        return self.leben.tarife["liste"].get(self.stand()["tarif"])

    def speicher(self) -> int:
        with self._sperre:
            if not self._speicher[0] or time.monotonic() - self._speicher[0] > self.SPEICHER_ALTER:
                self._speicher = (time.monotonic(), tarife.ordner_groesse(self.ordner, ("sicherungen",)))
            return self._speicher[1]

    def verbrauch(self, con: sqlite3.Connection) -> list[dict]:
        return tarife.verbrauch(tarife.zaehle(con, self.speicher()), self.tarif())

    def pruefe_neu(self, con: sqlite3.Connection, *arten: str) -> None:
        """``Kontingent``, wenn eine der Grenzen erreicht ist und harte Grenzen eingeschaltet sind."""
        if not self.leben.tarife["hart"] or not self.tarif():
            return
        for v in self.verbrauch(con):
            if v["schluessel"] in arten and v["stufe"] == "voll":
                raise Kontingent(f"Ihr Tarif ist ausgeschöpft: {v['titel']} ({v['wert']} von {v['grenze']}). Lesen, Exportieren und laufende "
                                 "Vorgänge gehen weiter; für mehr wenden Sie sich bitte an den Anbieter.")

    def hinweis(self) -> str | None:
        """Was der Inhaber zum Vertrag wissen muss; None im Normalfall."""
        k = self.stand()

        def tag(t: str) -> str:
            return f"{date.fromisoformat(t):%d.%m.%Y}"
        if k["status"] == GEKUENDIGT:
            return ("Ihr Vertrag ist beendet. Lesen und Exportieren ist noch möglich" + (f" bis {tag(k['frist'])}" if k["frist"] else "")
                    + ", danach werden Ihre Daten gelöscht.")
        if k["ende_am"] and k["status"] in BEDIENT:
            return f"Ihr Vertrag ist zum {tag(k['ende_am'])} gekündigt. Bitte exportieren Sie Ihre Daten rechtzeitig."
        if k["status"] == TEST and k["frist"]:
            return f"Ihre Testzeit läuft bis {tag(k['frist'])}. Danach können Sie nur noch lesen und exportieren."
        if k["status"] == UEBERFAELLIG:
            return ("Eine Zahlung ist überfällig." + (f" Ohne Zahlungseingang ist ab dem {tag(self.leben._in(1, date.fromisoformat(k['frist'])))} nur noch "
                    "Lesen möglich." if k["frist"] else "") + (
                        " Bitte prüfen Sie unter „Vertrag und Daten“ Ihre Zahlungsart oder bezahlen Sie die offene Rechnung." if self.zahlung else
                        " Bitte wenden Sie sich an den Anbieter."))
        return None

    def kuendigen(self, ende: str | None) -> str:
        return self.leben.kuendigen(self.kennung, KUNDE, ende)

    def kuendigung_zuruecknehmen(self) -> None:
        self.leben.kuendigung_zuruecknehmen(self.kennung, KUNDE)

    def export_merken(self) -> None:
        """Zeitpunkt des letzten vollständigen Exports; er entscheidet mit, ob nach Vertragsende gelöscht werden darf."""
        p = self.leben.plattform
        try:
            with p.db(schreiben=True) as con:
                p.aendern(con, self.kennung, export_am=datetime.now().isoformat(timespec="seconds"))
                p.protokolliere(con, KUNDE, "export", self.kennung)
        except mandanten.MandantenFehler as e:
            log.error("Export von „%s“ nicht vermerkt (%s)", self.kennung, e)
