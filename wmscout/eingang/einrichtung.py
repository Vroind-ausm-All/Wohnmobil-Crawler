"""Einrichtung „Eingang“ und Quellenstatus je Kunde (P8a-02, P8a-04, ADR-072) – nur lesen, kein Netz.

* **Eingangsadresse** des Mandanten (Plattform-Postfach, ADR-071) mit Anleitung je Börse: Suchagent anlegen, Weiterleitung einrichten.
* **Stand** „letzte Mail am …“: ``postfach.abholen`` vermerkt je Mandant in ``daten/eingang-stand.json``, wann zuletzt irgendeine Mail
  bzw. eine erkannte Suchagent-Mail zugestellt wurde. Daraus die Warnung „seit n Tagen keine Suchagent-Mail“.
* **Nicht erkannte Mails** (z. B. die Bestätigungsmail einer Weiterleitung): Datum, Absender-Domain, Betreff, kurzer Textauszug –
  nur Anzeige, keine Links, nichts wird angeklickt oder beantwortet.
* **Quellenstatus je Weg** (Mail, Upload, Abruf über Schnittstelle): Vorgänge und neue Inserate der letzten 7 und 30 Tage aus dem
  Laufprotokoll des Mandanten, Hinweis bei Lücken. Jeder Mandant hat eine eigene Datenbank – fremde Zahlen sind nicht erreichbar.
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime
from email.header import decode_header, make_header
from pathlib import Path

from .email import eml_dateien
from .email.nachricht import MailFehler, zerlege

log = logging.getLogger("scout")

STAND_DATEI = "eingang-stand.json"      # im Ordner daten/ des Mandanten
STANDARD_WARNUNG_TAGE, MIN_WARNUNG_TAGE, MAX_WARNUNG_TAGE = 3, 1, 60
MAX_NICHT_ERKANNT = 10                  # so viele nicht erkannte Mails zeigt die Seite (neueste zuerst)
MAX_BETREFF = 200
MAX_AUSZUG = 400
MAX_LESEN = 64_000                      # je nicht erkannter Mail nur so viele Bytes lesen (Kopf und Anfang; QA M1)
ZEITRAEUME = (7, 30)

WEGE = {
    "mail": {"name": "E-Mail-Suchagenten", "arten": ("mails",)},
    "upload": {"name": "Upload und Import von Hand", "arten": ("seiten", "dateiupload", "text")},
    "api": {"name": "Abruf über Schnittstelle (API/Feed)", "arten": ("suchlauf",)},
}

# Anleitung je Börse – bewusst allgemein formuliert (Menüs ändern sich); Weiterleitung nur gefiltert nach Absender (Datenschutz).
ANLEITUNGEN = (
    {"name": "Kleinanzeigen", "absender": "kleinanzeigen.de", "schritte": (
        "Bei Kleinanzeigen anmelden, die gewünschte Suche (Wohnmobile, Preis, Region …) ausführen und als Suchauftrag speichern.",
        "Für den Suchauftrag die Benachrichtigung per E-Mail einschalten.",
        "Kleinanzeigen schickt die Benachrichtigungen an die Adresse Ihres Kontos – leiten Sie sie wie unten beschrieben weiter.")},
    {"name": "mobile.de", "absender": "mobile.de", "schritte": (
        "Bei mobile.de anmelden, die Suche ausführen und speichern („Suche speichern“).",
        "Für die gespeicherte Suche die E-Mail-Benachrichtigung einschalten.",
        "mobile.de schickt die Benachrichtigungen an die Adresse Ihres Kontos – leiten Sie sie wie unten beschrieben weiter.")},
)
WEITERLEITUNG = (
    {"name": "Gmail", "schritte": (
        "Einstellungen → „Weiterleitung und POP/IMAP“ → „Weiterleitungsadresse hinzufügen“ → Ihre Eingangsadresse eintragen.",
        "Gmail schickt einen Bestätigungscode an die Eingangsadresse – er erscheint hier unter „Nicht erkannte Mails“ (nach spätestens "
        "etwa 10 Minuten). Code in Gmail eingeben.",
        "Einen Filter anlegen: Von „kleinanzeigen.de“ bzw. „mobile.de“ → „Weiterleiten an“ die Eingangsadresse.")},
    {"name": "Outlook, GMX, WEB.DE und andere", "schritte": (
        "Eine Regel bzw. einen Filter anlegen: Absender enthält „kleinanzeigen.de“ bzw. „mobile.de“ → „Weiterleiten an“ die Eingangsadresse.",
        "Manche Anbieter verlangen eine Bestätigung – die Bestätigungsmail erscheint hier unter „Nicht erkannte Mails“.")},
)
HINWEIS_DATENSCHUTZ = ("Bitte nicht alle Mails weiterleiten, sondern nur die Suchbenachrichtigungen (Filter nach Absender). "
                       "Andere Mails landen sonst unter „Nicht erkannte Mails“ und werden nach der Aufbewahrungsfrist gelöscht.")


def warnung_tage(cfg: dict) -> int:
    """``config.yaml → postfach → warnung_tage``; ``ValueError`` mit verständlichem Text."""
    wert = (cfg.get("postfach") or {}).get("warnung_tage", STANDARD_WARNUNG_TAGE)
    if isinstance(wert, bool) or not isinstance(wert, int) or not MIN_WARNUNG_TAGE <= wert <= MAX_WARNUNG_TAGE:
        raise ValueError(f"config.yaml → postfach → warnung_tage: ganze Zahl von {MIN_WARNUNG_TAGE} bis {MAX_WARNUNG_TAGE} erwartet")
    return wert


def _zeit(iso) -> datetime | None:
    if not isinstance(iso, str):
        return None
    try:
        z = datetime.fromisoformat(iso)
    except ValueError:
        return None
    return z.replace(tzinfo=None) if z.tzinfo else z


def _json(pfad: Path) -> dict:
    try:
        daten = json.loads(pfad.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return daten if isinstance(daten, dict) else {}


# ---------- Stand je Mandant (schreibt das Postfach, liest die App) ----------
def stand_lesen(mandant_ordner: Path) -> dict:
    """``{"letzte_mail": datetime|None, "letzte_suchagent": datetime|None, "adresse_seit": datetime|None}``."""
    d = mandant_ordner / "daten"
    stand = _json(d / STAND_DATEI)
    return {"letzte_mail": _zeit(stand.get("letzte_mail")), "letzte_suchagent": _zeit(stand.get("letzte_suchagent")),
            "adresse_seit": _zeit(_json(d / "eingang.json").get("erzeugt_am"))}


def stand_merken(mandant_ordner: Path, suchagent: bool, jetzt: datetime | None = None) -> None:
    """Zustellung vermerken (atomar, Rechte 600). Fehler werden protokolliert, nie weitergereicht – die Mail ist ja schon abgelegt."""
    jetzt_text = (jetzt or datetime.now()).isoformat(timespec="seconds")
    ziel = mandant_ordner / "daten" / STAND_DATEI
    try:
        stand = {k: v for k, v in _json(ziel).items() if k in ("letzte_mail", "letzte_suchagent") and isinstance(v, str)}
        stand["letzte_mail"] = jetzt_text
        if suchagent:
            stand["letzte_suchagent"] = jetzt_text
        ziel.parent.mkdir(parents=True, exist_ok=True)
        tmp = ziel.with_name(f"{ziel.name}.{os.getpid()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(stand, f)
        os.replace(tmp, ziel)
    except OSError as e:
        log.warning("Eingang: Stand für %s nicht gespeichert (%s)", mandant_ordner.name, type(e).__name__)


def warnung(stand: dict, jetzt: datetime, tage: int) -> dict | None:
    """Warnung, wenn seit ``tage`` Tagen keine Suchagent-Mail kam. Ohne je eine Mail zählt ab dem Anlegen der Adresse; ohne Adresse keine."""
    letzte = stand.get("letzte_suchagent")
    bezug = letzte or stand.get("adresse_seit")
    if bezug is None:
        return None
    n = (jetzt.date() - bezug.date()).days
    if n < tage:
        return None
    return {"tage": n, "nie": letzte is None}


# ---------- Nicht erkannte Mails ----------
def _betreff(roh: bytes) -> str | None:
    from email import message_from_bytes, policy
    try:
        kopf = roh.split(b"\n\n", 1)[0].split(b"\r\n\r\n", 1)[0]
        wert = message_from_bytes(kopf, policy=policy.compat32).get("Subject")
        if wert is None:
            return None
        text = str(make_header(decode_header(str(wert)[:2000])))
    except (ValueError, TypeError, LookupError, UnicodeError, RecursionError):
        return None
    text = " ".join(text.split())
    return text[:MAX_BETREFF - 1] + "…" if len(text) > MAX_BETREFF else text


def _ohne_skript(html: str) -> str:
    """``<script>``/``<style>``-Blöcke entfernen – lineare Suche statt Regex mit Rückverfolgung (QA M1)."""
    klein, teile, pos = html.lower(), [], 0
    while True:
        treffer = [(i, t) for t in ("script", "style") if (i := klein.find("<" + t, pos)) >= 0]
        if not treffer:
            teile.append(html[pos:])
            break
        i, t = min(treffer)
        teile.append(html[pos:i])
        ende = klein.find("</" + t, i)
        if ende < 0:
            break                                         # nicht geschlossen: Rest verwerfen
        schluss = klein.find(">", ende)
        pos = len(html) if schluss < 0 else schluss + 1
    return " ".join(teile)


def _auszug(mail) -> str | None:
    text = mail.text
    if not text and mail.html:
        text = re.sub(r"<[^>]*>", " ", _ohne_skript(mail.html[:50_000]))
        from html import unescape
        text = unescape(text)
    if not text:
        return None
    text = " ".join(text[:20_000].split())
    return text[:MAX_AUSZUG - 1] + "…" if len(text) > MAX_AUSZUG else text


def nicht_erkannte_mails(mail_ordner: Path, anzahl: int = MAX_NICHT_ERKANNT) -> list[dict]:
    """Neueste ``anzahl`` Mails aus ``import/email/nicht_erkannt/``: Zeit (Ablage), Absender-Domain, Betreff, Textauszug.
    Gelesen werden je Mail nur die ersten ``MAX_LESEN`` Bytes (die Seite läuft unter der Datenbanksperre des Mandanten); eine unlesbare
    Mail erscheint mit leerem Betreff und Hinweis."""
    ordner = mail_ordner / "nicht_erkannt"
    dateien = []
    for p in eml_dateien(ordner):
        try:
            dateien.append((p.stat().st_mtime, p))
        except OSError:
            continue
    erg = []
    for mtime, p in sorted(dateien, key=lambda x: x[0], reverse=True)[:anzahl]:
        eintrag = {"datei": p.name, "zeit": datetime.fromtimestamp(mtime).isoformat(timespec="minutes"), "absender": None,
                   "betreff": None, "auszug": None, "hinweis": None}
        try:
            with p.open("rb") as f:
                roh = f.read(MAX_LESEN)
            mail = zerlege(roh)
            eintrag.update(absender=mail.absender_domain, betreff=_betreff(roh), auszug=_auszug(mail))
        except (OSError, MailFehler) as e:
            eintrag["hinweis"] = f"nicht lesbar ({e})" if isinstance(e, MailFehler) else "nicht lesbar"
        erg.append(eintrag)
    return erg


# ---------- Quellenstatus je Weg (P8a-04) ----------
def quellenstatus(laeufe: list[dict], jetzt: datetime, mail_erwartet: bool = False) -> dict[str, dict]:
    """Je Weg: Vorgänge und neue Inserate in den letzten 7 und 30 Tagen, letzter Vorgang, Hinweis bei Lücken.

    ``laeufe``: Einträge des Laufprotokolls (mindestens 30 Tage). Als Eingang zählen nur Vorgänge ohne Fehler; fehlgeschlagene
    (Fehler, abgebrochen, gesperrt) werden getrennt gezählt (QA M2), laufende gar nicht. ``mail_erwartet``: Der Mandant hat eine
    Eingangsadresse – dann ist „noch nie eine Mail“ eine Lücke."""
    erg = {}
    for weg, w in WEGE.items():
        z = {t: {"vorgaenge": 0, "neu": 0, "fehlgeschlagen": 0} for t in ZEITRAEUME}
        letzte = None
        for lf in laeufe:
            if lf.get("art") not in w["arten"] or not lf.get("ende"):
                continue
            start = _zeit(lf.get("start"))
            if start is None:
                continue
            alter = (jetzt.date() - start.date()).days
            ok = lf.get("ergebnis") == "ok"
            for t in ZEITRAEUME:
                if alter < t:
                    if ok:
                        z[t]["vorgaenge"] += 1
                        z[t]["neu"] += int(lf.get("neu") or 0)
                    else:
                        z[t]["fehlgeschlagen"] += 1
            if ok:
                letzte = max(letzte, start) if letzte else start
        hinweis = None
        if z[7]["fehlgeschlagen"] and not z[7]["vorgaenge"]:
            hinweis = f"in den letzten 7 Tagen {z[7]['fehlgeschlagen']} fehlgeschlagene Vorgänge und keiner ohne Fehler – Statusseite prüfen."
        elif z[30]["vorgaenge"] and not z[7]["vorgaenge"]:
            hinweis = "in den letzten 7 Tagen kein Eingang – davor schon. Suchagent oder Weiterleitung noch aktiv?"
        elif weg == "mail" and mail_erwartet and not z[30]["vorgaenge"]:
            hinweis = "in den letzten 30 Tagen kein Mail-Eingang – Suchagent und Weiterleitung einrichten (Anleitung oben)."
        erg[weg] = {"name": w["name"], "tage": {str(t): z[t] for t in ZEITRAEUME},
                    "letzte": letzte.isoformat(timespec="minutes") if letzte else None, "hinweis": hinweis}
    return erg
