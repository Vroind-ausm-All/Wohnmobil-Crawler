"""Vollständiger Datenexport eines Betriebs als ZIP (P8b-08, ADR-080): jede Tabelle als JSON (vollständig) und CSV (für Excel), Fotos,
Dokumente, Anschreiben und Importdateien. Zugangsgeheimnisse (Passwort-Hashes, Sitzungen, Einmal-Links) sind nie enthalten.

Gelesen wird über eine eigene Verbindung mit einem festen Stand: Die App läuft währenddessen weiter.
"""
from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import secrets
import shutil
import sqlite3
import time
import zipfile
from datetime import datetime
from pathlib import Path

from .eingang import import_ordner
from .tarife import ordner_groesse

# Nur technische Geheimnisse ohne eigenen Informationswert; jede andere Tabelle und Spalte ist im Export (Test)
OHNE_TABELLEN = {"sitzungen", "einladungen", "passwort_links", "zwei_faktor", "zwei_faktor_codes"}
OHNE_SPALTEN = {"nutzer": {"passwort_hash"}, "plattform_zugaenge": {"geheimnis_variable"}}
GEPACKT = {".jpg", ".jpeg", ".png", ".webp", ".pdf", ".zip", ".gz"}     # schon komprimiert: nur ablegen
RESERVE = 200 * 1_048_576                                              # so viel Platz bleibt auf dem Server mindestens frei
LIESMICH = """Datenexport {firma} vom {zeit}

daten/<tabelle>.json   vollständige Daten (UTF-8)
daten/<tabelle>.csv    dieselben Daten für Excel (Trennzeichen Semikolon). Beginnt ein Text mit = + - oder @, steht ein
                       Hochkomma davor, damit Excel ihn nicht als Formel ausführt.
fotos/                 Fotos der Besichtigungen; anfragen/ = Verkaufsanfragen, ankaeufe/ = Vertragsscans und Dokumente je Ankauf
anschreiben/           erzeugte Anschreiben
import/                abgelegte Suchagenten-Mails und gespeicherte Seiten

Wichtige Tabellen: anzeigen (Inserate), verkaeufer und verkaufsanfragen, besichtigungen (mit Kaufprotokoll), ankaeufe,
ankauf_kosten, ankauf_dokumente, kontakte, verhandlung, nutzer.

Nicht enthalten: Passwörter, Sitzungen, Einmal-Links und Zugangsgeheimnisse.

Der Export enthält personenbezogene Daten. Bitte sicher aufbewahren. Kaufunterlagen sind in der Regel 10 Jahre aufzubewahren.
"""


class ExportFehler(ValueError):
    """Verständliche Meldung; es bleibt keine halbe Datei zurück."""


def _zelle(wert):
    if isinstance(wert, str) and wert[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + wert
    return wert


def _tabelle(z: zipfile.ZipFile, con: sqlite3.Connection, name: str) -> int:
    spalten = [r[1] for r in con.execute(f'PRAGMA table_info("{name}")') if r[1] not in OHNE_SPALTEN.get(name, ())]
    abfrage = f'SELECT {", ".join(f"{chr(34)}{s}{chr(34)}" for s in spalten)} FROM "{name}"'
    n = 0
    with z.open(f"daten/{name}.json", "w") as roh, io.TextIOWrapper(roh, encoding="utf-8") as f:
        f.write("[")
        for n, r in enumerate(con.execute(abfrage), 1):         # noqa: B007 – n ist die Anzahl
            f.write((",\n" if n > 1 else "\n") + json.dumps(dict(zip(spalten, r, strict=True)), ensure_ascii=False, default=str))
        f.write("\n]\n")
    with z.open(f"daten/{name}.csv", "w") as roh, io.TextIOWrapper(roh, encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(spalten)
        w.writerows([_zelle(x) for x in r] for r in con.execute(abfrage))
    return n


def _ordner(z: zipfile.ZipFile, quelle: Path, ziel: str) -> int:
    n = 0
    for wurzel, _, dateien in os.walk(quelle):                   # folgt keinen Verknüpfungen
        for d in sorted(dateien):
            pfad = Path(wurzel) / d
            if pfad.is_symlink() or not pfad.is_file():
                continue
            art = zipfile.ZIP_STORED if pfad.suffix.lower() in GEPACKT else zipfile.ZIP_DEFLATED
            with contextlib.suppress(FileNotFoundError):         # währenddessen gelöscht (Widerruf)
                z.write(pfad, f"{ziel}/{pfad.relative_to(quelle).as_posix()}", compress_type=art)
                n += 1
    return n


def _quellen(cfg: dict, basis: Path) -> dict[str, Path]:
    return {"fotos": (basis / cfg["ausgabe"]["datenbank"]).parent / "fotos", "anschreiben": basis / cfg["ausgabe"]["ordner"] / "anschreiben",
            "import": Path(import_ordner(cfg, basis))}


def schreibe(cfg: dict, basis: Path, ziel: Path) -> dict:
    """Export nach ``ziel`` (darf nicht existieren, nur für den eigenen Benutzer lesbar). {"tabellen": {name: Zeilen}, "dateien": n}"""
    db_pfad = basis / cfg["ausgabe"]["datenbank"]
    if not db_pfad.is_file():
        raise ExportFehler("Es gibt noch keine Daten zum Exportieren")
    quellen = _quellen(cfg, basis)
    bedarf = db_pfad.stat().st_size * 2 + sum(ordner_groesse(p) for p in quellen.values()) + RESERVE
    if shutil.disk_usage(ziel.parent).free < bedarf:
        raise ExportFehler("Auf dem Server ist zu wenig Platz für den Export – bitte den Anbieter informieren")
    try:
        fd = os.open(ziel, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
    except FileExistsError:
        raise ExportFehler(f"{ziel} gibt es schon") from None
    try:
        with os.fdopen(fd, "wb") as datei, zipfile.ZipFile(datei, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as z, \
                contextlib.closing(sqlite3.connect(db_pfad.resolve().as_uri() + "?mode=ro", uri=True, timeout=10, isolation_level=None)) as con:
            con.execute("BEGIN")                                 # alle Tabellen aus demselben Stand
            namen = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
            tabellen = {n: _tabelle(z, con, n) for n in namen if n not in OHNE_TABELLEN}
            con.execute("COMMIT")
            dateien = sum(_ordner(z, p, name) for name, p in quellen.items())
            z.writestr("LIESMICH.txt", LIESMICH.format(firma=cfg["anschreiben"].get("firma") or "", zeit=f"{datetime.now():%d.%m.%Y %H:%M}"))
    except BaseException:
        ziel.unlink(missing_ok=True)
        raise
    return {"tabellen": tabellen, "dateien": dateien}


def vorlaeufig(db_ordner: Path) -> Path:
    """Pfad für eine vorübergehende Exportdatei neben der Datenbank; Reste abgebrochener Exporte (älter als ein Tag) werden entfernt."""
    for alt in db_ordner.glob(".export-*.zip"):
        with contextlib.suppress(OSError):
            if alt.stat().st_mtime < time.time() - 86_400:
                alt.unlink()
    return db_ordner / f".export-{secrets.token_hex(8)}.zip"
