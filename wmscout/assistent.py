"""Einrichtungsassistent beim ersten Login (P8b-06, ADR-078): Firmendaten → Standort → Eingang → Team.

Der Assistent hat keine eigene Datenhaltung: Jeder Schritt speichert über die vorhandenen Wege (Einstellungen, Eingangsadresse, Einladung).
Gemerkt wird je Firma nur, wo es weitergeht (ein Eintrag in ``einstellungen``, kein Wert für die Konfiguration).
"""
from __future__ import annotations

import json
from datetime import datetime

from .firmeneinstellungen import ASSISTENT

SCHRITTE = ("Firma", "Standort", "Eingang", "Team")
FELDER = {1: ("anschreiben.firma", "anschreiben.ansprechpartner", "anschreiben.telefon"), 2: ("anschreiben.plz", "anschreiben.ort")}
STAENDE = ("offen", "spaeter", "fertig")


def lies(con) -> dict | None:
    """{"schritt": 1–4, "stand": …} oder ``None``: noch nie geöffnet (oder Eintrag unlesbar)."""
    r = con.execute("SELECT wert FROM einstellungen WHERE schluessel=?", (ASSISTENT,)).fetchone()
    try:
        w = json.loads(r[0]) if r else None
    except ValueError:
        return None
    if isinstance(w, dict) and type(w.get("schritt")) is int and 1 <= w["schritt"] <= len(SCHRITTE) and w.get("stand") in STAENDE:
        return {"schritt": w["schritt"], "stand": w["stand"]}
    return None


def merke(db, schritt, stand, nutzer_id: int | None) -> dict:
    """Ohne ``schritt`` bleibt der bisherige. Einmal abgeschlossen bleibt abgeschlossen: Wer später noch etwas nachsieht, wird beim nächsten
    Öffnen der App nicht wieder hierher geleitet. ``ValueError`` bei unbekannten Angaben."""
    bisher = lies(db.con) or {"schritt": 1, "stand": "offen"}
    if schritt is None:
        schritt = bisher["schritt"]
    if type(schritt) is not int or not 1 <= schritt <= len(SCHRITTE) or stand not in STAENDE:
        raise ValueError("Unbekannter Schritt")
    if bisher["stand"] == "fertig" or (bisher["stand"] == "spaeter" and stand == "offen"):
        stand = bisher["stand"]                            # auch wer nach „Später“ noch einen Schritt weitergeht, wird nicht wieder umgeleitet
    neu = {"schritt": schritt, "stand": stand}
    with db.transaktion():
        db.con.execute("INSERT INTO einstellungen (schluessel, wert, geaendert_am, geaendert_von) VALUES (?,?,?,?) ON CONFLICT(schluessel) DO UPDATE "
                       "SET wert=excluded.wert, geaendert_am=excluded.geaendert_am, geaendert_von=excluded.geaendert_von",
                       (ASSISTENT, json.dumps(neu), datetime.now().isoformat(timespec="seconds"), nutzer_id))
    return neu


def offen(cfg: dict, con) -> str | None:
    """„start“: beim Öffnen der App zeigen, solange Kontaktdaten fehlen; „hinweis“: nur daran erinnern; ``None``: nichts zu tun. Nur für
    Mandanten: Der eigene Betrieb pflegt config.yaml und findet den Assistenten unter „Einstellungen“."""
    if not cfg.get("mandant"):
        return None
    stand, vollstaendig = (lies(con) or {"stand": None})["stand"], all(_angaben(cfg))
    if stand == "fertig" or (stand is None and vollstaendig):
        return None
    return "hinweis" if vollstaendig or stand == "spaeter" else "start"


def _angaben(cfg: dict) -> list[bool]:
    a = cfg["anschreiben"]
    return [all(a.get(s.split(".")[1]) for s in felder) for felder in FELDER.values()]


def erledigt(cfg: dict, adresse: str | None, nutzer: list[dict]) -> list[bool]:
    """Je Schritt, ob die Angaben da sind – unabhängig davon, auf welchem Weg sie gemacht wurden."""
    return [*_angaben(cfg), bool(adresse), sum(bool(n["aktiv"]) for n in nutzer) > 1]
