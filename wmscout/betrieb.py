"""Betreiber-Verwaltung (P8b-07, ADR-079): Zugänge des Betreibers und Kennzahlen je Kunde – ohne HTTP (Server: ``web/betrieb.py``).

Der Betreiber sieht Status, Anzahlen, Datum der letzten Anmeldung und Speicherbedarf, **nie** Inserate, Verkäuferdaten oder Namen von
Mitarbeitern eines Kunden. Die Datenbank eines Kunden wird dafür nur lesend geöffnet, ohne Migration.
"""
from __future__ import annotations

import contextlib
import logging
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from . import mandanten, tarife, zustimmung
from .lebenszyklus import Lebenszyklus
from .nutzung import nutzung
from .plattform import GELOESCHT, Plattform
from .team import hash_passwort, pruefe_passwort

log = logging.getLogger("scout.betrieb")

MIN_PASSWORT, MAX_PASSWORT = 12, 200
STANDARD = {"port": 8785, "oeffentliche_url": ""}
# Nur Anzahlen, die Umfang und Betreuungsbedarf zeigen; Ankäufe, Verkäufe und Gebote eines Kunden gehen den Betreiber nichts an
ZAEHLER = {"aktive_nutzer": "aktive Nutzer", "anmeldungen": "Anmeldungen", "aenderungen": "Änderungen", "besichtigungen": "Besichtigungen",
           "verkaufsanfragen": "Verkaufsanfragen"}
_TAILNET = re.compile(r"https://(?:[a-z0-9-]+\.)+ts\.net(?::[0-9]{1,5})?")
_ERSATZ_HASH = hash_passwort("ersatz")                      # gleiche Rechenzeit bei unbekanntem Namen


class BetriebFehler(ValueError):
    """Verständliche Meldung für den Betreiber."""


def einstellungen(cfg: dict) -> dict:
    roh = cfg.get("betrieb") or {}
    if not isinstance(roh, dict):
        raise BetriebFehler("betrieb: erwartet wird ein Abschnitt mit Einträgen")
    e = {**STANDARD, **roh}
    if isinstance(e["port"], bool) or not isinstance(e["port"], int) or not 0 <= e["port"] <= 65535:
        raise BetriebFehler(f"betrieb → port: Zahl bis 65535 erwartet, nicht {e['port']!r}")
    url = str(e["oeffentliche_url"] or "").strip().rstrip("/").lower()
    if url and not _TAILNET.fullmatch(url):
        raise BetriebFehler("betrieb → oeffentliche_url: nur eine Tailscale-Adresse (https://….ts.net) – die Verwaltung gehört nicht ins Internet")
    return {"port": e["port"], "oeffentliche_url": url}


# ---------------------------------------------------------------- Zugänge
class Zugaenge:
    def __init__(self, plattform: Plattform):
        self.plattform = plattform

    def setzen(self, name: str, passwort: str, wer: str) -> None:
        """Zugang anlegen oder Passwort ändern; offene Sitzungen mit dem alten Passwort enden damit."""
        name = " ".join((name or "").split())
        if not 2 <= len(name) <= 60 or not name.isprintable():
            raise BetriebFehler("Name: 2 bis 60 Zeichen")
        if not isinstance(passwort, str) or not MIN_PASSWORT <= len(passwort) <= MAX_PASSWORT:
            raise BetriebFehler(f"Passwort: {MIN_PASSWORT} bis {MAX_PASSWORT} Zeichen")
        h = hash_passwort(passwort)
        with self.plattform.db(schreiben=True) as con:
            con.execute("INSERT INTO betreiber (name, passwort_hash, geaendert) VALUES (?,?,?) "
                        "ON CONFLICT(name) DO UPDATE SET passwort_hash=excluded.passwort_hash, geaendert=excluded.geaendert",
                        (name, h, datetime.now().isoformat(timespec="seconds")))
            self.plattform.protokolliere(con, wer, "zugang_gesetzt", name)

    def loeschen(self, name: str, wer: str) -> None:
        with self.plattform.db(schreiben=True) as con:
            if not con.execute("DELETE FROM betreiber WHERE name=?", (name,)).rowcount:
                raise BetriebFehler(f"Kein Zugang „{name}“")
            self.plattform.protokolliere(con, wer, "zugang_geloescht", name)

    def namen(self) -> list[str]:
        if not self.plattform.pfad.exists():
            return []
        with self.plattform.db() as con:
            return [r[0] for r in con.execute("SELECT name FROM betreiber ORDER BY name")]

    def passwort_hash(self, name: str) -> str | None:
        with self.plattform.db() as con:
            r = con.execute("SELECT passwort_hash FROM betreiber WHERE name=?", (name,)).fetchone()
        return r[0] if r else None

    def anmelden(self, name: str, passwort: str) -> tuple[str, str] | None:
        """(Name wie gespeichert, Hash) oder None. Beides kommt ins Protokoll; ein unbekannter Name nur als „unbekannt“ – dort steht
        sonst leicht ein Passwort, das im falschen Feld gelandet ist."""
        with self.plattform.db() as con:
            r = con.execute("SELECT name, passwort_hash FROM betreiber WHERE name=?", (" ".join(name.split()),)).fetchone()
        ok = pruefe_passwort(passwort, r["passwort_hash"] if r else _ERSATZ_HASH) and r is not None
        with self.plattform.db(schreiben=True) as con:
            self.plattform.protokolliere(con, r["name"] if r else "unbekannt", "anmeldung" if ok else "anmeldung_fehlgeschlagen")
        return (r["name"], r["passwort_hash"]) if ok else None


# ---------------------------------------------------------------- Kennzahlen je Kunde
def kennzahlen(cfg: dict, basis: Path, kennung: str, monat: str | None = None) -> dict:
    """Anzahlen eines Kunden. ``lesbar`` False: Datenbank fehlt oder ist defekt – die Übersicht zeigt die anderen trotzdem."""
    ordner = mandanten.ordner(cfg, basis, kennung)
    erg = {"lesbar": False, "speicher": tarife.ordner_groesse(ordner), "nutzer": None, "mengen": None,
           "letzte_anmeldung": None, "zaehler": dict.fromkeys(ZAEHLER)}
    pfad = ordner / "daten" / "anzeigen.sqlite"
    if not pfad.is_file():
        return erg
    try:
        with contextlib.closing(sqlite3.connect(pfad.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as con:
            con.row_factory = sqlite3.Row
            zaehler = nutzung(SimpleNamespace(con=con), monat)["zaehler"]
            mengen = tarife.zaehle(con, tarife.ordner_groesse(ordner, ("sicherungen",)))
            zuletzt = con.execute("SELECT MAX(zeitpunkt) FROM audit WHERE aktion IN ('login', 'einladung') AND status=200").fetchone()[0]
    except sqlite3.Error as e:
        log.warning("Betreiber-Verwaltung: Zahlen von „%s“ nicht lesbar (%s)", kennung, type(e).__name__)
        return erg
    return {**erg, "lesbar": True, "nutzer": mengen["nutzer"], "mengen": mengen,
            "letzte_anmeldung": zuletzt and zuletzt[:10], "zaehler": {z: zaehler[z] for z in ZAEHLER}}


TITEL = {"agb": "AGB", "av": "AV-Vertrag"}


def uebersicht(leben: Lebenszyklus, zahlung=None) -> list[dict]:
    """Alle Kunden mit Zahlen, Vertragsstand und dem, was ansteht (P8c-01/02); gelöschte ohne Zahlen am Ende."""
    p, erg = leben.plattform, []
    hosts, texte = p.hostnamen(), zustimmung.geltende_texte(p)
    zahlungen = zahlung.eintraege() if zahlung else {}
    for k in p.kunden().values():
        loeschen, wechsel = leben.loeschung_faellig(k), leben.faelliger_wechsel(k)
        z = {"loeschen": loeschen, "wechsel": wechsel and wechsel[0], "hosts": hosts.get(k["kennung"], []), "voll": [],
             "zahlung": zahlung and zahlung.fuer_betreiber(k, zahlungen.get(k["kennung"]))}
        if texte:
            z["zustimmung_offen"] = [f"{TITEL[a]} {texte[a]['version']}" for a in zustimmung.offene(texte, k, p.zustimmungen(k["kennung"]))]
        if k["status"] != GELOESCHT:
            z |= kennzahlen(p.cfg, p.basis, k["kennung"])
            if z["mengen"]:
                z["voll"] = [v for v in tarife.verbrauch(z["mengen"], leben.tarife["liste"].get(k["tarif"])) if v["stufe"]]
            z["unterlagen"] = loeschen and leben.unterlagen_offen(k)
        erg.append({**k, **z})
    return sorted(erg, key=lambda k: k["status"] == GELOESCHT)
