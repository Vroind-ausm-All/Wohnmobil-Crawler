"""Auskunft nach Art. 15 DSGVO je Verkäufer (P8b-08, ADR-080): alles, was der Betrieb zu einer Verkaufsanfrage bzw. einem Inserat und
derselben Person gespeichert hat – als druckbare Seite für den Inhaber. Verschickt wird nichts; Identität und Inhalt prüft der Mensch.

Eigene Kalkulationen (Marktwert, Max-EK, Gebote) und Namen von Mitarbeitern stehen nicht darin; die Seite weist den Inhaber darauf hin.
"""
from __future__ import annotations

import json
import re
import sqlite3

from . import kontakte, verhandlung
from . import verkauf as vk
from .ankauf import DOKUMENTARTEN
from .ankauf import STATUS as ANKAUF_STATUS
from .datenbank import STATUS as INSERAT_STATUS

_DATUM = re.compile(r"(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}:\d{2}))?")


def _text(wert) -> str:
    if isinstance(wert, bool):
        return "ja" if wert else "nein"
    t = str(wert)
    if m := _DATUM.match(t):
        return f"{m[3]}.{m[2]}.{m[1]}" + (f" {m[4]}" if m[4] else "")
    return t


def _felder(quelle, namen: dict[str, str]) -> list[tuple[str, str]]:
    return [(titel, _text(quelle[f])) for f, titel in namen.items() if quelle[f] not in (None, "", "[]", "{}")]


def _json(wert):
    try:
        return json.loads(wert) if wert else None
    except ValueError:
        return None


def _aus(quelle, pfad: str):
    for teil in pfad.split("."):
        quelle = quelle.get(teil) if isinstance(quelle, dict) else None
    return quelle


# Positivliste (QA H2): Beträge, Preisanpassung, Begründungen und Mängelnotizen sind eigene Kalkulation bzw. interne Vermerke
_PROTOKOLL = {"verkaeufer.name": "Verkäufer", "verkaeufer.anschrift": "Anschrift", "verkaeufer.telefon": "Telefon",
              "verkaeufer.eigentum_frei": "Eigentum frei von Rechten Dritter", "verkaeufer.unfall": "Angaben zu Unfällen",
              "bemerkung": "Bemerkung im Protokoll"}
_ERFASST = {"vertragsdaten.name": "Name für den Vertrag", "vertragsdaten.anschrift": "Anschrift für den Vertrag",
            "vertragsdaten.telefon": "Telefon für den Vertrag",
            "vertragsdaten.email": "E-Mail für den Vertrag", "fahrzeug.fin": "FIN", "fahrzeug.kennzeichen": "Kennzeichen", "fahrzeug.hu_bis": "HU bis",
            "fahrzeug.gas_bis": "Gasprüfung bis", "fahrzeug.schluessel": "Schlüssel", "km_abgelesen": "Abgelesener Kilometerstand"}


def _werte(quelle, namen: dict[str, str]) -> list[tuple[str, str]]:
    return [(titel, _text(w)) for pfad, titel in namen.items() if (w := _aus(quelle, pfad)) not in (None, "") and not isinstance(w, dict | list)]


def _besichtigungen(con: sqlite3.Connection, spalte: str, wert) -> list[dict]:
    erg = []
    for b in con.execute(f"SELECT * FROM besichtigungen WHERE {spalte}=? ORDER BY id", (wert,)).fetchall():
        zeilen = _felder(b, {"status": "Stand", "termin": "Termin", "adresse": "Adresse", "endpreis": "Vereinbarter Preis (€)", "erstellt_am": "Angelegt am"})
        protokoll = _json(b["protokoll_json"]) or {}
        daten = _json(b["daten_json"]) or {}
        zeilen += _werte(protokoll, _PROTOKOLL) + _werte(daten, _ERFASST)
        if _aus(protokoll, "unterschrift_verkaeufer"):
            zeilen.append(("Unterschrift des Verkäufers", "vorhanden"))
        if maengel := [m for m in _aus(daten, "maengel") or [] if isinstance(m, dict) and m.get("key")]:
            texte = [str(m["key"]).replace("_", " ") + (f" ({m['stufe']})" if m.get("stufe") else "") for m in maengel]
            zeilen.append(("Festgestellte Mängel", ", ".join(texte)))
        if n := con.execute("SELECT COUNT(*) FROM fotos WHERE besichtigung_id=?", (b["id"],)).fetchone()[0]:
            zeilen.append(("Fotos", str(n)))
        erg.append({"titel": f"Besichtigung Nr. {b['id']}", "zeilen": zeilen})
    return erg


def _ankaeufe(con: sqlite3.Connection, spalte: str, wert) -> list[dict]:
    erg = []
    for a in con.execute(f"SELECT * FROM ankaeufe WHERE {spalte}=? ORDER BY id", (wert,)).fetchall():
        zeilen = _felder(a, {"referenz": "Referenz", "kaufpreis": "Kaufpreis (€)", "vertrag_am": "Vertrag am", "uebergabe_am": "Übergabe am",
                             "zahlung_am": "Zahlung am", "km_uebergabe": "Kilometerstand bei Übergabe"})
        zeilen.append(("Stand", ANKAUF_STATUS.get(a["status"], a["status"])))
        zeilen += [("Dokument", f"{DOKUMENTARTEN.get(d['art'], d['art'])}, {_text(d['erstellt_am'])}")
                   for d in con.execute("SELECT art, erstellt_am FROM ankauf_dokumente WHERE ankauf_id=? ORDER BY id", (a["id"],))]
        erg.append({"titel": f"Ankauf {a['referenz']}", "zeilen": zeilen})
    return erg


def _nummer(telefon: str | None) -> str:
    """Vergleichbar: nur Ziffern, ohne Landesvorwahl und führende Null."""
    z = re.sub(r"\D", "", telefon or "")
    return re.sub(r"^(?:0049|49|0)", "", z)


def _gleiche_person(con: sqlite3.Connection, v: sqlite3.Row) -> list[sqlite3.Row]:
    """Weitere Einträge mit derselben E-Mail-Adresse oder Telefonnummer. Gleiche Namen allein genügen nicht."""
    mail, nummer = (v["email"] or "").strip().lower(), _nummer(v["telefon"])
    return [r for r in con.execute("SELECT * FROM verkaeufer ORDER BY id") if r["id"] == v["id"]
            or (mail and (r["email"] or "").strip().lower() == mail) or (len(nummer) >= 6 and _nummer(r["telefon"]) == nummer)]


def zu_anfrage(con: sqlite3.Connection, anfrage_id: int) -> dict:
    """``LookupError``, wenn es die Anfrage nicht gibt."""
    v = con.execute("SELECT k.* FROM verkaufsanfragen a JOIN verkaeufer k ON k.id=a.verkaeufer_id WHERE a.id=?", (anfrage_id,)).fetchone()
    if not v:
        raise LookupError("Anfrage nicht gefunden")
    personen = _gleiche_person(con, v)
    abschnitte = [{"titel": "Angaben zur Person", "zeilen": _felder(p, {
        "name": "Name", "email": "E-Mail", "telefon": "Telefon", "plz": "PLZ", "ort": "Ort", "einwilligung_am": "Einwilligung am",
        "einwilligung_version": "Fassung der Einwilligung", "erstellt_am": "Gespeichert seit"})} for p in personen]
    for p in personen:
        for a in con.execute("SELECT * FROM verkaufsanfragen WHERE verkaeufer_id=? ORDER BY id", (p["id"],)).fetchall():
            zeilen = _felder(a, {"referenz": "Referenz", "art": "Fahrzeugart", "marke": "Marke", "modell": "Modell", "ez_jahr": "Erstzulassung",
                                 "km": "Kilometerstand", "preisvorstellung": "Preisvorstellung (€)", "beschreibung": "Beschreibung", "notiz": "Notiz",
                                 "erstellt_am": "Eingegangen am", "aktualisiert_am": "Zuletzt geändert am",
                                 "weitergabe_einwilligung_am": "Einwilligung zur Weitergabe an Standorte am", "freigegeben_am": "Für Standorte sichtbar seit"})
            zeilen += [("Eingang über", vk.KANAELE.get(a["kanal"], a["kanal"])), ("Stand", vk.STATUS.get(a["status"], a["status"]))]
            if maengel := _json(a["maengel"]):
                zeilen.append(("Angegebene Mängel", ", ".join(vk.MAENGEL.get(m, str(m)) for m in maengel)))
            if n := con.execute("SELECT COUNT(*) FROM anfrage_fotos WHERE anfrage_id=?", (a["id"],)).fetchone()[0]:
                zeilen.append(("Fotos", str(n)))
            if empfaenger := [r[0] for r in con.execute("SELECT DISTINCT s.name FROM anfrage_interesse i JOIN standorte s ON s.id=i.standort_id "
                                                        "WHERE i.anfrage_id=? ORDER BY s.name", (a["id"],))]:
                zeilen.append(("Interesse gemeldet haben", ", ".join(empfaenger)))
            abschnitte += [{"titel": f"Verkaufsanfrage {a['referenz']}", "zeilen": zeilen}, *_besichtigungen(con, "anfrage_id", a["id"]),
                           *_ankaeufe(con, "anfrage_id", a["id"])]
    return {"titel": v["name"] or "Verkäufer (Angaben gelöscht)", "abschnitte": abschnitte, "mehrere": len(personen) > 1, "frist": "verkaufsanfragen",
            "quelle": "Angaben der betroffenen Person (Formular, Telefon oder vor Ort) und eigene Aufzeichnungen zum Vorgang"}


def zu_inserat(con: sqlite3.Connection, anzeige_id: str) -> dict:
    a = con.execute("SELECT * FROM anzeigen WHERE id=?", (anzeige_id,)).fetchone()
    if not a:
        raise LookupError("Inserat nicht gefunden")
    details = _json(a["details_json"]) or {}
    name = details.get("verkaeufer_name") if isinstance(details, dict) else None
    zeilen = [("Name laut Inserat", str(name))] if name else []
    zeilen += _felder(a, {"titel": "Titel", "url": "Adresse des Inserats", "quelle": "Plattform", "ort": "Ort", "preis": "Preis (€)",
                          "ez_jahr": "Erstzulassung", "km": "Kilometerstand", "kurzbeschreibung": "Kurzbeschreibung", "beschreibung": "Beschreibung",
                          "erstmals_gesehen": "Gespeichert seit", "zuletzt_gesehen": "Zuletzt gesehen am", "notiz": "Notiz",
                          "anschreiben_text": "Vorbereitete Nachricht", "kontaktiert_am": "Kontaktiert am", "angebot_betrag": "Genanntes Angebot (€)"})
    zeilen.append(("Stand", INSERAT_STATUS.get(a["status"] or "neu", a["status"])))
    abschnitte = [{"titel": "Inserat", "zeilen": zeilen}]
    if zeilen := [(f"{kontakte.ARTEN.get(k['art'], k['art'])}, {_text(k['bestaetigt_am'] or k['vorbereitet_am'] or '')}",
                   f"{kontakte.KANAELE.get(k['kanal'], k['kanal'] or '')}{' (nicht gesendet)' if not k['bestaetigt_am'] else ''}: {k['text'] or ''}")
                  for k in con.execute("SELECT * FROM kontakte WHERE anzeige_id=? ORDER BY id", (anzeige_id,))]:
        abschnitte.append({"titel": "Kontakte", "zeilen": zeilen})
    if zeilen := [(f"{verhandlung.ARTEN.get(h['art'], h['art'])}, {_text(h['zeitpunkt'])}",
                   " · ".join(x for x in (h["text"], f"{h['betrag']} €" if h["betrag"] else None) if x))
                  for h in con.execute("SELECT * FROM verhandlung WHERE anzeige_id=? ORDER BY id", (anzeige_id,))]:
        abschnitte.append({"titel": "Antworten und Notizen", "zeilen": zeilen})
    if zeilen := [(f["feld"], _text(_json(f["wert_json"]))) for f in con.execute("SELECT * FROM feldbestaetigungen WHERE anzeige_id=?", (anzeige_id,))]:
        abschnitte.append({"titel": "Vom Betrieb bestätigte Angaben", "zeilen": zeilen})
    abschnitte += [*_besichtigungen(con, "anzeige_id", anzeige_id), *_ankaeufe(con, "anzeige_id", anzeige_id)]
    return {"titel": str(name) if name else f"Inserat {anzeige_id}", "abschnitte": abschnitte, "mehrere": False, "frist": "inserate",
            "quelle": "Öffentliches Inserat auf der genannten Plattform bzw. deren Suchbenachrichtigung und eigene Aufzeichnungen zum Vorgang"}


def finde(con: sqlite3.Connection, suche: str) -> tuple[str, int | str]:
    """Referenz einer Verkaufsanfrage (VA-…) oder Nummer bzw. Adresse eines Inserats → („anfrage“ | „anzeige“, ID)."""
    suche = suche.strip()
    if r := con.execute("SELECT id FROM verkaufsanfragen WHERE referenz=? COLLATE NOCASE", (suche,)).fetchone():
        return "anfrage", r[0]
    if r := con.execute("SELECT id FROM anzeigen WHERE id=? OR url=?", (suche, suche)).fetchone():
        return "anzeige", r[0]
    raise LookupError("Nichts gefunden – bitte die Referenz der Verkaufsanfrage (VA-…) oder die Nummer bzw. Adresse des Inserats angeben")


def erstelle(con: sqlite3.Connection, art: str, kennung: int | str) -> dict:
    return zu_anfrage(con, int(kennung)) if art == "anfrage" else zu_inserat(con, str(kennung))
