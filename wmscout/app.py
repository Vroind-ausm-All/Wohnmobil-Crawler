"""Lokale Browser-App:  python scout.py app

Wohnmobil anklicken → Bewertung + fertiges Anschreiben; „✉ Anschreiben“ kopiert den Text, öffnet die
Anzeige und speichert den Status „kontaktiert“ (samt gesendetem Text) direkt in der Datenbank.
Solange die App läuft, sucht sie in einstellbaren Abständen selbst nach neuen Anzeigen (config.yaml → app).
Der Server lauscht nur auf 127.0.0.1 – er ist von anderen Rechnern aus nicht erreichbar.
"""
from __future__ import annotations

import contextlib
import logging
import secrets
import sys
import threading
import time
import webbrowser
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path

from .ausgabe import schreibe_ausgaben
from .benachrichtigung import sende_mail
from .bewertung.neuigkeit import gesenkt_seit
from .bearbeitung import reservierung_tage
from .bewertung.auswertung import bewerte_alle
from .datenbank import Datenbank, wal_aktiv
from .laufsperre import Laufsperre
from .importer import Importer
from .sicherung import sicherung_ordner
from .team import lade_team_sicht
from .web.api import Kontext, bearbeite
from .web.sicherheit import SICHERHEITS_KOPF
from . import bewertungsverlauf, datenrechte, kontomail, mandanten
from .lebenszyklus import KundenKonto, Lebenszyklus
from .zahlung import Zahlung
from .zustimmung import Zustimmung
from .plattform import BEDIENT, GELOESCHT, SCHREIBBAR, Plattform
from .sicherung import sicherung_ordner as _sicherung_ordner

log = logging.getLogger("scout")


class Suchlauf:
    """Crawl im Hintergrund – höchstens einer gleichzeitig, mit eigener DB-Verbindung."""

    def __init__(self, cfg: dict, db_pfad: str, basis: Path):
        self.cfg, self.db_pfad, self.basis = cfg, db_pfad, basis
        self.thread: threading.Thread | None = None
        self.letzter_start: str | None = None
        self.cfg_kopie = lambda: self.cfg    # Momentaufnahme je Lauf: Änderungen in der Oberfläche gelten ab dem nächsten (P8b-05)
        self.gesperrt = lambda: False        # Mandant vom Betreiber gesperrt (P8b-07)? Fragt auch die App vor jeder Änderung
        self.bei_ende: list = []           # Rückrufe mit den bewerteten Zeilen (Cache leeren, WhatsApp …)
        self.stand = {"laeuft": False, "meldung": "", "fehler": None, "ende": None, "neue_treffer": 0, "preissenkungen": 0,
                      "nachfassen": 0, "naechste_auto": None}
        lauf = self

        class Meldungen(logging.Handler):
            def emit(self, record):                # nur der eigene Suchlauf-Thread: sonst sähe ein Mandant Meldungen über andere
                if lauf.stand["laeuft"] and lauf.thread and record.thread == lauf.thread.ident:
                    lauf.stand["meldung"] = record.getMessage()

        self._meldungen = Meldungen(logging.INFO)
        log.addHandler(self._meldungen)

    def abmelden(self):
        log.removeHandler(self._meldungen)

    def oeffne_datenbank(self) -> Datenbank:
        """Eigene Verbindung; Sicherungsordner aus config.yaml (sicherung -> ordner), nicht der Standard neben der Datenbank."""
        return Datenbank(self.db_pfad, sicherung_ordner(self.cfg, self.basis), wal=wal_aktiv(self.cfg))

    def starte(self, ausloeser: str = "manuell") -> bool:
        """``ausloeser``: „manuell“ (Knopf) oder „auto“ (Auto-Suche: beachtet Intervalle je Quelle und die Pause nach einer Sperre, P4-04)."""
        if self.thread and self.thread.is_alive():
            return False
        if self.gesperrt():
            self.stand.update(meldung="Zugang gesperrt – es werden keine neuen Inserate geholt.")
            return False
        sperre = Laufsperre(self.db_pfad)          # auch gegen „scout.py lauf“ aus der Aufgabenplanung (anderer Prozess)
        if not sperre.erwerben():
            self.stand.update(meldung="Es läuft bereits ein Suchlauf (z. B. geplante Aufgabe) – diesmal nicht gestartet.")
            return False
        self.letzter_start = datetime.now().isoformat(timespec="seconds")
        self.stand.update(laeuft=True, meldung="Suche startet …", fehler=None, ende=None)
        self.thread = threading.Thread(target=self._lauf, args=(sperre, ausloeser), daemon=True)
        try:
            self.thread.start()
        except BaseException:
            sperre.freigeben()
            self.stand.update(laeuft=False)
            raise
        return True

    def _lauf(self, sperre: Laufsperre | None = None, ausloeser: str = "manuell"):
        try:
            cfg, db = self.cfg_kopie(), self.oeffne_datenbank()
            importer = Importer(cfg, db)
            importer.ausloeser, importer.intervall_beachten = ausloeser, ausloeser == "auto"
            stat = importer.lauf(cfg["suchen"])
            datenrechte.frist_anwenden(db, cfg, self.basis, (self.basis / self.db_pfad).parent / "fotos")
            # wie „python scout.py lauf“: Report/CSV/Anschreiben-Dateien aktualisieren, ggf. Mail
            zeilen = bewerte_alle(cfg, db, self.basis, lauf_start=self.letzter_start)
            bewertungsverlauf.merken(db, zeilen)                   # Verlauf von Bewertung und Deal-Score (P5-07)
            sende_mail(cfg, zeilen, schreibe_ausgaben(cfg, zeilen, self.basis, fehler=stat["fehler"],
                                                team=lade_team_sicht(db, reservierung_tage(cfg))), seit=self.letzter_start)
            for rueckruf in self.bei_ende:
                try:
                    rueckruf(zeilen)
                except Exception:  # noqa: BLE001 – Benachrichtigungen dürfen den Lauf nicht stören
                    log.exception("Nachbearbeitung nach Suchlauf fehlgeschlagen")
            neue = sum(1 for z in zeilen if z["neu"] and z["bereit"])
            gesenkt = len(gesenkt_seit(zeilen, self.letzter_start))        # deutliche Preissenkungen in diesem Lauf (P4-03)
            uebersprungen = "".join(f" · übersprungen: {u['quelle']} ({u['grund']})" for u in stat.get("uebersprungen", []))
            quellen = {e.get("quelle", "kleinanzeigen") for e in cfg["suchen"]}
            alle_uebersprungen = bool(quellen) and quellen <= {u["quelle"] for u in stat.get("uebersprungen", [])}
            nur_abgeschaltet = alle_uebersprungen and all(u["grund"] in ("deaktiviert", "nicht freigegeben")
                                                        for u in stat.get("uebersprungen", []))
            meldung = ("Keine Angebote abgerufen: Alle Suchquellen sind deaktiviert oder nicht freigegeben. "
                       "Das ist kein Parserfehler. Bitte Status /status prüfen; gespeicherte HTML-Seiten oder "
                       "freigegebene Datenkanäle verwenden."
                       if nur_abgeschaltet else
                       "Keine Angebote abgerufen: Alle Suchquellen wurden in diesem Lauf übersprungen. "
                       "Gründe und nächsten Versuch unter /status prüfen."
                       if alle_uebersprungen else
                       f"Fertig: {stat['neu']} neue Anzeigen, davon {neue} mit Anschreiben · {stat['preis']} Preissenkungen"
                       f"{f', davon {gesenkt} deutlich' if gesenkt else ''}")
            self.stand.update(fehler=stat["fehler"], neue_treffer=neue, preissenkungen=gesenkt,
                              nachfassen=sum(1 for z in zeilen if z["nachfassen"]), meldung=meldung + uebersprungen)
        except Exception as e:  # noqa: BLE001 – Fehler in der Oberfläche anzeigen statt Thread sterben lassen
            log.exception("Suchlauf fehlgeschlagen")
            self.stand.update(fehler=str(e), meldung="Suchlauf fehlgeschlagen")
        finally:
            if sperre is not None:
                sperre.freigeben()
            self.stand.update(laeuft=False, ende=datetime.now().isoformat(timespec="seconds"))


class AutoSuche:
    """Startet den Suchlauf alle N Stunden (nur im eingestellten Zeitfenster), solange die App läuft."""

    def __init__(self, cfg: dict, suchlauf: Suchlauf):
        a = cfg.get("app") or {}
        self.stunden = float(a.get("auto_suche_stunden") or 0)
        self.von, self.bis = int(a.get("auto_suche_von", 7)), int(a.get("auto_suche_bis", 21))
        self.suchlauf = suchlauf
        self.halt = threading.Event()               # nur für Tests und geordnetes Beenden

    def naechste(self, letzter: datetime | None, jetzt: datetime) -> datetime:
        t = max(jetzt, letzter + timedelta(hours=self.stunden)) if letzter else jetzt
        if t.hour < self.von:
            t = t.replace(hour=self.von, minute=0, second=0)
        elif t.hour >= self.bis:
            t = (t + timedelta(days=1)).replace(hour=self.von, minute=0, second=0)
        return t

    def starte(self):
        if self.stunden > 0:
            threading.Thread(target=self._schleife, daemon=True).start()

    def _schritt(self, db: Datenbank) -> bool:
        """Ein Durchgang: nächsten Termin berechnen und anzeigen, bei Fälligkeit den Suchlauf starten."""
        ende = self.suchlauf.stand["ende"]
        letzter = max(filter(None, [db.letzter_lauf(), datetime.fromisoformat(ende) if ende else None]),
                      default=None)
        jetzt = datetime.now()
        faellig = self.naechste(letzter, jetzt)
        self.suchlauf.stand["naechste_auto"] = faellig.isoformat(timespec="minutes")
        if faellig <= jetzt and not self.suchlauf.stand["laeuft"] and self.suchlauf.starte("auto"):
            log.info("Automatische Suche startet")
            return True
        return False

    def _schleife(self):
        db = None
        while True:
            try:
                if db is None:
                    db = self.suchlauf.oeffne_datenbank()    # eigene Verbindung für diesen Thread
                self._schritt(db)
            except Exception:  # noqa: BLE001 – ein Fehler darf die Auto-Suche nicht dauerhaft beenden (P1-11b)
                log.exception("Automatische Suche: Durchgang fehlgeschlagen – nächster Versuch in einer Minute")
                with contextlib.suppress(Exception):     # Verbindung beim nächsten Durchgang neu öffnen
                    db.con.close()
                db = None
            if self.halt.wait(60):
                return


def baue_handler(k: Kontext | None = None, waehle=None):
    """Einzelbetrieb: ein Kontext. Mandanten (G2): ``waehle(host) -> Kontext | None`` – allein der Hostname entscheidet."""
    class Handler(BaseHTTPRequestHandler):
        server_version = "WohnmobilScout"
        sys_version = ""                 # keine Python-Version im Server-Kopf (G0)
        timeout = 30                     # langsame/hängende Verbindungen nach 30 s schließen (Slowloris, G0)

        def log_message(self, fmt, *args):
            log.debug("app: " + fmt, *args)

        def _kontext(self) -> Kontext | None:
            if waehle is None:
                return k
            gewaehlt = waehle((self.headers.get("Host") or "").strip().lower())
            if gewaehlt is None:            # unbekannter Hostname: Inhalt nicht lesen, keine Mandanten verraten
                body = b'{"fehler": "Dieser Hostname ist nicht freigegeben"}'
                self.send_response(403)
                for name, wert in {"Content-Type": "application/json; charset=utf-8", "Content-Length": str(len(body)),
                                   "Cache-Control": "no-store", **SICHERHEITS_KOPF}.items():
                    self.send_header(name, wert)
                self.end_headers()
                self.wfile.write(body)
            return gewaehlt

        def do_GET(self):
            if kx := self._kontext():
                bearbeite(self, kx, "GET")

        def do_POST(self):
            if kx := self._kontext():
                bearbeite(self, kx, "POST")

    Handler.kontext = k                  # für Diagnose und Tests (z. B. Live-Verbindungen zählen)
    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        """Abgebrochene Verbindungen (Gegenseite schließt nach früher 400/403/413) sind kein Serverfehler."""
        if isinstance(sys.exc_info()[1], ConnectionError):
            return
        super().handle_error(request, client_address)


def erstelle_server(cfg: dict, db: Datenbank, basis: Path, port: int = 8765) -> tuple[HTTPServer, str, Suchlauf]:
    """Lauscht nur auf 127.0.0.1. Handys erreichen die App über `tailscale serve` (HTTPS), siehe docs/HANDY-APP.md."""
    k, suchlauf = _kontext(cfg, db, basis)
    server = Server(("127.0.0.1", port), baue_handler(k))
    return server, k.token, suchlauf


def _kontext(cfg: dict, db: Datenbank, basis: Path) -> tuple[Kontext, Suchlauf]:
    db_pfad = basis / cfg["ausgabe"]["datenbank"]
    suchlauf = Suchlauf(cfg, str(db_pfad), basis)
    k = None
    try:
        k = Kontext(cfg, db, basis, secrets.token_urlsafe(18), suchlauf, db_pfad.parent / "fotos")
        suchlauf.cfg_kopie = k.cfg_kopie
        suchlauf.bei_ende.append(lambda zeilen: (k.veraendert(), k.whatsapp.neue_treffer(zeilen), k.live.melde("suchlauf")))
        datenrechte.frist_anwenden(db, cfg, basis, db_pfad.parent / "fotos")      # auch ohne Suchlauf/Import (P1-14a)
    except BaseException:                                    # Mandanten werden zur Laufzeit geöffnet: nichts liegen lassen (P8b-02)
        suchlauf.abmelden()
        if k is not None:
            k.audit.con.close()
        raise
    return k, suchlauf


class Mandantenwahl:
    """Hostname → Kontext (P8b-02). Jede Anfrage wird gegen das Kundenverzeichnis geprüft: Wechselt eine Adresse den Kunden oder ist er
    nicht mehr bedient, landet sie nie beim bisherigen Mandanten. Ein neuer Mandant wird beim ersten Aufruf geöffnet. Ist das Verzeichnis
    gerade gesperrt, gilt für bekannte Hostnamen die letzte Zuordnung."""
    PAUSE = 30                           # Sekunden, bis ein Mandant nach einem Fehler erneut geöffnet bzw. dieselbe Störung erneut gemeldet wird

    def __init__(self, grund_cfg: dict, basis: Path, plattform: Plattform):
        self.cfg, self.basis, self.plattform = grund_cfg, basis, plattform
        self.lokal: dict[str, Kontext] = {}                      # 127.0.0.1/localhost → Mandant aus --lokal
        self.nach_host: dict[str, Kontext] = {}
        self.kontexte: dict[str, tuple[Kontext, Suchlauf]] = {}
        self.gesperrt: set[str] = set()  # letzter bekannter Stand, gebraucht nur bei gestörtem Verzeichnis
        self.bei_neu = None              # Rückruf(kontext, suchlauf) für später geöffnete Mandanten (Auto-Suche)
        self._sperre, self._pause = threading.Lock(), {}

    def _pausiert(self, was: str) -> bool:
        """True, solange die Pause läuft; sonst beginnt sie jetzt."""
        if self._pause.get(was, 0) > time.monotonic():
            return True
        self._pause[was] = time.monotonic() + self.PAUSE
        return False

    def _merke(self, kennung: str, gesperrt: bool) -> bool:
        (self.gesperrt.add if gesperrt else self.gesperrt.discard)(kennung)
        return gesperrt

    def ist_gesperrt(self, kennung: str) -> bool:
        try:
            return self._merke(kennung, self.plattform.status(kennung) not in SCHREIBBAR)
        except mandanten.MandantenFehler:
            return kennung in self.gesperrt

    def __call__(self, host: str) -> Kontext | None:
        if host in self.lokal:
            k = self.lokal[host]
            try:
                return None if self.plattform.status(k.cfg["mandant"]["kennung"]) == GELOESCHT else k
            except mandanten.MandantenFehler:
                return k
        if not host or len(host) > 260:
            return None
        try:
            treffer = self.plattform.bedienter_mandant(host)
        except mandanten.MandantenFehler as e:
            if not self._pausiert(""):
                log.error("%s – bekannte Adressen werden nach letztem Stand bedient", e)
            return self.nach_host.get(host)
        if treffer is None:
            self.nach_host.pop(host, None)
            return None
        self._merke(*treffer)
        kennung = treffer[0]
        k = self.nach_host.get(host)
        if k is not None and k.cfg["mandant"]["kennung"] == kennung:
            return k
        return self._zuordnen(host, kennung)

    def oeffne(self, cfg: dict) -> Kontext:
        db = Datenbank(str(self.basis / cfg["ausgabe"]["datenbank"]), str(_sicherung_ordner(cfg, self.basis)), wal=wal_aktiv(cfg))
        try:
            k, suchlauf = _kontext(cfg, db, self.basis)
        except BaseException:
            db.con.close()
            raise
        kennung = cfg["mandant"]["kennung"]
        suchlauf.gesperrt = lambda: self.ist_gesperrt(kennung)
        k.konto = KundenKonto(self.plattform, kennung)
        zahlung = Zahlung(self.plattform, k.konto.leben)
        if zahlung.bereit or (zahlung.stripe and zahlung.eintrag(kennung)):          # abgeschaltet: Rechnungen und laufendes Abo bleiben
            k.konto.zahlung = zahlung
        if zahlung.e["aktiv"] and not zahlung.bereit:
            log.error("Bezahlung ausgeschaltet: %s", "; ".join(zahlung.gruende()))
        k.zustimmung = Zustimmung(self.plattform, kennung)
        self.kontexte[kennung] = (k, suchlauf)
        return k

    def _zuordnen(self, host: str, kennung: str) -> Kontext | None:
        with self._sperre:                                       # gleichzeitige erste Aufrufe: genau ein Kontext je Mandant
            offen = self.kontexte.get(kennung)
            if offen and host in mandanten.hosts(offen[0].cfg):
                self.nach_host[host] = offen[0]
                return offen[0]
            self.nach_host.pop(host, None)                       # gehörte bisher einem anderen Kunden
            if self._pause.get(kennung, 0) > time.monotonic():
                return None
            try:
                if offen:
                    raise mandanten.MandantenFehler("neue Adresse – sie gilt nach einem Neustart der App")
                cfg = mandanten.mandant_cfg(self.cfg, self.basis, kennung)
                if host not in mandanten.hosts(cfg):
                    raise mandanten.MandantenFehler("Adresse in mandant.yaml passt nicht zum Kundenverzeichnis – python scout.py mandant abgleich")
                k = self.oeffne(cfg)
            except Exception as e:  # noqa: BLE001 – ein fehlerhafter Mandant darf die anderen nicht stören
                self._pausiert(kennung)
                log.error("Mandant „%s“ nicht geöffnet: %s", kennung, e, exc_info=not isinstance(e, ValueError))
                return None
            self.nach_host[host] = k
            log.info("Mandant „%s“ geöffnet", kennung)
            if self.bei_neu:
                try:
                    self.bei_neu(*self.kontexte[kennung])
                except Exception:  # noqa: BLE001 – z. B. ungültige Angaben zur Auto-Suche; die App selbst läuft
                    log.exception("Mandant „%s“: Auto-Suche nicht gestartet", kennung)
            return k


def erstelle_server_mandanten(grund_cfg: dict, basis: Path, port: int = 8765, lokal: str | None = None) -> HTTPServer:
    """Mandantenbetrieb (G2, ADR-033): je Mandant eigene Datenbank, eigener Kontext (Sperre, Live, Audit, Suchlauf). Der Hostname
    der Anfrage wählt den Mandanten; 127.0.0.1/localhost nur, wenn ``lokal`` einen Mandanten benennt. ``MandantenFehler``,
    wenn die Mandanten nicht eindeutig sind – dann startet nichts. Bestehende Ordner kommen dabei ins Kundenverzeichnis; später
    angelegte Mandanten öffnet ``Mandantenwahl`` beim ersten Aufruf."""
    liste = mandanten.alle(grund_cfg, basis)
    if lokal and lokal not in {c["mandant"]["kennung"] for c in liste}:
        raise mandanten.MandantenFehler(f"--lokal {lokal}: kein solcher Mandant")
    plattform = Plattform(grund_cfg, basis)
    Lebenszyklus(plattform)                      # falsche Angaben unter kunden/tarife vor dem Start melden
    plattform.abgleich()
    kunden = plattform.kunden()
    if lokal and kunden[lokal]["status"] not in BEDIENT:
        raise mandanten.MandantenFehler(f"--lokal {lokal}: Mandant ist nicht aktiv")
    wahl = Mandantenwahl(grund_cfg, basis, plattform)
    wahl.gesperrt = {k for k, x in kunden.items() if x["status"] not in SCHREIBBAR}
    for cfg in liste:
        if kunden[cfg["mandant"]["kennung"]]["status"] in BEDIENT:
            wahl.nach_host.update(dict.fromkeys(mandanten.hosts(cfg), wahl.oeffne(cfg)))
    server = Server(("127.0.0.1", port), baue_handler(waehle=wahl))
    if lokal:                                    # erst nach dem Binden: tatsächlicher Port (auch bei Port 0)
        p = server.server_address[1]
        wahl.lokal[f"127.0.0.1:{p}"] = wahl.lokal[f"localhost:{p}"] = wahl.kontexte[lokal][0]
    server.mandanten, server.wahl = wahl.kontexte, wahl
    return server


def starte_mandanten(grund_cfg: dict, basis: Path, port: int | None = None, lokal: str | None = None):
    port = port or (grund_cfg.get("app") or {}).get("port", 8765)
    try:
        server = erstelle_server_mandanten(grund_cfg, basis, port, lokal)
    except OSError:
        print(f"Port {port} ist belegt – läuft die App schon? Sonst: python scout.py app --mandanten --port {port + 1}")
        return
    print(f"Wohnmobil-Scout (Mandantenbetrieb) auf 127.0.0.1:{port}   (Beenden: Strg+C)")
    for kennung, (k, suchlauf) in server.mandanten.items():
        auto = AutoSuche(k.cfg, suchlauf)
        print(f"  {kennung:<16} {k.cfg['mandant']['name']:<28} {', '.join(sorted(mandanten.hosts(k.cfg)))}"
              + (f"  · Auto-Suche alle {auto.stunden:g} h" if auto.stunden > 0 else ""))
        auto.starte()
    server.wahl.bei_neu = lambda k, suchlauf: AutoSuche(k.cfg, suchlauf).starte()
    kontomail.Versand(grund_cfg, basis).starte()                # nur bei konto_mails.aktiv (P8b-01)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nbeendet")
    finally:
        server.server_close()


def starte(cfg: dict, db: Datenbank, basis: Path, port: int | None = None, browser: bool = True):
    port = port or (cfg.get("app") or {}).get("port", 8765)
    try:
        server, _, suchlauf = erstelle_server(cfg, db, basis, port)
    except OSError:
        print(f"Port {port} ist belegt – läuft die App schon? Sonst: python scout.py app --port {port + 1}")
        return
    url = f"http://127.0.0.1:{port}/"
    print(f"Wohnmobil-Scout läuft auf {url}   (Beenden: Strg+C)")
    oeffentlich = (cfg.get("app") or {}).get("oeffentliche_url")
    if oeffentlich:
        print(f"Handy-App fürs Team: {oeffentlich.rstrip('/')}/m")
    auto = AutoSuche(cfg, suchlauf)
    if auto.stunden > 0:
        print(f"Automatische Suche alle {auto.stunden:g} Stunden zwischen {auto.von} und {auto.bis} Uhr.")
    auto.starte()
    kontomail.Versand(cfg, basis).starte()                      # nur bei konto_mails.aktiv (P8b-01)
    if browser:
        threading.Timer(0.6, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nbeendet")
    finally:
        server.server_close()
