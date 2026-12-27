"""Tarife und Kontingente (P8c-01, ADR-080): Grenzen aus ``config.yaml → tarife``, Verbrauch aus den vorhandenen Daten (``nutzung.py``).

Überschreitungen sind zuerst nur ein Hinweis (80 % und 100 %). Mit ``hart: true`` sind nur Neuanlagen gesperrt – Lesen, Export und das
Abschließen laufender Vorgänge nie. Kunden ohne Tarif haben keine Grenzen.
"""
from __future__ import annotations

import contextlib
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

from .mandanten import MandantenFehler
from .nutzung import nutzung
from .team import HAENDLER

GRENZEN = {"nutzer": "Zugänge im Team", "standorte": "Standorte", "verkaufsanfragen": "Verkaufsanfragen in diesem Monat", "speicher_mb": "Speicher in MB"}
HINWEIS_AB = 0.8


class TarifFehler(MandantenFehler):
    """Verständliche Meldung zur Konfiguration."""


def einstellungen(cfg: dict) -> dict:
    """{"hart", "standard", "liste": {kennung: {"name", <Grenze>: Zahl | None}}} – None bzw. 0 = unbegrenzt."""
    roh = cfg.get("tarife") or {}
    if not isinstance(roh, dict) or set(roh) - {"hart", "standard", "liste"}:
        raise TarifFehler("tarife: erwartet werden hart, standard und liste")
    hart, standard, liste = roh.get("hart", False), roh.get("standard") or None, roh.get("liste") or {}
    if not isinstance(hart, bool):
        raise TarifFehler("tarife → hart: true oder false erwartet")
    if not isinstance(liste, dict):
        raise TarifFehler("tarife → liste: je Tarif ein Eintrag mit Grenzen erwartet")
    erg = {}
    for k, t in liste.items():
        if not isinstance(k, str) or not isinstance(t, dict) or set(t) - {"name", *GRENZEN}:
            raise TarifFehler(f"tarife → liste → {k}: erlaubt sind name, {', '.join(GRENZEN)}")
        for g in GRENZEN:
            w = t.get(g)
            if w is not None and (isinstance(w, bool) or not isinstance(w, int) or w < 0):
                raise TarifFehler(f"tarife → liste → {k} → {g}: ganze Zahl ≥ 0 erwartet (0 = unbegrenzt), nicht {w!r}")
        erg[k] = {"name": str(t.get("name") or k), **{g: t.get(g) or None for g in GRENZEN}}
    if standard is not None and standard not in erg:
        raise TarifFehler(f"tarife → standard: „{standard}“ steht nicht in der Liste")
    return {"hart": hart, "standard": standard, "liste": erg}


def ordner_groesse(ordner: Path, ohne: tuple[str, ...] = ()) -> int:
    summe = 0
    for wurzel, unter, dateien in os.walk(ordner):
        unter[:] = [u for u in unter if u not in ohne]
        for d in dateien:
            with contextlib.suppress(OSError):                   # währenddessen gelöscht
                summe += os.lstat(os.path.join(wurzel, d)).st_size
    return summe


def zaehle(con: sqlite3.Connection, speicher: int) -> dict:
    return {"nutzer": con.execute("SELECT COUNT(*) FROM nutzer WHERE aktiv=1 AND rolle<>?", (HAENDLER,)).fetchone()[0],
            "standorte": con.execute("SELECT COUNT(*) FROM standorte").fetchone()[0],
            "verkaufsanfragen": nutzung(SimpleNamespace(con=con))["zaehler"]["verkaufsanfragen"],
            "speicher_mb": -(-speicher // 1_048_576)}


def verbrauch(werte: dict, tarif: dict | None) -> list[dict]:
    """Je Grenze Wert, Grenze und Stufe: None, „hinweis“ (ab 80 %) oder „voll“ (ab 100 %)."""
    erg = []
    for g, titel in GRENZEN.items():
        grenze = (tarif or {}).get(g)
        anteil = werte[g] / grenze if grenze else 0
        erg.append({"schluessel": g, "titel": titel, "wert": werte[g], "grenze": grenze, "prozent": min(100, round(anteil * 100)),
                    "stufe": "voll" if anteil >= 1 else "hinweis" if anteil >= HINWEIS_AB else None})
    return erg
