"""Überwachung mit Alarm (Phase 8d, ADR-082): antworten die Dienste, sind Sicherungen aktuell, reicht der Speicherplatz, gehen Mails hinaus?

``python scout.py ueberwachung`` zeigt den Zustand. Mit ``--melden`` (Timer alle 5 Minuten) geht eine Mail an den Betreiber, wenn eine Störung
zwei Läufe hintereinander besteht (kein Alarm bei einem Neustart), danach täglich eine Erinnerung und am Ende eine Entwarnung. Die Mails nennen
nur Dienst, Kennung des Kunden und Zahlen. Kein Dauerprozess; den Ausfall des ganzen Servers bemerkt nur eine Prüfung von außen.
"""
from __future__ import annotations

import http.client
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import time
from datetime import datetime
from pathlib import Path

from . import kontomail, mandanten
from .plattform import BEDIENT, SICHERUNGEN, Plattform
from .sicherung import einstellungen as sicherung_einstellungen
from .sicherung import sicherungen

log = logging.getLogger("scout.ueberwachung")

DATEI = "ueberwachung.json"                                  # unter daten/: letzter Lauf und offene Störungen, keine Personendaten
STANDARD = {"email": "", "min_frei_gb": 2, "sicherung_stunden": 30}
ERINNERUNG = 24 * 3600
VERALTET = 3600                                              # so lange ohne Lauf: die Anzeige in /betrieb gilt als veraltet
MAILS_HAENGEN = 3600
ZEITGRENZE = 15                                              # Sekunden je Dienst: ein Import hält die Datenbank bis zu 20 s, der zweite Lauf klärt es


class UeberwachungFehler(ValueError):
    """Verständliche Meldung für den Betreiber."""


def einstellungen(cfg: dict) -> dict:
    roh = cfg.get("ueberwachung") or {}
    if not isinstance(roh, dict):
        raise UeberwachungFehler("config.yaml → ueberwachung: erwartet wird ein Abschnitt mit Einträgen")
    e = {**STANDARD, **roh}
    for name in ("min_frei_gb", "sicherung_stunden"):
        if isinstance(e[name], bool) or not isinstance(e[name], (int, float)) or not 0 < e[name] <= 100_000:
            raise UeberwachungFehler(f"config.yaml → ueberwachung → {name}: Zahl größer als 0 erwartet")
    e["email"] = str(e["email"] or "").strip()
    if e["email"]:
        try:
            kontomail.adresse_pruefen(e["email"])
        except kontomail.KontoMailFehler:
            raise UeberwachungFehler("config.yaml → ueberwachung → email: E-Mail-Adresse erwartet") from None
    return e


# ---------------------------------------------------------------- Prüfungen: je Störung {Schlüssel: Text}
def dienst_antwortet(port: int, host: str | None = None) -> str | None:
    """None oder der Grund. Ein Kunde ohne angelegte Nutzer lehnt Zugriffe von außen ab (``zugriff``) – seine App läuft trotzdem."""
    v = http.client.HTTPConnection("127.0.0.1", port, timeout=ZEITGRENZE)
    try:
        v.request("GET", "/gesund", headers={"Host": host or f"127.0.0.1:{port}"})
        r = v.getresponse()
        inhalt = r.read(10_000)
    except (OSError, http.client.HTTPException) as e:
        return "nicht erreichbar" if isinstance(e, ConnectionRefusedError) else f"keine Antwort ({type(e).__name__})"
    finally:
        v.close()
    if r.status == 403 and host:
        try:
            if json.loads(inhalt).get("grund") == "zugriff":
                return None
        except (ValueError, AttributeError):
            pass
    return None if r.status == 200 else f"antwortet mit Fehler {r.status}"


def _kunden(cfg: dict, basis: Path) -> dict[str, dict]:
    return {k: z for k, z in Plattform(cfg, basis).kunden().items() if z["status"] in BEDIENT}


def pruefe_dienste(cfg: dict, basis: Path) -> dict[str, str]:
    erg = {}

    def merke(schluessel: str, name: str, port: int, host: str | None = None):
        if grund := dienst_antwortet(port, host):
            erg[schluessel] = f"{name}: {grund}"

    def port(abschnitt: str, standard: int) -> int:
        return (cfg.get(abschnitt) or {}).get("port") or standard

    app, kunden = port("app", 8765), _kunden(cfg, basis)
    if kunden:
        hosts = Plattform(cfg, basis).hostnamen()
        for k in kunden:
            if not hosts.get(k):
                erg[f"dienst:app:{k}"] = f"App von Kunde „{k}“: keine Adresse im Kundenverzeichnis"
                continue
            merke(f"dienst:app:{k}", f"App von Kunde „{k}“", app, hosts[k][0])
            if erg.get(f"dienst:app:{k}", "").endswith("nicht erreichbar"):          # die App selbst steht: eine Meldung statt einer je Kunde
                erg = {"dienst:app": "Team-App: nicht erreichbar"}
                break
    else:
        merke("dienst:app", "Team-App", app)
    if (cfg.get("portal") or {}).get("aktiv") is True:
        merke("dienst:portal", "Ankaufsportal", port("portal", 8770))
    if (cfg.get("plattform") or {}).get("aktiv") is True:
        merke("dienst:plattform", "Registrierung", port("plattform", 8775))
    return erg


def pruefe_systemd(ausfuehren=subprocess.run) -> dict[str, str]:
    """Fehlgeschlagene eigene Dienste und Timer-Läufe (Sicherung, Postfach, Fristen …); nur auf einem Server mit systemd."""
    if not Path("/run/systemd/system").is_dir() or not (befehl := shutil.which("systemctl")):
        return {}
    try:
        aus = ausfuehren([befehl, "list-units", "--state=failed", "--plain", "--no-legend", "--no-pager", "wohnmobil-scout-*"],
                         capture_output=True, text=True, timeout=20, check=True).stdout
    except (OSError, subprocess.SubprocessError) as e:
        return {"systemd": f"Zustand der Dienste nicht abfragbar ({type(e).__name__})"}
    namen = [z.split()[0] for z in aus.splitlines() if z.strip()]
    return {f"unit:{n}": f"{n} ist fehlgeschlagen (journalctl -u {n} -n 50)" for n in namen if not n.startswith("wohnmobil-scout-ueberwachung")}


def pruefe_sicherungen(cfg: dict, basis: Path, stunden: float, jetzt: float) -> dict[str, str]:
    erg = {}

    def pruefe(schluessel: str, name: str, ordner: Path, stem: str, seit: float):
        """``seit``: so lange gibt es die Daten schon – ein neuer Kunde hat bis zur ersten Nacht noch keine Sicherung."""
        letzte = max((p.stat().st_mtime for p in sicherungen(ordner, stem)), default=None)
        if jetzt - (seit if letzte is None else letzte) > stunden * 3600:
            erg[schluessel] = f"Sicherung {name}: " + ("fehlt" if letzte is None else f"zuletzt am {datetime.fromtimestamp(letzte):%d.%m.%Y %H:%M}")

    p, kunden = Plattform(cfg, basis), _kunden(cfg, basis)
    if kunden:
        aelteste = min(datetime.fromisoformat(z["angelegt"]).timestamp() for z in kunden.values())
        pruefe("sicherung:verzeichnis", "des Kundenverzeichnisses", p.wurzel / SICHERUNGEN, p.pfad.stem, aelteste)
    for k, z in kunden.items():
        try:
            m = mandanten.mandant_cfg(cfg, basis, k)
            db = basis / m["ausgabe"]["datenbank"]
            if db.is_file():
                pruefe(f"sicherung:{k}", f"von Kunde „{k}“", sicherung_einstellungen(m, basis)[0], db.stem, datetime.fromisoformat(z["angelegt"]).timestamp())
        except (ValueError, OSError) as e:
            erg[f"sicherung:{k}"] = f"Sicherung von Kunde „{k}“ nicht prüfbar ({type(e).__name__})"
    if not kunden:
        db = basis / cfg["ausgabe"]["datenbank"]
        if db.is_file():
            pruefe("sicherung", "der Datenbank", sicherung_einstellungen(cfg, basis)[0], db.stem, 0)
    return erg


def pruefe_speicherplatz(ordner: Path, min_frei_gb: float) -> dict[str, str]:
    frei = shutil.disk_usage(ordner).free / 1024**3
    return {"speicherplatz": f"Speicherplatz: nur noch {f'{frei:.1f}'.replace('.', ',')} GB frei"} if frei < min_frei_gb else {}


def pruefe_mails(cfg: dict, basis: Path, jetzt: float) -> dict[str, str]:
    if not kontomail.einstellungen(cfg).aktiv:
        return {}
    n = kontomail.Warteschlange(basis).haengend(jetzt - MAILS_HAENGEN)
    return {"mails": f"Mailversand: {n} Mail{'s' if n > 1 else ''} seit über einer Stunde nicht zugestellt (python scout.py kontomail status)"} if n else {}


def pruefe(cfg: dict, basis: Path, jetzt: float | None = None) -> dict[str, str]:
    """Alle Störungen. Scheitert eine Prüfung selbst, ist das ebenfalls eine – die übrigen laufen weiter."""
    e, jetzt, erg = einstellungen(cfg), time.time() if jetzt is None else jetzt, {}
    for name, f in {"Dienste": lambda: pruefe_dienste(cfg, basis), "systemd": pruefe_systemd,
                    "Sicherungen": lambda: pruefe_sicherungen(cfg, basis, e["sicherung_stunden"], jetzt),
                    "Speicherplatz": lambda: pruefe_speicherplatz(basis, e["min_frei_gb"]),
                    "Mails": lambda: pruefe_mails(cfg, basis, jetzt)}.items():
        try:
            erg |= f()
        except (ValueError, OSError, sqlite3.Error) as ex:
            log.warning("Überwachung: Prüfung %s fehlgeschlagen (%s)", name, type(ex).__name__)
            erg[f"pruefung:{name}"] = f"Prüfung „{name}“ nicht möglich ({type(ex).__name__})"
    return erg


# ---------------------------------------------------------------- Melden
def lies_stand(basis: Path) -> dict | None:
    """Ergebnis des letzten Laufs mit ``--melden``; None = noch keiner (oder Datei beschädigt)."""
    try:
        s = json.loads((basis / "daten" / DATEI).read_text(encoding="utf-8"))
        return {"zeit": float(s["zeit"]), "mailfehler": bool(s["mailfehler"]), "stoerungen": {
            str(k): {"text": str(v["text"]), "seit": float(v["seit"]), "laeufe": int(v["laeufe"]), "gemeldet": v["gemeldet"] and float(v["gemeldet"])}
            for k, v in s["stoerungen"].items()}}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _schreibe_stand(basis: Path, stand: dict) -> None:
    ziel = basis / "daten" / DATEI
    ziel.parent.mkdir(parents=True, exist_ok=True)
    teil = ziel.with_suffix(".teil")
    teil.write_text(json.dumps(stand, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(teil, ziel)


def _zeit(t: float) -> str:
    return f"{datetime.fromtimestamp(t):%d.%m.%Y %H:%M}"


def nachricht(neu: list[dict], offen: list[dict], behoben: list[dict]) -> tuple[str, str]:
    betreff = f"Störung: {neu[0]['text']}" if len(neu) == 1 else f"{len(neu)} Störungen" if neu else \
        f"Weiterhin gestört: {len(offen)} offen" if offen else "Entwarnung: alles wieder in Ordnung"
    teile = [f"{titel}\n" + "\n".join(f"- {x['text']} (seit {_zeit(x['seit'])})" for x in liste)
             for titel, liste in (("Neu:", neu), ("Weiterhin offen:", offen), ("Wieder in Ordnung:", behoben)) if liste]
    return f"Wohnmobil-Scout – {betreff}"[:200], "\n\n".join(teile) + "\n\nZustand auf dem Server ansehen: python scout.py ueberwachung\n"


def sende(cfg: dict, betreff: str, text: str, verbinde=kontomail.verbinden) -> None:
    """Direkt über SMTP, nicht über die Warteschlange: Deren Versand läuft in der App, die gerade ausgefallen sein kann."""
    an, e = einstellungen(cfg)["email"], kontomail.einstellungen(cfg)
    if not an:
        raise UeberwachungFehler("Kein Empfänger: config.yaml → ueberwachung → email")
    if not e.aktiv:
        raise UeberwachungFehler("Für Alarm-Mails wird der Mailversand gebraucht: config.yaml → konto_mails → aktiv: true")
    s = verbinde(e)
    try:
        s.send_message(kontomail.nachricht(e, an, betreff, text))
    finally:
        s.close()


def melde(cfg: dict, basis: Path, stoerungen: dict[str, str], jetzt: float | None = None, senden=sende) -> dict:
    """Stand fortschreiben und bei Bedarf eine Mail senden. ``mail``: gesendet?, ``mailfehler``: Grund, wenn eine fällige Mail nicht hinausging –
    dann gilt nichts als gemeldet, und der nächste Lauf versucht es erneut."""
    jetzt = time.time() if jetzt is None else jetzt
    vorher = (lies_stand(basis) or {"stoerungen": {}})["stoerungen"]
    stand = {}
    for k, text in stoerungen.items():
        v = vorher.get(k, {"seit": jetzt, "laeufe": 0, "gemeldet": None})
        stand[k] = {**v, "text": text, "laeufe": v["laeufe"] + 1}
    behoben = {k: v for k, v in vorher.items() if k not in stoerungen and v["gemeldet"]}
    neu = [k for k, v in stand.items() if not v["gemeldet"] and v["laeufe"] >= 2]
    offen = [k for k, v in stand.items() if v["gemeldet"]]
    erinnern = any(jetzt - stand[k]["gemeldet"] >= ERINNERUNG for k in offen)
    erg = {"mail": False, "mailfehler": None}
    if neu or behoben or erinnern:
        try:
            senden(cfg, *nachricht([stand[k] for k in neu], [stand[k] for k in offen], list(behoben.values())))
            erg["mail"] = True
            for k in (*neu, *offen):
                stand[k]["gemeldet"] = jetzt
        except Exception as ex:  # noqa: BLE001 – Netz, Anmeldung, Einrichtung: der Stand muss trotzdem gespeichert werden
            erg["mailfehler"] = str(ex) if isinstance(ex, UeberwachungFehler) else kontomail._einordnen(ex)[0]
            log.error("Überwachung: Alarm nicht versendet – %s", erg["mailfehler"])
            stand |= behoben                                     # Entwarnung beim nächsten Lauf nachholen
    _schreibe_stand(basis, {"zeit": jetzt, "mailfehler": bool(erg["mailfehler"]), "stoerungen": stand})
    return erg


def anzeige(basis: Path, jetzt: float | None = None) -> dict:
    """Für die Betreiber-Verwaltung: wann zuletzt geprüft, was ist offen."""
    s, jetzt = lies_stand(basis), time.time() if jetzt is None else jetzt
    if s is None:
        return {"zeit": None, "veraltet": False, "mailfehler": False, "stoerungen": []}
    return {"zeit": _zeit(s["zeit"]), "veraltet": jetzt - s["zeit"] > VERALTET, "mailfehler": s["mailfehler"],
            "stoerungen": [{"text": v["text"], "seit": _zeit(v["seit"])} for v in s["stoerungen"].values()]}
