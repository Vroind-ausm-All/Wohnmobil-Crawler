"""Erneute Zustimmung bei neuer Fassung von AGB oder AV-Vertrag (P8c-05, ADR-081).

Gefragt wird nur, wer schon online zugestimmt hat (Registrierung); mit von Hand angelegten Kunden besteht ein eigener Vertrag. Es entscheidet
der Inhaber. Bis zum Datum ``ab`` des Textes kann er verschieben, danach führt jede Seite zur Zustimmung – außer „Vertrag & Daten“:
Kündigen und Exportieren geht immer. Frühere Zustimmungen bleiben als Nachweis stehen.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date

from .mandanten import MandantenFehler
from .plattform import SCHREIBBAR, Plattform, StatusKonflikt
from .registrierung import TEXTE, RegistrierungsFehler, einstellungen, lade_texte

log = logging.getLogger("scout")
ARTEN = ("agb", "av")                          # die Datenschutzerklärung informiert nur


def geltende_texte(plattform: Plattform) -> dict[str, dict]:
    """AGB und AV-Vertrag in der geltenden Fassung; leer, solange sie nicht freigegeben (``texte_geprueft``) oder nicht lesbar sind –
    ein Fehler des Betreibers sperrt keinen Kunden aus."""
    try:
        p = einstellungen(plattform.cfg)
        if p["texte_geprueft"] is not True:
            return {}
        texte = lade_texte(p, plattform.basis)
    except RegistrierungsFehler as e:
        log.warning("Zustimmung zu neuen Fassungen wird nicht verlangt: %s", e)
        return {}
    return {art: texte[art] for art in ARTEN}


def offene(texte: dict[str, dict], kunde: dict | None, zustimmungen: list[dict]) -> list[str]:
    """Texte, deren geltender Fassung ein laufender Kunde noch nicht zugestimmt hat."""
    if not kunde or kunde["status"] not in SCHREIBBAR or kunde["ende_am"]:
        return []
    zuletzt = {z["dokument"]: z["version"] for z in zustimmungen}
    return [art for art, t in texte.items() if art in zuletzt and zuletzt[art] != t["fassung"]]


class Zustimmung:
    """Sicht eines Kunden. Die Texte werden beim Start gelesen: Angezeigt, geprüft und gespeichert wird dieselbe Fassung."""

    def __init__(self, plattform: Plattform, kennung: str, heute: Callable[[], date] = date.today):
        self.plattform, self.kennung, self.heute = plattform, kennung, heute
        self.texte = geltende_texte(plattform)

    def stand(self) -> dict | None:
        """{texte, pflicht} oder None, wenn nichts offen ist (auch bei gestörtem Kundenverzeichnis)."""
        if not self.texte:
            return None
        try:
            arten = offene(self.texte, self.plattform.kunde(self.kennung), self.plattform.zustimmungen(self.kennung))
        except MandantenFehler as e:
            log.warning("Zustimmungen von „%s“ nicht lesbar (%s)", self.kennung, e)
            return None
        if not arten:
            return None
        heute = self.heute().isoformat()
        faellig = [a for a in arten if (self.texte[a]["ab"] or "") <= heute]     # fällige zuerst allein: ein späterer Text wird nicht mit erzwungen
        return {"texte": [{"art": a, **self.texte[a]} for a in faellig or arten], "pflicht": bool(faellig)}

    def nachweise(self) -> list[dict]:
        try:
            return [{**z, "titel": TEXTE[z["dokument"]], "version": z["version"].split(" (sha256")[0]}
                    for z in self.plattform.zustimmungen(self.kennung) if z["dokument"] in ARTEN]
        except MandantenFehler:
            return []

    def erteilen(self, fassungen: dict[str, str], nutzer: str) -> None:
        """Genau den angezeigten Fassungen zustimmen; hat sich inzwischen etwas geändert: ``StatusKonflikt``."""
        stand = self.stand()
        if not stand or {t["art"]: t["fassung"] for t in stand["texte"]} != fassungen:
            raise StatusKonflikt("Die Texte haben sich geändert")
        self.plattform.zustimmen(self.kennung, fassungen, nutzer)
        log.info("Kunde „%s“ hat neuen Fassungen zugestimmt: %s", self.kennung, ", ".join(fassungen))
