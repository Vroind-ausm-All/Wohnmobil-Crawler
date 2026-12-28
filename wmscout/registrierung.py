"""Registrierung neuer Kunden (P8b-03, ADR-075): Antrag → E-Mail bestätigt → Freischaltung durch den Betreiber → Mandant.

Ablauf und Speicherung ohne HTTP (Server: ``web/registrierung.py``). Vor der Bestätigung entsteht kein Mandant, vor der Freischaltung wird
er nicht bedient. Nach außen klingt jede Antwort gleich, egal ob es zu einer E-Mail-Adresse schon ein Konto gibt. Die Kennung (Subdomain)
leitet das Programm aus dem Firmennamen ab – ein Formularfeld dafür verriete, welche Kunden es gibt.

Bestätigt wird mit Link UND Passwort: Wer ein Konto auf eine fremde Adresse beantragt, könnte deren Inhaber sonst dazu bringen, ein Konto
mit einem fremden Passwort zu aktivieren.
"""
from __future__ import annotations

import hashlib
import logging
import re
import secrets
import sqlite3
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

from jinja2 import TemplateError

from . import kontomail, mandanten
from .datenbank import Datenbank, wal_aktiv
from .mandanten import MandantenFehler
from .lebenszyklus import Lebenszyklus
from .plattform import ANLAGE, KOMMANDOZEILE, RESERVIERT, WARTET, Plattform
from .sicherung import sicherung_ordner
from .team import TeamSpeicher, hash_passwort, pruefe_passwort

log = logging.getLogger("scout.registrierung")

UNBESTAETIGT, BESTAETIGT, FREIGEGEBEN = "unbestaetigt", "bestaetigt", "freigegeben"
LINK_STUNDEN = 24
MIN_PASSWORT, MAX_PASSWORT = 8, 200
# Zähler der Mengengrenze (keine gültigen Mandanten-Kennungen). Getrennt, damit viele Anträge weder die Mail zur Freischaltung noch den
# Hinweis an den Betreiber verdrängen
MAIL_ZAEHLER = {"freigeschaltet": "_freischaltung", "registrierung_neu": "_betreiber"}
TEXTE = {"agb": "Allgemeine Geschäftsbedingungen", "av": "Vertrag über die Auftragsverarbeitung", "datenschutz": "Datenschutzerklärung"}
STANDARD = {"aktiv": False, "port": 8775, "oeffentliche_url": "", "kunden_domain": "", "vertrauter_proxy": False, "texte_geprueft": False,
            "freigabe_noetig": True, "betreiber_email": "", "min_sekunden": 3, "registrierungen_je_ip_stunde": 5, "registrierungen_je_stunde": 30,
            "abrufe_je_ip_minute": 60, "sendungen_je_ip_minute": 20, "mails_je_tag": 200, "texte": {}, "impressum": {}}
IMPRESSUM_PFLICHT = ("name", "anschrift", "email")
_DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
_PLATZHALTER = re.compile(r"\[[A-ZÄÖÜ][A-ZÄÖÜ0-9 /-]+\]|ENTWURF")


class RegistrierungsFehler(ValueError):
    """Verständliche Meldung für den Betreiber (Konfiguration, Freischaltung)."""


class Eingabefehler(ValueError):
    def __init__(self, fehler: list[str]):
        super().__init__("; ".join(fehler))
        self.fehler = fehler


class LinkUngueltig(ValueError):
    pass


class PasswortFalsch(ValueError):
    pass


class Ausgelastet(RuntimeError):
    """Mengengrenze der Plattform erreicht oder Warteschlange gestört – später erneut versuchen."""


# ---------------------------------------------------------------- Einstellungen
def einstellungen(cfg: dict) -> dict:
    roh = cfg.get("plattform") or {}
    if not isinstance(roh, dict):
        raise RegistrierungsFehler("plattform: erwartet wird ein Abschnitt mit Einträgen")
    p = {**STANDARD, **roh}
    for feld in ("port", "min_sekunden", "registrierungen_je_ip_stunde", "registrierungen_je_stunde", "abrufe_je_ip_minute",
                 "sendungen_je_ip_minute", "mails_je_tag"):
        w = p[feld]
        if isinstance(w, bool) or not isinstance(w, int) or w < 0 or (feld == "port" and w > 65535):
            raise RegistrierungsFehler(f"plattform → {feld}: ganze Zahl ≥ 0 erwartet, nicht {w!r}")
    if not isinstance(p["freigabe_noetig"], bool):
        raise RegistrierungsFehler("plattform → freigabe_noetig: true oder false erwartet")
    url = str(p["oeffentliche_url"] or "").strip().rstrip("/").lower()
    u = urlparse(url)
    if url and (u.scheme != "https" or not u.netloc or u.path):
        raise RegistrierungsFehler("plattform → oeffentliche_url: https-Adresse ohne Pfad, z. B. https://scout.example.de")
    domain = str(p["kunden_domain"] or "").strip().lower()
    if domain and not _DOMAIN.fullmatch(domain):
        raise RegistrierungsFehler("plattform → kunden_domain: Domain ohne https://, z. B. scout.example.de")
    if p["betreiber_email"]:
        try:
            kontomail.adresse_pruefen(p["betreiber_email"])
        except kontomail.KontoMailFehler:
            raise RegistrierungsFehler("plattform → betreiber_email: E-Mail-Adresse erwartet") from None
    texte = p["texte"] or {}
    if not isinstance(texte, dict) or not all(isinstance(t, dict) for t in texte.values()):
        raise RegistrierungsFehler("plattform → texte: je Text (agb, av, datenschutz) „datei“ und „version“ erwartet")
    impressum = p["impressum"] or {}
    if not isinstance(impressum, dict):
        raise RegistrierungsFehler("plattform → impressum: erwartet werden Einträge wie name, anschrift, email")
    return {**p, "oeffentliche_url": url, "kunden_domain": domain, "texte": texte,
            "impressum": {k: str(v).strip() for k, v in impressum.items() if v not in (None, "")}}


def lade_texte(p: dict, basis: Path) -> dict[str, dict]:
    """Rechtstexte mit Fassung. Zur Version gehört ein Prüfwert des Inhalts: Eine geänderte Datei mit alter Versionsnummer fällt so auf."""
    erg = {}
    for art, titel in TEXTE.items():
        t = p["texte"].get(art) or {}
        datei, version = str(t.get("datei") or "").strip(), str(t.get("version") or "").strip()
        if not datei or not version:
            raise RegistrierungsFehler(f"plattform → texte → {art}: „datei“ und „version“ angeben")
        try:
            inhalt = (basis / datei).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            raise RegistrierungsFehler(f"plattform → texte → {art}: {datei} nicht lesbar ({type(e).__name__})") from e
        ab = str(t.get("ab") or "")
        if ab:
            try:
                ab = date.fromisoformat(ab).isoformat()
            except ValueError:
                raise RegistrierungsFehler(f"plattform → texte → {art}: „ab“ als Datum JJJJ-MM-TT angeben") from None
        erg[art] = {"titel": titel, "version": version[:40], "ab": ab or None, "inhalt": inhalt,
                    "fassung": f"{version[:40]} (sha256 {hashlib.sha256(inhalt.encode()).hexdigest()[:16]})"}
    return erg


def absaetze(text: str) -> list[tuple[str, str]]:
    """Rechtstext für die Anzeige: Überschriften (#) und Absätze; der Wortlaut bleibt vollständig, nur ** und # entfallen."""
    erg = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()):
        for i, teil in enumerate(re.split(r"(?m)^(#{1,4} .*)$", block)):
            if teil.strip():
                erg.append(("h" if i % 2 else "p", teil.strip().lstrip("#").strip().replace("**", "") if i % 2 else teil.strip("\n").replace("**", "")))
    return erg


def startbereit(cfg: dict, basis: Path) -> list[str]:
    """Gründe, warum die Registrierung nicht öffentlich starten darf (leer = startbereit)."""
    p, gruende = einstellungen(cfg), []
    if p["aktiv"] is not True:
        gruende.append("plattform → aktiv ist nicht true (Freigabe durch den Betreiber)")
    for feld in ("oeffentliche_url", "kunden_domain"):
        if not p[feld]:
            gruende.append(f"plattform → {feld} fehlt")
    if p["vertrauter_proxy"] is not True:
        gruende.append("plattform → vertrauter_proxy: true fehlt – öffentlich nur hinter dem eigenen Reverse-Proxy; sonst zählen alle Besucher "
                       "als eine Adresse")
    if fehlend := [f for f in IMPRESSUM_PFLICHT if not p["impressum"].get(f)]:
        gruende.append("plattform → impressum: " + ", ".join(fehlend) + " fehlt (Anbieterkennzeichnung)")
    if p["texte_geprueft"] is not True:
        gruende.append("plattform → texte_geprueft ist nicht true – AGB, AV-Vertrag und Datenschutzerklärung erst rechtlich prüfen lassen")
    try:
        for art, t in lade_texte(p, basis).items():
            if m := _PLATZHALTER.search(t["inhalt"]):
                gruende.append(f"plattform → texte → {art}: enthält noch „{m.group(0)}“")
    except RegistrierungsFehler as e:
        gruende.append(str(e))
    try:
        if not kontomail.einstellungen(cfg).aktiv:
            gruende.append("konto_mails → aktiv ist nicht true – ohne Mailversand kann niemand seine Adresse bestätigen")
    except kontomail.KontoMailFehler as e:
        gruende.append(str(e))
    return gruende


# ---------------------------------------------------------------- Eingaben und Kennung
def pruefe_eingabe(d: dict) -> dict:
    fehler, a = [], {}
    for feld, titel in (("firma", "Firma"), ("name", "Ihr Name")):
        # wie in den Mails dargestellt: der Name ist der Anmeldename und muss überall gleich aussehen
        wert = kontomail.anzeigetext(d.get(feld)) if isinstance(d.get(feld), str) else ""
        if not 2 <= len(wert) <= 60 or not any(c.isalpha() for c in wert):
            fehler.append(f"{titel}: 2 bis 60 Zeichen")
        a[feld] = wert
    try:
        a["email"] = kontomail.adresse_pruefen(d.get("email") if isinstance(d.get("email"), str) else "")
    except kontomail.KontoMailFehler as e:
        fehler.append(str(e))
    pw = d.get("passwort")
    if not isinstance(pw, str) or not MIN_PASSWORT <= len(pw) <= MAX_PASSWORT:
        fehler.append(f"Passwort: {MIN_PASSWORT} bis {MAX_PASSWORT} Zeichen")
    a["passwort"] = pw
    for feld, text in (("agb", "Bitte den AGB zustimmen"), ("av", "Bitte dem Vertrag über die Auftragsverarbeitung zustimmen"),
                       ("unternehmer", "Das Angebot richtet sich nur an Unternehmer – bitte bestätigen")):
        if d.get(feld) is not True:
            fehler.append(text)
    if fehler:
        raise Eingabefehler(fehler)
    return a


def kennung_aus(firma: str) -> str:
    """Subdomain-tauglicher Vorschlag aus dem Firmennamen: a–z, 0–9, einfache Bindestriche, höchstens 25 Zeichen (Platz für „-2“)."""
    t = firma.lower()
    for von, nach in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"), ("&", " und ")):
        t = t.replace(von, nach)
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:25].strip("-")
    return t if len(t) >= 2 else "firma"


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


class Registrierungen:
    def __init__(self, cfg: dict, basis: Path, uhr=datetime.now):
        self.cfg, self.basis, self.uhr = cfg, basis, uhr
        self.p, self.plattform, self.mails = einstellungen(cfg), Plattform(cfg, basis), kontomail.Warteschlange(basis)

    def _mail(self, art: str, an: str, **werte) -> int:
        grenze = max(1, self.p["mails_je_tag"])
        je_adresse = grenze if art == "registrierung_neu" else kontomail.MAX_JE_ADRESSE          # der Betreiber erfährt von jedem Antrag
        return self.mails.einreihen(art, an, werte, mandant=MAIL_ZAEHLER.get(art, "_plattform"), max_je_tag=grenze, max_je_adresse=je_adresse)

    def aufraeumen(self) -> int:
        """Nicht bestätigte Anträge nach Ablauf des Links löschen."""
        if not self.plattform.pfad.exists():
            return 0
        with self.plattform.db(schreiben=True) as con:
            return con.execute("DELETE FROM registrierungen WHERE status=? AND ablauf<=?", (UNBESTAETIGT, _iso(self.uhr()))).rowcount

    # ---------- Kunde ----------
    def beantragen(self, a: dict, fassungen: dict[str, str]) -> None:
        """Antrag speichern und Bestätigungslink einreihen. Kein Rückgabewert: Der Aufrufer erfährt nicht, ob es das Konto schon gab."""
        pw_hash, token, jetzt = hash_passwort(a["passwort"]), secrets.token_urlsafe(32), self.uhr()       # Hash immer: gleiche Rechenzeit
        with self.plattform.db(schreiben=True) as con:
            con.execute("DELETE FROM registrierungen WHERE status=? AND ablauf<=?", (UNBESTAETIGT, _iso(jetzt)))
            nr = None
            if not self._vergeben(con, a["email"]):
                nr = con.execute("INSERT INTO registrierungen (firma, name, email, passwort_hash, token_hash, status, agb, av, erstellt, ablauf) "
                                 "VALUES (?,?,?,?,?,?,?,?,?,?)",
                                 (a["firma"], a["name"], a["email"], pw_hash, _token_hash(token), UNBESTAETIGT, fassungen["agb"], fassungen["av"],
                                  _iso(jetzt), _iso(jetzt + timedelta(hours=LINK_STUNDEN)))).lastrowid
        url = self.p["oeffentliche_url"]
        try:
            if nr is None:
                self._mail("konto_vorhanden", a["email"], link=url + "/")
            else:
                self._mail("bestaetigung", a["email"], name=a["name"], firma=a["firma"], link=f"{url}/bestaetigen#{token}")
                log.info("Registrierung %d beantragt", nr)
        except Exception as e:
            if nr is not None:                                   # ohne Mail ist der Antrag wertlos
                with self.plattform.db(schreiben=True) as con:
                    con.execute("DELETE FROM registrierungen WHERE id=? AND status=?", (nr, UNBESTAETIGT))
            if isinstance(e, kontomail.KontoMailFehler) and not isinstance(e, kontomail.Mengengrenze):
                log.warning("Registrierung: keine Mail eingereiht (Grenze je Adresse)")          # nach außen dieselbe Antwort
                return
            if isinstance(e, (kontomail.Mengengrenze, OSError, sqlite3.Error, TemplateError)):
                log.error("Registrierung: Mail nicht eingereiht (%s)", type(e).__name__)
                raise Ausgelastet from e
            raise

    @staticmethod
    def _vergeben(con: sqlite3.Connection, email: str) -> bool:
        return con.execute("SELECT 1 FROM registrierungen WHERE email=? AND status IN (?,?)", (email, BESTAETIGT, FREIGEGEBEN)).fetchone() is not None

    def bestaetigen(self, token: str, passwort: str) -> bool:
        """E-Mail-Adresse bestätigen (einmalig). True, wenn der Kunde ohne Freigabe-Modus sofort freigeschaltet wurde."""
        with self.plattform.db() as con:
            r = con.execute("SELECT * FROM registrierungen WHERE token_hash=? AND status=? AND ablauf>?",
                            (_token_hash(token), UNBESTAETIGT, _iso(self.uhr()))).fetchone()
        if not r:
            raise LinkUngueltig
        if not pruefe_passwort(passwort, r["passwort_hash"]):
            raise PasswortFalsch
        with self.plattform.db(schreiben=True) as con:
            if self._vergeben(con, r["email"]) or not con.execute(
                    "UPDATE registrierungen SET status=?, bestaetigt=?, token_hash=NULL WHERE id=? AND status=?",
                    (BESTAETIGT, _iso(self.uhr()), r["id"], UNBESTAETIGT)).rowcount:
                raise LinkUngueltig
            con.execute("DELETE FROM registrierungen WHERE email=? AND status=?", (r["email"], UNBESTAETIGT))    # weitere Anträge derselben Adresse
        log.info("Registrierung %d: E-Mail-Adresse bestätigt", r["id"])
        if not self.p["freigabe_noetig"]:
            try:
                self.freigeben(r["id"], wer="automatisch")
                return True
            except Exception as e:  # noqa: BLE001 – bestätigt ist bestätigt; der Betreiber holt die Freischaltung nach
                log.error("Registrierung %d nicht automatisch freigeschaltet: %s", r["id"], e)
        if self.p["betreiber_email"]:
            try:
                self._mail("registrierung_neu", self.p["betreiber_email"], nr=str(r["id"]), firma=r["firma"])
            except Exception as e:  # noqa: BLE001 – nur ein Hinweis; die Liste zeigt den Antrag trotzdem
                log.warning("Registrierung %d: Hinweis an den Betreiber nicht eingereiht (%s)", r["id"], type(e).__name__)
        return False

    # ---------- Betreiber ----------
    def liste(self) -> list[dict]:
        """Anträge ohne Passwort-Hash und Token, wartende zuerst."""
        if not self.plattform.pfad.exists():
            return []
        self.aufraeumen()
        with self.plattform.db() as con:
            return [{**dict(r), "vorschlag": r["kennung"] or kennung_aus(r["firma"])} for r in con.execute(
                "SELECT id, firma, name, email, status, kennung, agb, av, erstellt, bestaetigt, entschieden FROM registrierungen "
                "ORDER BY status<>?, id", (BESTAETIGT,))]

    def _kennung_waehlen(self, con: sqlite3.Connection, r: sqlite3.Row, wunsch: str | None) -> str:
        kunden = {k["kennung"]: k for k in con.execute("SELECT kennung, name, status FROM kunden")}
        eigener = kunden.get(r["kennung"]) if r["kennung"] else None
        if eigener and eigener["status"] in (ANLAGE, WARTET) and eigener["name"] == r["firma"]:      # abgebrochene Freischaltung fortsetzen
            if wunsch and wunsch != r["kennung"]:
                raise RegistrierungsFehler(f"Mandant „{r['kennung']}“ ist schon angelegt – Freischaltung ohne --kennung wiederholen")
            return r["kennung"]
        belegt = {*kunden, *RESERVIERT, *mandanten.kennungen(self.cfg, self.basis),
                  *(x[0] for x in con.execute("SELECT kennung FROM registrierungen WHERE kennung IS NOT NULL AND id<>?", (r["id"],)))}
        hosts = {x[0] for x in con.execute("SELECT host FROM hostnamen")} | {urlparse(self.p["oeffentliche_url"]).netloc}

        def frei(k: str) -> bool:
            return k not in belegt and f"{k}.{self.p['kunden_domain']}" not in hosts
        if wunsch:
            mandanten.ordner(self.cfg, self.basis, wunsch)                                           # prüft die Schreibweise
            self.plattform.pruefe_kennung(wunsch)
            if not frei(wunsch):
                raise RegistrierungsFehler(f"Kennung „{wunsch}“ ist vergeben oder reserviert")
            return wunsch
        grund = kennung_aus(r["firma"])
        return next(k for k in (grund, *(f"{grund}-{n}" for n in range(2, 10_000))) if frei(k))

    def freigeben(self, nr: int, kennung: str | None = None, wer: str = KOMMANDOZEILE) -> dict:
        """Mandant anlegen, Inhaber mit dem gewählten Passwort eintragen, Zustimmungen übernehmen, freischalten. Jeder Schritt lässt sich nach
        einem Abbruch wiederholen; bedient wird der Mandant erst nach dem letzten."""
        domain = self.p["kunden_domain"]
        if not domain:
            raise RegistrierungsFehler("plattform → kunden_domain fehlt (config.yaml)")
        beginn = Lebenszyklus(self.plattform, lambda: self.uhr().date()).beginn()            # Testzeit und Tarif; falsche Angaben vor dem Anlegen melden
        self.plattform.abgleich(streng=False)
        with self.plattform.db(schreiben=True) as con:
            r = con.execute("SELECT * FROM registrierungen WHERE id=?", (nr,)).fetchone()
            if not r or r["status"] != BESTAETIGT:
                raise RegistrierungsFehler(f"Registrierung {nr}: " + ("unbekannt" if not r else "E-Mail-Adresse noch nicht bestätigt"
                                                                      if r["status"] == UNBESTAETIGT else "schon freigeschaltet"))
            kennung = self._kennung_waehlen(con, r, kennung)
            con.execute("UPDATE registrierungen SET kennung=? WHERE id=?", (kennung, nr))
        adresse = f"https://{kennung}.{domain}"
        kunde = self.plattform.kunden().get(kennung)
        if not kunde or kunde["status"] == ANLAGE:
            self.plattform.anlegen(kennung, r["firma"], adresse, status=WARTET)
        m = mandanten.mandant_cfg(self.cfg, self.basis, kennung)
        db = Datenbank(str(self.basis / m["ausgabe"]["datenbank"]), str(sicherung_ordner(m, self.basis)), wal=wal_aktiv(m))
        try:
            team = TeamSpeicher(db, (self.basis / m["ausgabe"]["datenbank"]).parent / "fotos")
            if not team.nutzer_liste(nur_aktive=False):
                team.inhaber_mit_hash(r["name"], r["passwort_hash"], r["email"])     # Adresse für „Passwort vergessen“ (P8b-04)
        finally:
            db.con.close()
        with self.plattform.db(schreiben=True) as con:
            z = _iso(self.uhr())
            if not con.execute("UPDATE registrierungen SET status=?, entschieden=?, passwort_hash=NULL WHERE id=? AND status=? AND kennung=?",
                               (FREIGEGEBEN, z, nr, BESTAETIGT, kennung)).rowcount:
                raise RegistrierungsFehler(f"Registrierung {nr} wurde gleichzeitig an anderer Stelle bearbeitet")
            con.executemany("INSERT INTO zustimmungen (kennung, dokument, version, nutzer, zeit) VALUES (?,?,?,?,?)",
                            [(kennung, dok, fassung, r["name"], r["erstellt"])
                             for dok, fassung in (("agb", r["agb"]), ("av", r["av"]), ("unternehmer", r["agb"]))])
            self.plattform.aendern(con, kennung, **beginn)
            self.plattform.protokolliere(con, wer, "freigeschaltet", f"Nr. {nr} → {kennung}")
        log.info("Registrierung %d freigeschaltet: Mandant „%s“", nr, kennung)
        mail = False
        try:
            if kontomail.einstellungen(self.cfg).aktiv:
                self._mail("freigeschaltet", r["email"], name=r["name"], link=adresse + "/")
                mail = True
        except Exception as e:  # noqa: BLE001 – freigeschaltet ist freigeschaltet; der Betreiber gibt die Adresse dann selbst weiter
            log.error("Registrierung %d: Mail zur Freischaltung nicht eingereiht (%s)", nr, type(e).__name__)
        return {"kennung": kennung, "adresse": adresse, "mail": mail}

    def ablehnen(self, nr: int, wer: str = KOMMANDOZEILE) -> None:
        """Antrag mit allen Angaben löschen. Es geht keine Mail hinaus."""
        with self.plattform.db(schreiben=True) as con:
            r = con.execute("SELECT status, kennung FROM registrierungen WHERE id=?", (nr,)).fetchone()
            if not r or r["status"] == FREIGEGEBEN:
                raise RegistrierungsFehler(f"Registrierung {nr}: " + ("schon freigeschaltet" if r else "unbekannt"))
            if r["kennung"] and con.execute("SELECT 1 FROM kunden WHERE kennung=?", (r["kennung"],)).fetchone():
                raise MandantenFehler(f"Registrierung {nr}: Freischaltung wurde begonnen (Mandant „{r['kennung']}“) – erst abschließen")
            con.execute("DELETE FROM registrierungen WHERE id=?", (nr,))
            self.plattform.protokolliere(con, wer, "abgelehnt", f"Nr. {nr}")
        log.info("Registrierung %d abgelehnt und gelöscht", nr)
