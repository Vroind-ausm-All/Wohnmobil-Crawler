"""Betreiber-Verwaltung ``/betrieb`` (P8b-07, ADR-079):  python scout.py betrieb

Eigener Server-Prozess auf 127.0.0.1, erreichbar nur auf dem Server selbst oder über ``tailscale serve``; öffentliche Hostnamen und
Tailscale-Funnel werden abgewiesen. Eigene Zugänge (nie die eines Kunden), Sitzungen nur im Speicher: Ein Neustart meldet alle ab.
"""
from __future__ import annotations

import hashlib
import logging
import re
import secrets
import sqlite3
import threading
import time
from datetime import date, datetime
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse


from .. import betrieb, ueberwachung
from .. import registrierung as reg
from ..mandanten import MandantenFehler
from ..migrationen import MigrationsFehler
from ..lebenszyklus import AKTIONEN, Lebenszyklus
from ..plattform import Plattform, StatusKonflikt
from ..zahlung import Zahlung
from .api import STATIC, Antwort
from .portal import STATISCH, PortalAnfrage
from .sicherheit import LoginBremse, vorlagen_umgebung

log = logging.getLogger("scout.betrieb")

COOKIE = "betrieb_sitzung"
DAUER, LEERLAUF = 12 * 3600, 3600                               # Sekunden
ERINNERN_TAGE = 3                                                # so lange wartende Registrierungen werden hervorgehoben
MAX_JSON = 2_000


class BetriebKontext:
    def __init__(self, cfg: dict, basis: Path, uhr=time.monotonic):
        self.e, self.uhr = betrieb.einstellungen(cfg), uhr
        self.p = {"vertrauter_proxy": False}                     # ``PortalAnfrage``: Weiterleitungs-Kopfzeilen nie glauben
        self.plattform, self.registrierungen = Plattform(cfg, basis), reg.Registrierungen(cfg, basis)
        self.leben = Lebenszyklus(self.plattform)                # MandantenFehler bei falscher Konfiguration (kunden, tarife)
        self.zahlung = Zahlung(self.plattform, self.leben)
        self.zugaenge, self.bremse = betrieb.Zugaenge(self.plattform), LoginBremse(uhr=uhr)
        self.sitzungen: dict[str, dict] = {}
        self.sperre, self.aktion = threading.Lock(), threading.Lock()                   # Sitzungen bzw. eine Aktion nach der anderen
        self.basis, self.env = basis, vorlagen_umgebung(basis)

    def hosts(self, port: int) -> set[str]:
        return {f"127.0.0.1:{port}", f"localhost:{port}"} | ({urlparse(self.e["oeffentliche_url"]).netloc} if self.e["oeffentliche_url"] else set())

    def herkuenfte(self, port: int) -> set[str]:
        return {f"http://127.0.0.1:{port}", f"http://localhost:{port}"} | ({self.e["oeffentliche_url"]} if self.e["oeffentliche_url"] else set())

    @staticmethod
    def _schluessel(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()

    def sitzung_anlegen(self, name: str, passwort_hash: str) -> str:
        token, t = secrets.token_urlsafe(32), self.uhr()
        with self.sperre:
            self.sitzungen = {k: s for k, s in self.sitzungen.items() if t - s["beginn"] < DAUER and t - s["zuletzt"] < LEERLAUF}
            self.sitzungen[self._schluessel(token)] = {"name": name, "hash": passwort_hash, "csrf": secrets.token_urlsafe(24), "beginn": t, "zuletzt": t}
        return token

    def sitzung(self, token: str | None) -> dict | None:
        """Gilt nur, solange der Zugang mit demselben Passwort besteht – Löschen oder Ändern meldet sofort ab."""
        s, t = self.sitzungen.get(self._schluessel(token)) if token else None, self.uhr()
        if s is None:
            return None
        if t - s["beginn"] >= DAUER or t - s["zuletzt"] >= LEERLAUF or self.zugaenge.passwort_hash(s["name"]) != s["hash"]:
            self.sitzung_beenden(token)
            return None
        s["zuletzt"] = t
        return s

    def sitzung_beenden(self, token: str | None) -> None:
        with self.sperre:
            self.sitzungen.pop(self._schluessel(token or ""), None)


class BetriebAnfrage(PortalAnfrage):
    """Senden, Lesen, Host- und Herkunftsprüfung wie im Portal; eigene Wege."""
    k: BetriebKontext

    def __init__(self, handler, k: BetriebKontext):
        super().__init__(handler, k)
        try:
            cookie = SimpleCookie(handler.headers.get("Cookie") or "")
        except CookieError:
            cookie = {}
        self.token = cookie[COOKIE].value if COOKIE in cookie else None

    def pruefe_host(self):
        if self.h.headers.get("Tailscale-Funnel-Request"):       # „tailscale funnel“ stellte die Verwaltung ins Internet
            raise Antwort(403, "Nicht über das Internet erreichbar")
        super().pruefe_host()

    def get(self):
        k, p = self.k, self.pfad
        if p.startswith("/static/") and p[len("/static/"):] in STATISCH:
            name = p[len("/static/"):]
            typ = {"css": "text/css; charset=utf-8", "svg": "image/svg+xml", "png": "image/png"}[name.rsplit(".", 1)[-1]]
            return self.senden(200, (STATIC / name).read_bytes(), typ)
        if p == "/gesund":
            k.plattform.kunden()
            return self.json(200, {"ok": True})
        if p == "/":
            return self.senden(303, b"", "text/plain", {"Location": "/betrieb"})
        if p != "/betrieb":
            raise Antwort(404, "nicht gefunden")
        s = k.sitzung(self.token)
        if s is None:
            return self.html(k.env.get_template("betrieb_anmelden.html").render())
        antraege = k.registrierungen.liste()
        heute = date.today()
        for a in antraege:
            a["tage"] = (heute - datetime.fromisoformat(a["bestaetigt"]).date()).days if a["bestaetigt"] else None
        return self.html(k.env.get_template("betrieb.html").render(
            name=s["name"], csrf=s["csrf"], kunden=betrieb.uebersicht(k.leben, k.zahlung), tarife=k.leben.tarife["liste"], heute=heute.isoformat(),
            zaehler=betrieb.ZAEHLER, ueberwachung=ueberwachung.anzeige(k.basis), protokoll=k.plattform.protokoll(50),
            antraege=[a for a in antraege if a["status"] == reg.BESTAETIGT], unbestaetigt=sum(a["status"] == reg.UNBESTAETIGT for a in antraege),
            erinnern=ERINNERN_TAGE, monat=f"{heute:%m/%Y}"))

    def post(self):
        if self.pfad == "/api/anmelden":
            return self.anmelden(self.lies(MAX_JSON))
        s = self.k.sitzung(self.token)
        if s is None:
            raise Antwort(401, "Bitte anmelden")
        if not secrets.compare_digest((self.h.headers.get("X-Betrieb-Token") or "").encode(), s["csrf"].encode()):
            raise Antwort(403, "Seite bitte neu laden")
        daten = self.lies(MAX_JSON)
        if self.pfad == "/api/abmelden":
            self.k.sitzung_beenden(self.token)
            return self.json(200, {"ok": True})
        if self.pfad == "/api/wartung":
            with self.k.aktion:
                erg = self.k.zahlung.wartung()
            return self.json(200, {"ok": not erg["fehler"], "gewechselt": len(erg["gewechselt"]), "fehler_bei": erg["fehler"]})
        if m := re.fullmatch(r"/api/kunden/([a-z0-9-]{1,40})/([a-z-]{1,30})", self.pfad):
            with self.k.aktion:
                return self.json(200, self.kunde_aendern(m.group(1), m.group(2), daten, s["name"]))
        if m := re.fullmatch(r"/api/registrierungen/([0-9]{1,15})/(freigeben|ablehnen)", self.pfad):
            nr = int(m.group(1))
            with self.k.aktion:
                if m.group(2) == "ablehnen":
                    if daten.get("bestaetigt") is not True:
                        raise Antwort(400, "Löscht den Antrag mit allen Angaben – Bestätigung fehlt")
                    self.k.registrierungen.ablehnen(nr, s["name"])
                    return self.json(200, {"ok": True})
                wunsch = daten.get("kennung")
                if wunsch is not None and not isinstance(wunsch, str):
                    raise Antwort(400, "ungültige Kennung")
                return self.json(200, self.k.registrierungen.freigeben(nr, (wunsch or "").strip() or None, s["name"]))
        raise Antwort(404, "nicht gefunden")

    def kunde_aendern(self, kennung: str, aktion: str, daten: dict, wer: str) -> dict:
        """Lebenszyklus eines Kunden (P8b-08, P8c-01/02)."""
        leben = self.k.leben
        if aktion in AKTIONEN:
            return {"ok": True, "status": leben.aktion(kennung, aktion, wer)}
        if aktion == "tarif":
            tarif = daten.get("tarif")
            if not isinstance(tarif, str):
                raise Antwort(400, "ungültiger Tarif")
            leben.tarif_setzen(kennung, tarif or None, wer)
        elif aktion == "kuendigen":
            if not isinstance(daten.get("ende"), str):
                raise Antwort(400, "Vertragsende fehlt")
            ende = leben.kuendigen(kennung, wer, daten["ende"], sofort=True)
            self.k.zahlung.nachziehen(kennung)
            return {"ok": True, "ende": ende}
        elif aktion == "kuendigung-zurueck":
            leben.kuendigung_zuruecknehmen(kennung, wer)
            self.k.zahlung.nachziehen(kennung)
        elif aktion == "loeschen":
            if daten.get("bestaetigt") != kennung:
                raise Antwort(400, "Löscht alle Daten des Kunden endgültig – zur Bestätigung die Kennung eingeben")
            return {"ok": True, **leben.loeschen(kennung, wer, daten.get("unterlagen_uebergeben") is True)}
        else:
            raise Antwort(404, "nicht gefunden")
        return {"ok": True}

    def anmelden(self, daten: dict):
        k, name, passwort = self.k, daten.get("name"), daten.get("passwort")
        if not isinstance(name, str) or not isinstance(passwort, str) or len(name) > 60 or len(passwort) > betrieb.MAX_PASSWORT \
                or re.search("[\ud800-\udfff]", name + passwort):
            raise Antwort(400, "ungültige Anfrage")
        ip = self.client_ip()
        with k.aktion:                                           # nacheinander: gleichzeitige Versuche umgehen die Bremse nicht
            if warten := k.bremse.wartezeit(ip, name):
                raise Antwort(429, f"Zu viele Fehlversuche – bitte in {warten // 60 + 1} Minuten erneut versuchen")
            zugang = k.zugaenge.anmelden(name, passwort)
            if not zugang:
                k.bremse.fehlschlag(ip, name)
                raise Antwort(401, "Name oder Passwort stimmt nicht")
            k.bremse.erfolg(ip, name)
        token = k.sitzung_anlegen(*zugang)
        https = "" if (self.h.headers.get("Host") or "").startswith(("127.0.0.1:", "localhost:")) else "; Secure"
        self.senden(200, b'{"ok": true}', "application/json; charset=utf-8",
                    {"Set-Cookie": f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={DAUER}{https}"})


def bearbeite(handler, k: BetriebKontext, methode: str):
    a = BetriebAnfrage(handler, k)
    try:
        a.pruefe_host()
        a.get() if methode == "GET" else a.post()
    except Antwort as e:
        a.json(e.status, {"fehler": e.fehler, **e.extra})
    except StatusKonflikt as e:
        a.json(409, {"fehler": str(e)})
    except (reg.RegistrierungsFehler, betrieb.BetriebFehler, MandantenFehler, MigrationsFehler) as e:
        log.warning("Betreiber-Verwaltung: %s", e)
        if methode == "GET" or a.pfad == "/api/anmelden" or isinstance(e.__cause__, (sqlite3.Error, OSError)):       # technisch: keine Pfade zeigen
            return a.json(503, {"fehler": "Kundenverzeichnis zurzeit nicht lesbar – bitte erneut versuchen, Details im Protokoll des Servers"})
        a.json(400, {"fehler": str(e)})
    except (sqlite3.Error, OSError):
        log.exception("Betreiber-Verwaltung: %s %s", methode, a.pfad)
        a.json(503, {"fehler": "Zurzeit nicht möglich – bitte erneut versuchen"})
    except Exception:  # noqa: BLE001 – Server soll weiterlaufen
        log.exception("Betreiber-Verwaltung: Fehler bei %s %s", methode, a.pfad)
        a.json(500, {"fehler": "Interner Fehler – Details im Protokoll"})


def erstelle_betrieb(cfg: dict, basis: Path, port: int | None = None, uhr=time.monotonic):
    from ..app import Server
    k = BetriebKontext(cfg, basis, uhr)

    class Handler(BaseHTTPRequestHandler):
        server_version = "Betrieb"
        sys_version = ""
        timeout = 30

        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            bearbeite(self, k, "GET")

        def do_POST(self):
            bearbeite(self, k, "POST")

    server = Server(("127.0.0.1", k.e["port"] if port is None else port), Handler)
    server.kontext = k
    return server


def starte_betrieb(cfg: dict, basis: Path, port: int | None = None):
    if not betrieb.Zugaenge(Plattform(cfg, basis)).namen():
        raise betrieb.BetriebFehler("Noch kein Zugang zur Betreiber-Verwaltung – anlegen mit: python scout.py betrieb zugang NAME")
    server = erstelle_betrieb(cfg, basis, port)
    print(f"Betreiber-Verwaltung: http://127.0.0.1:{server.server_address[1]}/betrieb"
          + (f" · {server.kontext.e['oeffentliche_url']}/betrieb" if server.kontext.e["oeffentliche_url"] else "") + "   (Beenden: Strg+C)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nbeendet")
    finally:
        server.server_close()
