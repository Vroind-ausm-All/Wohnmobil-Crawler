"""Öffentliche Registrierung der Plattform (P8b-03, ADR-075):  python scout.py plattform

Eigener Server-Prozess wie das Ankaufsportal, mit NUR diesen Wegen: Registrieren, Adresse bestätigen, Rechtstexte, Impressum. Keine Anmeldung,
kein Zugriff auf Fachdaten. Spamschutz wie dort: verstecktes Feld, signierte Mindest-Ausfüllzeit, Grenzen je IP und gesamt, Größengrenzen,
Host- und Herkunftsprüfung, nur JSON. Der Einmal-Code steht im #-Teil des Links und erreicht den Server nie per GET.
"""
from __future__ import annotations

import hashlib
import json
import logging
import secrets
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse


from .. import kontomail
from .. import registrierung as reg
from ..registrierung import absaetze
from ..mandanten import MandantenFehler
from ..zahlung import SignaturFalsch, Zahlung
from .api import STATIC, Antwort
from .portal import STATISCH, Bremse, PortalAnfrage, Signierer
from .sicherheit import vorlagen_umgebung

log = logging.getLogger("scout.registrierung")

MAX_JSON = 5_000
MAX_MELDUNG = 512_000                                            # Meldungen von Stripe
TEXTWEGE = {"/agb": "agb", "/av-vertrag": "av", "/datenschutz": "datenschutz"}
NEUTRAL = ("Bitte prüfen Sie Ihr Postfach: Wir haben Ihnen eine E-Mail mit dem nächsten Schritt geschickt. Sie kann ein paar Minuten brauchen. "
           "Keine E-Mail bekommen? Unsere Kontaktdaten stehen im Impressum.")


class PlattformKontext:
    def __init__(self, cfg: dict, basis: Path, uhr=time.time):
        self.cfg, self.basis, self.uhr, self.p = cfg, basis, uhr, reg.einstellungen(cfg)
        self.registrierungen = reg.Registrierungen(cfg, basis, lambda: datetime.fromtimestamp(uhr()))
        self.texte = reg.lade_texte(self.p, basis)               # beim Start gelesen: angezeigte und gespeicherte Fassung stimmen überein
        self.formular = Signierer(secrets.token_urlsafe(32), uhr)
        self.ip_antraege = Bremse(self.p["registrierungen_je_ip_stunde"], 3600)
        self.alle_antraege = Bremse(self.p["registrierungen_je_stunde"], 3600)
        # Zwei Anträge je Absender und Zieladresse am Tag: Sonst leert einer allein das Mailkontingent einer fremden Adresse (QA M4)
        self.ip_und_adresse = Bremse(2, 86400)
        self._salz = secrets.token_bytes(16)
        self.ip_abrufe = Bremse(self.p["abrufe_je_ip_minute"], 60)
        self.ip_sendungen = Bremse(self.p["sendungen_je_ip_minute"], 60)
        self.stuendlich = Bremse(1, 3600, uhr)
        self.env = vorlagen_umgebung(basis)
        self.stripe_gewarnt = 0.0
        self.zahlung = Zahlung(self.registrierungen.plattform, uhr=uhr)         # MandantenFehler bei falscher Konfiguration

    def paar(self, ip: str, email: str) -> str:
        """Schlüssel für ``ip_und_adresse`` – nur als Hash im Speicher, weil er einen Tag lang gilt."""
        return hashlib.sha256(self._salz + f"{ip}|{email.lower()}".encode()).hexdigest()

    def lokale_hosts(self, port: int) -> set[str]:
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    def hosts(self, port: int) -> set[str]:
        return self.lokale_hosts(port) | ({urlparse(self.p["oeffentliche_url"]).netloc} if self.p["oeffentliche_url"] else set())

    def herkuenfte(self, port: int) -> set[str]:
        return {f"http://{h}" for h in self.lokale_hosts(port)} | ({self.p["oeffentliche_url"]} if self.p["oeffentliche_url"] else set())

    def seite(self, vorlage: str, **kw) -> str:
        return self.env.get_template(vorlage).render(impressum=self.p["impressum"], texte=self.texte, freigabe=self.p["freigabe_noetig"], **kw)

    def aufraeumen(self):
        """Höchstens stündlich, angestoßen von beliebigen Anfragen (auch der Überwachung): abgelaufene Anträge löschen."""
        if self.stuendlich.erlaubt("aufraeumen"):
            try:
                self.registrierungen.aufraeumen()
            except MandantenFehler as e:
                log.warning("Registrierung: Aufräumen verschoben (%s)", e)


class PlattformAnfrage(PortalAnfrage):
    """Senden, Lesen, Host- und Herkunftsprüfung wie im Portal; eigene Wege."""
    k: PlattformKontext

    def get(self):
        k, p = self.k, self.pfad
        if p.startswith("/static/"):
            name = p[len("/static/"):]
            if name not in STATISCH:
                raise Antwort(404, "nicht gefunden")
            typ = {"css": "text/css; charset=utf-8", "svg": "image/svg+xml", "png": "image/png"}[name.rsplit(".", 1)[-1]]
            return self.senden(200, (STATIC / name).read_bytes(), typ)
        if p == "/favicon.ico":
            return self.senden(200, (STATIC / "icon-192.png").read_bytes(), "image/png")
        if p == "/tls-pruefung":
            return self.tls_pruefung()
        k.aufraeumen()
        if p == "/gesund":
            k.registrierungen.plattform.kunden()
            return self.json(200, {"ok": True})
        if not k.ip_abrufe.erlaubt(self.client_ip()):
            raise Antwort(429, "Zu viele Abrufe – bitte kurz warten")
        if p == "/":
            return self.senden(303, b"", "text/plain", {"Location": "/registrieren"})
        if p == "/registrieren":
            return self.html(k.seite("plattform_registrieren.html", titel="Registrieren",
                                     formular=k.formular.erstelle("formular", int(k.uhr()), 24 * 3600)))
        if p == "/bestaetigen":
            return self.html(k.seite("plattform_bestaetigen.html", titel="E-Mail bestätigen"))
        if p == "/impressum":
            return self.html(k.seite("plattform_impressum.html", titel="Impressum"))
        if p in TEXTWEGE:
            t = k.texte[TEXTWEGE[p]]
            return self.html(k.seite("plattform_text.html", titel=t["titel"], text=t, absaetze=absaetze(t["inhalt"])))
        raise Antwort(404, "nicht gefunden")

    def tls_pruefung(self):
        """Fragt der Reverse-Proxy auf demselben Rechner, bevor er ein Zertifikat holt: nur für eigene Adressen (Caddy ``on_demand_tls``).
        Von außen nicht erreichbar – sonst ließen sich Kunden abfragen."""
        port = self.h.server.server_address[1]
        if self.h.headers.get("Host") not in self.k.lokale_hosts(port) or any(self.h.headers.get(x) for x in ("X-Forwarded-For", "X-Forwarded-Host")):
            raise Antwort(404, "nicht gefunden")
        host = (parse_qs(urlparse(self.h.path).query).get("domain") or [""])[0].strip().lower()
        eigene = host and host == urlparse(self.k.p["oeffentliche_url"]).netloc
        if eigene or (host and len(host) <= 260 and self.k.registrierungen.plattform.bedienter_mandant(host)):
            return self.json(200, {"ok": True})
        raise Antwort(404, "nicht gefunden")

    def stripe(self):
        """Meldungen von Stripe (P8c-03). Statt Herkunft und Bremse schützt die Signatur über den unveränderten Inhalt."""
        try:
            laenge = int(self.h.headers.get("Content-Length") or 0)
        except ValueError:
            raise Antwort(400, "ungültige Länge") from None
        if not 0 < laenge <= MAX_MELDUNG:
            raise Antwort(413 if laenge > 0 else 400, "ungültige Länge")
        try:
            self.k.zahlung.webhook(self.h.rfile.read(laenge), self.h.headers.get("Stripe-Signature") or "")
        except SignaturFalsch as e:
            if self.k.uhr() - self.k.stripe_gewarnt > 60:   # die Adresse ist öffentlich: das Log nicht volllaufen lassen
                self.k.stripe_gewarnt = self.k.uhr()
                log.warning("Stripe: Meldung abgelehnt (%s)", e)
            raise Antwort(400, "ungültige Signatur") from None
        return self.json(200, {"ok": True})

    def post(self):
        if self.pfad == "/api/stripe":
            return self.stripe()
        wege = {"/api/registrierung": self.registrieren, "/api/registrierung/bestaetigen": self.bestaetigen}
        if self.pfad not in wege:
            raise Antwort(404, "nicht gefunden")
        if not self.k.ip_sendungen.erlaubt(self.client_ip()):
            raise Antwort(429, "Zu viele Anfragen – bitte kurz warten")
        daten = self.lies(MAX_JSON)
        try:
            json.dumps(daten, ensure_ascii=False).encode()       # einzelne Surrogate lassen sich weder hashen noch speichern
        except UnicodeEncodeError:
            raise Antwort(400, "ungültige Anfrage") from None
        return self.json(200, wege[self.pfad](daten))

    def registrieren(self, daten: dict) -> dict:
        k = self.k
        start = k.formular.pruefe("formular", daten.get("formular"))
        if start is None:
            raise Antwort(400, "Das Formular ist abgelaufen – bitte die Seite neu laden")
        if k.uhr() - int(start) < k.p["min_sekunden"]:
            raise Antwort(400, "Bitte die Angaben in Ruhe ausfüllen und erneut senden")
        if daten.get("feld_leer"):
            log.info("Registrierung mit ausgefülltem Prüffeld verworfen")
            return {"meldung": NEUTRAL}
        try:
            a = reg.pruefe_eingabe(daten)
        except reg.Eingabefehler as e:
            raise Antwort(400, "Bitte prüfen: " + "; ".join(e.fehler), {"felder": e.fehler}) from e
        if not k.ip_antraege.erlaubt(self.client_ip()) or not k.alle_antraege.erlaubt("alle"):
            raise Antwort(429, "Zu viele Registrierungen in kurzer Zeit – bitte später erneut versuchen")
        if not k.ip_und_adresse.erlaubt(k.paar(self.client_ip(), a["email"])):       # zählt immer, verrät also kein Konto
            raise Antwort(429, "Mit dieser E-Mail-Adresse wurde heute schon mehrfach eine Registrierung versucht – bitte prüfen Sie Ihr Postfach "
                               "oder melden Sie sich bei uns (Kontakt im Impressum)")
        k.registrierungen.beantragen(a, {art: k.texte[art]["fassung"] for art in ("agb", "av")})
        return {"meldung": NEUTRAL}

    def bestaetigen(self, daten: dict) -> dict:
        token, passwort = daten.get("token"), daten.get("passwort")
        if not isinstance(token, str) or not isinstance(passwort, str) or len(token) > 100 or len(passwort) > reg.MAX_PASSWORT:
            raise Antwort(400, "ungültige Anfrage")
        try:
            sofort = self.k.registrierungen.bestaetigen(token, passwort)
        except reg.LinkUngueltig:
            raise Antwort(403, "Der Link ist ungültig, abgelaufen oder wurde schon benutzt – bitte neu registrieren") from None
        except reg.PasswortFalsch:
            raise Antwort(403, "Das Passwort stimmt nicht mit dem bei der Registrierung gewählten überein") from None
        return {"meldung": "Ihre E-Mail-Adresse ist bestätigt und Ihr Konto freigeschaltet. Die Adresse Ihrer App kommt per E-Mail." if sofort else
                "Vielen Dank, Ihre E-Mail-Adresse ist bestätigt. Wir prüfen Ihre Registrierung und melden uns per E-Mail, sobald Ihr Konto freigeschaltet ist."}


def bearbeite(handler, k: PlattformKontext, methode: str):
    a = PlattformAnfrage(handler, k)
    try:
        a.pruefe_host()
        a.get() if methode == "GET" else a.post()
    except Antwort as e:
        a.json(e.status, {"fehler": e.fehler, **e.extra})
    except (reg.Ausgelastet, MandantenFehler) as e:              # Mengengrenze bzw. Plattform-Datenbank belegt
        if isinstance(e, MandantenFehler):
            log.error("Registrierung: %s", e)
        a.json(503, {"fehler": "Zurzeit nicht möglich – bitte später erneut versuchen"})
    except Exception:  # noqa: BLE001 – Server soll weiterlaufen, keine Details nach außen
        log.exception("Registrierung: Fehler bei %s %s", methode, a.pfad)
        a.json(500, {"fehler": "Interner Fehler – bitte später erneut versuchen"})


def erstelle_plattform(cfg: dict, basis: Path, port: int | None = None, uhr=time.time):
    """Lauscht nur auf 127.0.0.1 – öffentlich allein über den HTTPS-Reverse-Proxy (docs/SERVERBETRIEB.md, Abschnitt 14)."""
    from ..app import Server
    k = PlattformKontext(cfg, basis, uhr)

    class Handler(BaseHTTPRequestHandler):
        server_version = "Plattform"
        sys_version = ""
        timeout = 30

        def log_message(self, fmt, *args):                       # keine IP-Adressen ins Protokoll
            pass

        def do_GET(self):
            bearbeite(self, k, "GET")

        def do_POST(self):
            bearbeite(self, k, "POST")

    server = Server(("127.0.0.1", k.p["port"] if port is None else port), Handler)
    server.kontext = k
    return server


def starte_plattform(cfg: dict, basis: Path, port: int | None = None):
    if gruende := reg.startbereit(cfg, basis):
        raise reg.RegistrierungsFehler("Die Registrierung startet nicht:\n  - " + "\n  - ".join(gruende))
    server = erstelle_plattform(cfg, basis, port)
    kontomail.Versand(cfg, basis).starte()                       # Bestätigungen sofort senden, nicht erst im Takt der App
    print(f"Registrierung auf 127.0.0.1:{server.server_address[1]} für {server.kontext.p['oeffentliche_url']}   (Beenden: Strg+C)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nbeendet")
    finally:
        server.server_close()
