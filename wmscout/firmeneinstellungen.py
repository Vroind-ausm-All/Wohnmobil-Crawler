"""Einstellungen in der Oberfläche (P8b-05, ADR-077): Der Inhaber ändert Firmendaten, Texte, Bewertung und Benachrichtigungen selbst.

Gespeichert wird in der Datenbank der Firma (Tabelle ``einstellungen``, v26), nur was vom Grundwert abweicht. Die Werte überlagern
``config.yaml``/``mandant.yaml``. ``FELDER`` ist die vollständige Liste dessen, was änderbar ist – mit festen Grenzen. Bewusst nicht
änderbar: Versandkonten, Adressen, Pfade, Quellen, Fristen. Diese bleiben beim Betreiber.
"""
from __future__ import annotations

import copy
import json
import logging
import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from . import aufbewahrung, kontomail
from .bearbeitung import reservierung_tage
from .benachrichtigung import whatsapp_nummer
from .bewertung import anschreiben, deal_score, kalkulation
from .bewertung.rechner import Rechner
from .normalisierung.geo import plz_bekannt
from .schalter import pruefe_eingaenge

log = logging.getLogger("scout")
ASSISTENT = "assistent"            # Stand des Einrichtungsassistenten (P8b-06) in derselben Tabelle, kein Konfigurationswert
_STEUERZEICHEN = anschreiben.STEUERZEICHEN
PAARE = (("filter.preis_min", "filter.preis_max", "„Preis ab“ muss kleiner sein als „Preis bis“"),
         ("rechner.ampel.gruen_bis", "rechner.ampel.gelb_bis", "Grün muss vor Gelb enden"))


class _FEHLT:
    """Eintrag fehlt in config.yaml (Klasse statt Objekt: bleibt beim Kopieren dieselbe)."""


class EinstellungsFehler(ValueError):
    """Nichts gespeichert; ``felder``: Meldung je Schlüssel."""

    def __init__(self, felder: dict[str, str]):
        super().__init__("Nicht gespeichert – bitte die markierten Angaben prüfen")
        self.felder = felder


@dataclass(frozen=True)
class Feld:
    schluessel: str             # Pfad in config.yaml, z. B. „rechner.kosten.aufbereitung“
    name: str
    typ: str                    # text | plz | email | ganz | zahl | prozent | ja | wahl | vorlage | liste | telefone
    von: float = 0
    bis: float = 0              # bei Text: höchste Länge; bei Listen: höchste Anzahl
    einheit: str = ""
    hilfe: str = ""
    wahl: tuple = ()
    leer: bool = False          # leerer Text erlaubt

    @property
    def pfad(self) -> list[str]:
        return self.schluessel.split(".")

    def pruefe(self, wert):
        """Wert in der Einheit von config.yaml, normalisiert; ``ValueError`` mit Meldung für den Nutzer."""
        t = self.typ
        if t in ("ganz", "zahl", "prozent"):
            if isinstance(wert, bool) or not isinstance(wert, (int, float)) or (isinstance(wert, float) and not math.isfinite(wert)):
                raise ValueError("Bitte eine Zahl angeben")
            if t == "ganz" and wert != int(wert):
                raise ValueError("Bitte eine ganze Zahl angeben")
            if not self.von <= wert <= self.bis:
                f = 100 if t == "prozent" else 1
                raise ValueError(f"Erlaubt sind {_zahl(self.von * f)} bis {_zahl(self.bis * f)}{' ' + self.einheit if self.einheit else ''}")
            return int(wert) if t == "ganz" else wert
        if t == "ja":
            if not isinstance(wert, bool):
                raise ValueError("Bitte Ja oder Nein wählen")
            return wert
        if t == "wahl":
            if not isinstance(wert, str) or wert not in dict(self.wahl):
                raise ValueError("Bitte einen der Werte wählen")
            return wert
        if t in ("liste", "telefone"):
            if not isinstance(wert, list) or not all(isinstance(x, str) for x in wert):
                raise ValueError("Bitte einen Eintrag je Zeile angeben")
            eintraege = list(dict.fromkeys(e for x in wert if (e := self._eintrag(x))))
            if len(eintraege) > self.bis:
                raise ValueError(f"Höchstens {int(self.bis)} Einträge")
            return eintraege
        if not isinstance(wert, str):
            raise ValueError("Bitte einen Text angeben")
        if t == "vorlage":
            wert = wert.replace("\r\n", "\n").strip()
            if _STEUERZEICHEN.search(wert):
                raise ValueError("Der Text enthält unzulässige Zeichen")
            if not wert:
                raise ValueError("Der Text darf nicht leer sein – „Grundwert“ stellt den mitgelieferten Text wieder her")
            return wert
        wert = self._zeile(wert)
        if not wert:
            if self.leer:
                return ""
            raise ValueError("Bitte ausfüllen")
        if len(wert) > self.bis:
            raise ValueError(f"Höchstens {int(self.bis)} Zeichen")
        if t == "plz" and not (re.fullmatch(r"\d{5}", wert, re.ASCII) and plz_bekannt(wert)):
            raise ValueError("Bitte eine gültige deutsche Postleitzahl angeben")
        return kontomail.adresse_pruefen(wert) if t == "email" else wert

    @staticmethod
    def _zeile(wert: str) -> str:
        if _STEUERZEICHEN.search(wert):
            raise ValueError("Der Text enthält unzulässige Zeichen")
        return " ".join(wert.split())

    def _eintrag(self, wert: str) -> str:
        wert = self._zeile(wert)
        if len(wert) > 60:
            raise ValueError("Höchstens 60 Zeichen je Eintrag")
        if self.typ == "telefone" and wert:
            nummer = whatsapp_nummer(wert) if re.fullmatch(r"\+?[\d ()/.-]+", wert, re.ASCII) else None
            if not nummer:
                raise ValueError(f"„{wert}“ ist keine gültige Telefonnummer")
            return "+" + nummer
        if self.typ == "liste" and wert and len(wert) < 3:
            raise ValueError(f"„{wert}“ ist zu kurz (mindestens 3 Zeichen)")
        return wert

    def aus_eingabe(self, wert):
        """Prozentwerte kommen aus der Oberfläche als 12 statt 0.12."""
        if self.typ == "prozent" and isinstance(wert, (int, float)) and not isinstance(wert, bool) and abs(wert) < 1e6:
            wert = round(wert / 100, 6)
        return self.pruefe(wert)

    def anzeige(self, wert):
        if self.typ == "prozent" and isinstance(wert, (int, float)):
            return _glatt(round(wert * 100, 4))
        return wert


def _glatt(x):
    return int(x) if isinstance(x, float) and x == int(x) else x


def _zahl(x) -> str:
    return f"{_glatt(round(x, 4)):,}".replace(",", " ").replace(".", ",").replace(" ", ".")


_AMPEL = (("gruen", "nur grün"), ("gelb", "grün und gelb"), ("rot", "grün, gelb und rot"))
GRUPPEN: list[tuple[str, str, list[Feld]]] = [
    ("Firma und Standort", "Steht in Anschreiben, Besichtigungsprotokoll und Vertragsentwurf.", [
        Feld("anschreiben.firma", "Firma", "text", bis=100),
        Feld("anschreiben.ansprechpartner", "Ansprechpartner", "text", bis=80),
        Feld("anschreiben.telefon", "Telefon", "text", bis=40),
        Feld("anschreiben.plz", "Postleitzahl", "plz", bis=5, hilfe="Standort für Entfernung und Abholkosten"),
        Feld("anschreiben.ort", "Ort", "text", bis=80),
    ]),
    ("Anschreiben", "Der Scout verschickt nichts selbst: Die Texte werden vorbereitet und von Ihnen gesendet.", [
        Feld("anschreiben.ab_ampel", "Anschreiben vorbereiten bei Ampel", "wahl", wahl=_AMPEL),
        Feld("anschreiben.vorlage_text", "Erstes Anschreiben", "vorlage"),
        Feld("nachfassen.vorlage_text", "Nachfass-Nachricht", "vorlage"),
        Feld("nachfassen.nach_tagen", "Nachfassen nach", "ganz", 1, 60, "Tagen"),
        Feld("nachfassen.max_anzahl", "Höchstens nachfassen", "ganz", 0, 5, "Mal"),
    ]),
    ("Welche Fahrzeuge", "Inserate außerhalb dieser Grenzen bekommen kein Anschreiben.", [
        Feld("filter.preis_min", "Preis ab", "ganz", 0, 500_000, "€"),
        Feld("filter.preis_max", "Preis bis", "ganz", 1_000, 1_000_000, "€"),
        Feld("filter.ez_ab_jahr", "Erstzulassung ab", "ganz", 1970, 2100),
        Feld("filter.km_max", "Kilometerstand bis", "ganz", 1_000, 1_000_000, "km"),
        Feld("filter.max_entfernung_km", "Entfernung bis", "ganz", 0, 2_000, "km", "0 = egal"),
        Feld("filter.sperrbegriffe", "Sperrbegriffe", "liste", bis=100, hilfe="Ein Begriff je Zeile. Kommt er im Inserat vor, gibt es kein Anschreiben."),
    ]),
    ("Bewertung", "Bestimmt den höchsten Einkaufspreis und das Erstangebot. Gilt sofort für alle Bewertungen; gespeicherte Kalkulationen bleiben "
     "unverändert.", [
         Feld("rechner.ziel_marge_prozent", "Ziel-Marge vom Verkaufspreis", "prozent", 0.01, 0.40, "%"),
         Feld("rechner.ziel_marge_min", "Ziel-Marge mindestens", "ganz", 0, 30_000, "€"),
         Feld("rechner.erstangebot_faktor", "Erstangebot vom höchsten Einkaufspreis", "prozent", 0.70, 1.0, "%"),
         Feld("rechner.fair_untergrenze_privatwert", "Erstangebot nie unter Anteil vom Privatwert", "prozent", 0, 0.95, "%", "0 = keine Untergrenze"),
         Feld("rechner.abschlag_angebot_auf_privatwert", "Abschlag vom Angebotspreis auf den Privatwert", "prozent", 0, 0.30, "%"),
         Feld("rechner.aufschlag_haendler_vk", "Aufschlag Privatwert auf Händler-Verkaufspreis", "prozent", 0, 0.40, "%"),
         Feld("rechner.ampel.gruen_bis", "Ampel grün bis Preis ÷ höchster Einkaufspreis", "prozent", 0.80, 1.50, "%"),
         Feld("rechner.ampel.gelb_bis", "Ampel gelb bis Preis ÷ höchster Einkaufspreis", "prozent", 0.80, 2.0, "%"),
         Feld("deal_score.schwelle", "Top-Deal ab Deal-Score", "ganz", 0, 100, "Punkten"),
         Feld("rechner.differenzbesteuerung", "Differenzbesteuerung (§ 25a UStG)", "ja", hilfe="Annahme, keine Steuerberatung"),
     ]),
    ("Kosten je Fahrzeug", "", [
        Feld("rechner.kosten.aufbereitung", "Aufbereitung", "ganz", 0, 10_000, "€"),
        Feld("rechner.kosten.hu_gasprüfung", "HU und Gasprüfung", "ganz", 0, 3_000, "€"),
        Feld("rechner.kosten.standkosten_pro_monat", "Standkosten je Monat", "ganz", 0, 2_000, "€"),
        Feld("rechner.kosten.standzeit_monate", "Übliche Standzeit", "ganz", 0, 24, "Monate"),
        Feld("rechner.kosten.kapitalzins_jahr", "Kapitalzins im Jahr", "prozent", 0, 0.20, "%"),
        Feld("kalkulation.provision_prozent", "Provision oder Gebühr vom Zuschlag", "prozent", 0, 0.20, "%"),
    ]),
    ("Benachrichtigungen und Team", "", [
        Feld("neuigkeiten.frisch_stunden", "Inserat gilt als neu", "ganz", 1, 1_440, "Stunden"),
        Feld("neuigkeiten.senkung_tage", "Preissenkung hervorheben", "ganz", 1, 365, "Tage"),
        Feld("neuigkeiten.senkung_min_prozent", "Preissenkung melden ab", "ganz", 0, 100, "%"),
        Feld("neuigkeiten.senkung_min_euro", "… oder ab", "ganz", 0, 100_000, "€"),
        Feld("email.empfaenger", "Treffer-Mail an", "email", bis=254, leer=True, hilfe="Leer = keine Treffer-Mail"),
        Feld("email.nur_bei_neuen_treffern", "Treffer-Mail nur bei neuen Treffern", "ja"),
        Feld("email.preissenkungen_melden", "Preissenkungen in der Treffer-Mail melden", "ja"),
        Feld("whatsapp.empfaenger_treffer", "WhatsApp bei neuen Treffern an", "telefone", bis=10, hilfe="Eine Nummer je Zeile; leer = keine Nachricht"),
        Feld("team.reservierung_tage", "Übernommenes Inserat bleibt reserviert", "ganz", 0, 30, "Tage", "0 = läuft nie ab"),
    ]),
]
FELDER: dict[str, Feld] = {f.schluessel: f for _, _, felder in GRUPPEN for f in felder}
VORLAGEN = {"anschreiben.vorlage_text": False, "nachfassen.vorlage_text": True}          # Schlüssel → Nachfass-Nachricht?
# Fehlt der Eintrag in config.yaml, rechnet das Programm mit diesen Werten
STANDARD = {"nachfassen.nach_tagen": 3, "nachfassen.max_anzahl": 1, "team.reservierung_tage": 2, "email.preissenkungen_melden": True,
            "email.nur_bei_neuen_treffern": False, "whatsapp.empfaenger_treffer": [], "kalkulation.provision_prozent": 0.02,
            "deal_score.schwelle": deal_score.STANDARD["schwelle"], "rechner.kosten.kapitalzins_jahr": 0.0, "filter.max_entfernung_km": 0,
            "neuigkeiten.frisch_stunden": 48, "neuigkeiten.senkung_tage": 14, "neuigkeiten.senkung_min_prozent": 3,
            "neuigkeiten.senkung_min_euro": 500, "rechner.fair_untergrenze_privatwert": 0}


def _lies(cfg: dict, pfad: list[str]):
    for teil in pfad:
        if not isinstance(cfg, dict) or teil not in cfg:
            return _FEHLT
        cfg = cfg[teil]
    return cfg


def _setze(cfg: dict, pfad: list[str], wert):
    """Nur den einzelnen Eintrag tauschen: Teile des Programms halten Verweise auf die Abschnitte."""
    for teil in pfad[:-1]:
        if not isinstance(cfg.get(teil), dict):
            if wert is _FEHLT:
                return
            cfg[teil] = {}
        cfg = cfg[teil]
    if wert is _FEHLT:
        cfg.pop(pfad[-1], None)
    else:
        cfg[pfad[-1]] = copy.deepcopy(wert)


def pruefe_gesamt(cfg: dict, basis: Path):
    """Dieselben Prüfungen wie beim Start (``Kontext``, ``scout.py``); ``ValueError`` mit Meldung."""
    reservierung_tage(cfg)
    pruefe_eingaenge(cfg)
    deal_score.einstellungen(cfg)
    kalkulation.einstellungen(cfg)
    aufbewahrung.einstellungen(cfg)
    Rechner(cfg)
    anschreiben.Anschreiber(cfg, basis)


class Firmeneinstellungen:
    """``cfg`` ist die lebende Konfiguration des Prozesses; sie wird an Ort und Stelle geändert, damit alles sofort gilt."""

    def __init__(self, cfg: dict, db, basis: Path):
        self.cfg, self.db, self.con, self.basis = cfg, db, db.con, basis
        self._grund = {s: copy.deepcopy(_lies(cfg, f.pfad)) for s, f in FELDER.items()}
        self._gemeldet: set[str] = set()
        self._stand = None
        self.uebernehmen()

    def _gespeichert(self) -> dict[str, tuple]:
        """{Schlüssel: (Wert, geändert am, Name)}. Unbekannte oder nicht mehr gültige Einträge zählen nicht: Der Start scheitert nie daran."""
        erg = {}
        for r in self.con.execute("SELECT e.schluessel, e.wert, e.geaendert_am, n.name FROM einstellungen e "
                                  "LEFT JOIN nutzer n ON n.id=e.geaendert_von WHERE e.schluessel != ?", (ASSISTENT,)):
            f = FELDER.get(r["schluessel"])
            try:
                if not f:
                    raise ValueError("unbekannt")
                wert = f.pruefe(json.loads(r["wert"]))
                if f.typ == "vorlage":
                    anschreiben.eigene_vorlage(wert, VORLAGEN[f.schluessel])
            except ValueError:
                self._warne(r["schluessel"])
                continue
            erg[f.schluessel] = (wert, r["geaendert_am"], r["name"])
        for unten, oben, _ in PAARE:                       # z. B. weil config.yaml später geändert wurde
            if (unten in erg or oben in erg) and not self._geordnet(*(erg[s][0] if s in erg else self._grund[s] for s in (unten, oben))):
                for s in (unten, oben):
                    if erg.pop(s, None):
                        self._warne(s)
        return erg

    def _warne(self, schluessel: str):
        """Einmal je Prozess und ohne den Wert: Er kann eine Telefonnummer oder Adresse sein."""
        if schluessel not in self._gemeldet:
            self._gemeldet.add(schluessel)
            log.warning("Einstellung %s aus der Oberfläche passt nicht (mehr) – es gilt der Grundwert aus config.yaml", ascii(schluessel)[1:61])

    @staticmethod
    def _geordnet(unten, oben) -> bool:
        return not all(isinstance(x, (int, float)) for x in (unten, oben)) or unten < oben

    def uebernehmen(self) -> bool:
        """Gespeicherte Werte in die Konfiguration übernehmen; True, wenn sich etwas geändert hat (z. B. durch einen anderen Prozess)."""
        stand = [tuple(r) for r in self.con.execute("SELECT schluessel, wert FROM einstellungen WHERE schluessel != ? ORDER BY schluessel", (ASSISTENT,))]
        if stand == self._stand:
            return False
        werte = self._gespeichert()
        for s, f in FELDER.items():
            _setze(self.cfg, f.pfad, werte[s][0] if s in werte else self._grund[s])
        self._stand = stand
        return True

    def _grundwert(self, s: str):
        if s in VORLAGEN:
            return anschreiben.grundtext(self.cfg, self.basis, VORLAGEN[s])
        g = self._grund[s]
        return copy.deepcopy(STANDARD.get(s, "" if FELDER[s].typ in ("text", "plz", "email") else None)) if g is _FEHLT or g is None else g

    def uebersicht(self) -> list[dict]:
        """Für die Oberfläche: alle Gruppen mit wirksamem Wert, Grundwert und letzter Änderung."""
        werte = self._gespeichert()
        gruppen = []
        for name, hinweis, felder in GRUPPEN:
            liste = []
            for f in felder:
                eigen, grund = werte.get(f.schluessel), self._grundwert(f.schluessel)
                faktor = 100 if f.typ == "prozent" else 1
                liste.append({"schluessel": f.schluessel, "name": f.name, "typ": f.typ, "einheit": f.einheit, "hilfe": f.hilfe,
                              "von": _glatt(round(f.von * faktor, 4)), "bis": _glatt(round(f.bis * faktor, 4)), "wahl": f.wahl,
                              "wert": f.anzeige(eigen[0] if eigen else grund), "grundwert": f.anzeige(grund), "geaendert": bool(eigen),
                              "geaendert_am": eigen[1] if eigen else None, "geaendert_von": eigen[2] if eigen else None})
            gruppen.append({"name": name, "hinweis": hinweis, "felder": liste})
        return gruppen

    def speichere(self, eingabe: dict, nutzer_id: int | None) -> list[str]:
        """``eingabe``: {Schlüssel: Wert wie in der Oberfläche; ``None`` = Grundwert}. Alles oder nichts. Rückgabe: geänderte Schlüssel."""
        fehler, neu = {}, {}
        for s, roh in eingabe.items():
            f = FELDER.get(s) if isinstance(s, str) else None
            if not f:
                raise EinstellungsFehler({str(s).encode("ascii", "replace").decode()[:60]: "Diese Einstellung gibt es nicht"})
            try:
                wert = None if roh is None else f.aus_eingabe(roh)
                if wert is not None and f.typ == "vorlage":
                    anschreiben.pruefe_vorlage(self.cfg, self.basis, wert, VORLAGEN[s])
                neu[s] = None if wert is not None and wert == self._grundwert(s) else wert       # Grundwert nicht speichern: spätere Änderungen gelten
            except ValueError as e:
                fehler[s] = str(e)
        if fehler:
            raise EinstellungsFehler(fehler)
        probe = copy.deepcopy(self.cfg)
        for s, wert in neu.items():
            _setze(probe, FELDER[s].pfad, self._grund[s] if wert is None else wert)
        self._zusammenhaenge(probe, neu)
        try:
            pruefe_gesamt(probe, self.basis)
        except ValueError as e:
            raise EinstellungsFehler({"": str(e)}) from e
        vorher = dict(tuple(r) for r in self.con.execute("SELECT schluessel, wert FROM einstellungen"))      # auch nicht mehr gültige
        geaendert = [s for s, wert in neu.items() if vorher.get(s) != (None if wert is None else json.dumps(wert, ensure_ascii=False))]
        jetzt = datetime.now().isoformat(timespec="seconds")
        with self.db.transaktion():
            for s in geaendert:
                if neu[s] is None:
                    self.con.execute("DELETE FROM einstellungen WHERE schluessel=?", (s,))
                else:
                    self.con.execute("INSERT INTO einstellungen (schluessel, wert, geaendert_am, geaendert_von) VALUES (?,?,?,?) "
                                     "ON CONFLICT(schluessel) DO UPDATE SET wert=excluded.wert, geaendert_am=excluded.geaendert_am, "
                                     "geaendert_von=excluded.geaendert_von", (s, json.dumps(neu[s], ensure_ascii=False), jetzt, nutzer_id))
        self.uebernehmen()
        return geaendert

    def _zusammenhaenge(self, cfg: dict, neu: dict):
        for unten, oben, text in PAARE:
            if (unten in neu or oben in neu) and not self._geordnet(*(_lies(cfg, FELDER[s].pfad) for s in (unten, oben))):
                raise EinstellungsFehler({unten if unten in neu else oben: text})
        if neu.get("filter.ez_ab_jahr") and neu["filter.ez_ab_jahr"] > date.today().year:
            raise EinstellungsFehler({"filter.ez_ab_jahr": "Das Jahr liegt in der Zukunft"})
