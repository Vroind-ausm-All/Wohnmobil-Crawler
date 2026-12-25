"""Gemeinsames Plattform-Postfach (P8a-01, F3, ADR-071): Suchagenten-Mails aller Mandanten aus EINEM IMAP-Postfach abholen.

Jeder Mandant bekommt eine persönliche Plus-Adresse ``<lokal>+<kennung>.<suffix>@<domain>``. Das Suffix ist zufällig (80 Bit) und liegt
nur im Mandantenordner (``daten/eingang.json``, Rechte 600); zugeordnet wird **allein** über Kennung *und* passendes Suffix – eine
erratene Kennung ohne Suffix landet in der Quarantäne der Plattform. Zugestellt wird als ``.eml`` in den Mail-Ordner des Mandanten
(``import/email/``); eingelesen wird mit dem bestehenden Mail-Import (``Importer.importiere_mails``). Bewusst nicht gelesen wird der
Inhalt zuordenbarer Mails hier: ihn sieht nur der Mandant. Nicht erkannte Absender gehen in ``import/email/nicht_erkannt/`` des
Mandanten (z. B. Bestätigungsmails einer Weiterleitung), unlesbare Mails in ``…/fehlerhaft/``. Ins Protokoll kommen nur Anzahlen,
Kennungen und Gründe – keine Adressen, Betreffs oder Inhalte.

Zugangsdaten nur aus Umgebungsvariablen. Ohne Netz testbar: ``abholen`` nimmt jedes Objekt mit der kleinen IMAP-Schnittstelle von
``imaplib`` (``uid``, ``expunge``); ``verbinden`` baut die echte TLS-Verbindung.
"""
from __future__ import annotations

import hashlib
import hmac
import imaplib
import json
import logging
import os
import re
import secrets
import ssl
import time
from dataclasses import dataclass
from datetime import datetime
from email import policy
from email.parser import BytesHeaderParser
from email.utils import getaddresses
from pathlib import Path

from .einrichtung import stand_merken
from .email import PARSER, UNTERORDNER
from .email.nachricht import MAX_BYTES, MAX_KOPF, MailFehler, zerlege
from .seiten import import_ordner

log = logging.getLogger("scout.postfach")

DATEI = "eingang.json"                  # im Ordner daten/ des Mandanten
SUFFIX_LAENGE = 16                      # Zeichen a–z, 2–7 (Base32 von 10 Byte = 80 Bit)
MAX_VERSUCHE_FAKTOR = 5                 # je Lauf höchstens max_mails × 5 Mails ansehen (gescheiterte zählen nicht zur Grenze)
_SUFFIX = re.compile(r"[a-z2-7]{16}")
EMPFAENGER_KOEPFE = ("Delivered-To", "X-Original-To", "Envelope-To", "X-Envelope-To", "To", "Cc")
MAX_ADRESSEN = 50                       # Empfängeradressen je Mail, die geprüft werden
QUARANTAENE = "postfach-quarantaene"    # unter daten/ der Plattform
ZIEL_UNTERORDNER = {"eingang": "", "nicht_erkannt": "nicht_erkannt", "fehlerhaft": "fehlerhaft"}


class PostfachFehler(ValueError):
    """Einstellung fehlt oder ist ungültig – verständliche Meldung für den Betreiber; es wurde nichts abgeholt."""


@dataclass(frozen=True)
class Einstellungen:
    aktiv: bool
    server: str
    port: int
    benutzer_variable: str
    passwort_variable: str
    ordner: str
    lokal: str                  # Teil vor dem „+“, z. B. „eingang“
    domain: str                 # z. B. „scout.example.de“
    max_mails: int
    quarantaene_tage: int


def einstellungen(cfg: dict) -> Einstellungen:
    """``config.yaml → postfach`` geprüft. ``PostfachFehler`` mit Hinweis, was fehlt; ausgeschaltet ist gültig."""
    p = cfg.get("postfach") or {}
    if not isinstance(p, dict):
        raise PostfachFehler("config.yaml → postfach: erwartet wird ein Abschnitt mit Einträgen")
    aktiv = p.get("aktiv") is True
    adresse = str(p.get("adresse") or "").strip().lower()
    lokal, _, domain = adresse.partition("@")
    if adresse and (not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,30}", lokal) or "+" in lokal
                    or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", domain)):
        raise PostfachFehler(f"config.yaml → postfach → adresse {adresse!r}: erwartet z. B. eingang@scout.example.de (ohne „+“)")

    def zahl(name: str, standard: int, mini: int, maxi: int) -> int:
        wert = p.get(name, standard)
        if isinstance(wert, bool) or not isinstance(wert, int) or not mini <= wert <= maxi:
            raise PostfachFehler(f"config.yaml → postfach → {name}: ganze Zahl von {mini} bis {maxi} erwartet")
        return wert

    e = Einstellungen(aktiv=aktiv, server=str(p.get("server") or "").strip(), port=zahl("port", 993, 1, 65535),
                      benutzer_variable=str(p.get("benutzer_variable") or "SCOUT_POSTFACH_BENUTZER"),
                      passwort_variable=str(p.get("passwort_variable") or "SCOUT_POSTFACH_PASSWORT"),
                      ordner=str(p.get("ordner") or "INBOX"), lokal=lokal, domain=domain,
                      max_mails=zahl("max_mails", 200, 1, 5000), quarantaene_tage=zahl("quarantaene_tage", 14, 1, 90))
    for name in ("benutzer_variable", "passwort_variable"):
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{2,63}", getattr(e, name)):
            raise PostfachFehler(f"config.yaml → postfach → {name}: Name einer Umgebungsvariablen erwartet (kein Passwort eintragen)")
    if aktiv and not (e.server and e.lokal):
        raise PostfachFehler("config.yaml → postfach: für aktiv: true werden server und adresse gebraucht")
    return e


# ---------- Adresse je Mandant ----------
def _datei(mandant_ordner: Path) -> Path:
    return mandant_ordner / "daten" / DATEI


def suffix_lesen(mandant_ordner: Path) -> str | None:
    """Gespeichertes Suffix oder None (keins angelegt oder Datei unbrauchbar – dann wird nichts zugeordnet)."""
    try:
        daten = json.loads(_datei(mandant_ordner).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    s = daten.get("suffix") if isinstance(daten, dict) else None
    return s if isinstance(s, str) and _SUFFIX.fullmatch(s) else None


def suffix_erzeugen(mandant_ordner: Path, neu: bool = False) -> str:
    """Legt das Suffix an (Rechte 600). Vorhandenes bleibt, außer ``neu=True`` – dann gilt die alte Adresse sofort nicht mehr."""
    if not neu and (vorhanden := suffix_lesen(mandant_ordner)):
        return vorhanden
    import base64
    s = base64.b32encode(secrets.token_bytes(10)).decode("ascii").lower()[:SUFFIX_LAENGE]
    ziel = _datei(mandant_ordner)
    ziel.parent.mkdir(parents=True, exist_ok=True)
    inhalt = json.dumps({"suffix": s, "erzeugt_am": datetime.now().isoformat(timespec="seconds")})
    if not neu:                                       # erstmals: exklusiv anlegen – zwei gleichzeitige Aufrufe liefern dasselbe Suffix
        try:
            fd = os.open(ziel, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            if vorhanden := suffix_lesen(mandant_ordner):
                return vorhanden
        else:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(inhalt)
            return s
    tmp = ziel.with_name(ziel.name + f".{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(inhalt)
    os.replace(tmp, ziel)
    return s


def adresse(e: Einstellungen, kennung: str, suffix: str) -> str:
    if not (e.lokal and e.domain):
        raise PostfachFehler("config.yaml → postfach → adresse fehlt (z. B. eingang@scout.example.de)")
    lokal = f"{e.lokal}+{kennung}.{suffix}"
    if len(lokal) > 64:
        raise PostfachFehler(f"Adresse zu lang ({len(lokal)} Zeichen vor dem @, erlaubt 64) – kürzeren Teil vor dem @ wählen")
    return f"{lokal}@{e.domain}"


# ---------- Zuordnung (ohne Netz, ohne Dateien) ----------
def _kopf(roh: bytes) -> bytes:
    ende = re.search(rb"\r?\n\r?\n", roh[:MAX_KOPF + 4])
    return roh[:ende.start()] if ende else roh[:MAX_KOPF]


def empfaenger(roh: bytes) -> list[str]:
    """Empfängeradressen aus den Kopfzeilen (Zustell- vor Anzeigeköpfen), klein geschrieben, höchstens ``MAX_ADRESSEN``."""
    try:
        kopf = BytesHeaderParser(policy=policy.compat32).parsebytes(_kopf(roh))
    except (ValueError, TypeError, RecursionError):
        return []
    werte = []
    for name in EMPFAENGER_KOEPFE:
        werte.extend(str(w)[:8192] for w in (kopf.get_all(name) or [])[:20])
    try:
        paare = getaddresses(werte)
    except (ValueError, TypeError, RecursionError):
        return []
    return [a.strip().lower() for _, a in paare if "@" in a][:MAX_ADRESSEN]


def zuordnen(roh: bytes, e: Einstellungen, suffixe: dict[str, str]) -> tuple[str | None, str]:
    """→ (Kennung, „ok“) oder (None, Grund). ``suffixe``: Kennung → gespeichertes Suffix. Vergleich in konstanter Zeit."""
    muster = re.compile(rf"{re.escape(e.lokal)}\+([a-z0-9][a-z0-9-]{{1,30}})\.([a-z0-9]{{1,64}})@{re.escape(e.domain)}")
    treffer, erkannt = set(), False
    for a in empfaenger(roh):
        m = muster.fullmatch(a)
        if not m:
            continue
        erkannt = True
        k, s = m.groups()
        soll = suffixe.get(k)
        if soll and hmac.compare_digest(s.encode(), soll.encode()):
            treffer.add(k)
    if len(treffer) == 1:
        return treffer.pop(), "ok"
    if len(treffer) > 1:
        return None, "mehrdeutig"
    return None, "falsches_suffix" if erkannt else "keine_eingangsadresse"


def einordnen(roh: bytes) -> str:
    """Wohin beim Mandanten: „eingang“ (bekannter Absender), „nicht_erkannt“ oder „fehlerhaft“ (nicht lesbar)."""
    try:
        mail = zerlege(roh)
    except MailFehler:
        return "fehlerhaft"
    return "eingang" if any(p.absender_passt(mail) for p in PARSER) else "nicht_erkannt"


# ---------- Ablage ----------
def _schreibe(ordner: Path, roh: bytes) -> tuple[Path, bool]:
    """Atomar als ``postfach-<hash>.eml`` (Rechte 600). Gleicher Inhalt schon da → (Pfad, False), nichts geschrieben."""
    ordner.mkdir(parents=True, exist_ok=True)
    ziel = ordner / f"postfach-{hashlib.sha256(roh).hexdigest()[:32]}.eml"
    if ziel.exists():
        return ziel, False
    tmp = ordner / f".{ziel.stem}.{os.getpid()}.tmp"            # keine .eml-Endung: der Mail-Import liest sie nicht halb geschrieben
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(roh)
    os.replace(tmp, ziel)
    return ziel, True


@dataclass
class Mandantenziel:
    kennung: str
    suffix: str
    mail_ordner: Path           # import/email/ des Mandanten
    ordner: Path | None = None  # Mandantenordner – dort vermerkt die Zustellung „letzte Mail am …“ (P8a-02)


def ziele(grund_cfg: dict, basis: Path) -> dict[str, Mandantenziel]:
    """Alle Mandanten mit Eingangsadresse. Ein kaputter Mandant fehlt nur selbst (seine Mails gehen in die Quarantäne)."""
    from .. import mandanten
    erg = {}
    for k in mandanten.kennungen(grund_cfg, basis):
        try:
            m = mandanten.mandant_cfg(grund_cfg, basis, k)
            suffix = suffix_lesen(mandanten.ordner(grund_cfg, basis, k))
        except (mandanten.MandantenFehler, OSError, ValueError) as ex:
            log.warning("Postfach: Mandant %s übersprungen (%s)", k, type(ex).__name__)
            continue
        if suffix:
            erg[k] = Mandantenziel(k, suffix, import_ordner(m, basis) / UNTERORDNER, mandanten.ordner(grund_cfg, basis, k))
    return erg


def quarantaene_aufraeumen(ordner: Path, tage: int, jetzt: float | None = None) -> int:
    if not ordner.is_dir():
        return 0
    grenze = (jetzt or time.time()) - tage * 86400
    n = 0
    for p in ordner.iterdir():
        try:
            if p.is_file() and not p.is_symlink() and p.stat().st_mtime < grenze:
                p.unlink()
                n += 1
        except OSError:
            pass
    return n


# ---------- Abholen ----------
def _antwort_bytes(daten) -> bytes | None:
    for teil in daten or []:
        if isinstance(teil, tuple) and len(teil) >= 2 and isinstance(teil[1], (bytes, bytearray)):
            return bytes(teil[1])
    return None


def _groesse(daten) -> int | None:
    for teil in daten or []:
        kopf = teil[0] if isinstance(teil, tuple) else teil
        if isinstance(kopf, (bytes, bytearray)) and (m := re.search(rb"RFC822\.SIZE (\d+)", kopf)):
            return int(m.group(1))
    return None


def abholen(imap, e: Einstellungen, ziel: dict[str, Mandantenziel], quarantaene: Path) -> dict:
    """Holt bis zu ``max_mails`` Mails, legt sie ab und löscht sie danach im Postfach. Eine Mail, die nicht abgelegt werden konnte
    (z. B. Schreibfehler im Ordner eines Mandanten, unerwarteter Fehler), bleibt im Postfach und wird beim nächsten Lauf erneut versucht;
    sie zählt nicht zur Grenze, damit liegen gebliebene Mails die übrigen Mandanten nicht blockieren (höchstens ``max_mails`` ×
    ``MAX_VERSUCHE_FAKTOR`` Mails je Lauf). Zu große Mails bleiben ungelesen im Postfach (Betreiber löscht von Hand).
    Rückgabe: Anzahlen gesamt, je Mandant und je Quarantäne-Grund."""
    stat = {"abgeholt": 0, "zugestellt": 0, "doppelt": 0, "nicht_erkannt": 0, "fehlerhaft": 0, "quarantaene": 0, "zu_gross": 0,
            "fehler": 0, "je_mandant": {}, "gruende": {}}
    suffixe = {k: z.suffix for k, z in ziel.items()}
    typ, daten = imap.uid("SEARCH", None, "ALL")
    if typ != "OK":
        raise PostfachFehler("Postfach: Suche fehlgeschlagen")
    uids = (daten[0] or b"").split()[: e.max_mails * MAX_VERSUCHE_FAKTOR] if daten else []
    geloescht = erledigt = 0
    zugestellt: dict[str, bool] = {}                      # Mandant → mindestens eine erkannte Suchagent-Mail
    try:
        for uid in uids:
            if erledigt >= e.max_mails:
                break
            try:
                typ, d = imap.uid("FETCH", uid, "(RFC822.SIZE)")
                groesse = _groesse(d) if typ == "OK" else None
                if groesse is None:
                    raise PostfachFehler("Größe unbekannt")
                if groesse > MAX_BYTES:                       # nicht herunterladen, nicht löschen; der Mail-Import würde sie ohnehin ablehnen
                    stat["zu_gross"] += 1
                    log.warning("Postfach: Mail %s zu groß (%d Byte) – bleibt ungelesen im Postfach", uid.decode(errors="replace"), groesse)
                    continue
                typ, d = imap.uid("FETCH", uid, "(BODY.PEEK[])")
                roh = _antwort_bytes(d) if typ == "OK" else None
                if roh is None:
                    raise PostfachFehler("Inhalt nicht lesbar")
                stat["abgeholt"] += 1
                kennung, grund = zuordnen(roh, e, suffixe)
                if kennung is None:
                    if _schreibe(quarantaene, roh)[1]:
                        stat["quarantaene"] += 1
                        stat["gruende"][grund] = stat["gruende"].get(grund, 0) + 1
                    else:
                        stat["doppelt"] += 1
                else:
                    art = einordnen(roh)
                    _, neu = _schreibe(ziel[kennung].mail_ordner / ZIEL_UNTERORDNER[art], roh)
                    if neu:
                        zugestellt[kennung] = zugestellt.get(kennung, False) or art == "eingang"
                    if not neu:
                        stat["doppelt"] += 1
                    elif art == "eingang":
                        stat["zugestellt"] += 1
                        stat["je_mandant"][kennung] = stat["je_mandant"].get(kennung, 0) + 1
                    else:
                        stat[art] += 1
                imap.uid("STORE", uid, "+FLAGS", "(\\Deleted)")
                geloescht += 1
                erledigt += 1
            except Exception as ex:  # noqa: BLE001 – eine Mail darf die übrigen nicht aufhalten (QA Q2)
                stat["fehler"] += 1                           # bleibt im Postfach, nächster Lauf versucht es erneut
                log.warning("Postfach: Mail %s nicht abgelegt (%s) – bleibt im Postfach", uid.decode(errors="replace"), type(ex).__name__)
        if geloescht:
            imap.expunge()
    finally:                                              # auch nach einem Abbruch: Zugestelltes vermerken (QA N2)
        for kennung, suchagent in zugestellt.items():
            if ziel[kennung].ordner is not None:
                stand_merken(ziel[kennung].ordner, suchagent)
    log.info("Postfach: %d abgeholt, %d zugestellt, %d doppelt, %d nicht erkannt, %d fehlerhaft, %d Quarantäne %s, %d zu groß, %d Fehler; "
             "je Mandant %s", stat["abgeholt"], stat["zugestellt"], stat["doppelt"], stat["nicht_erkannt"], stat["fehlerhaft"],
             stat["quarantaene"], stat["gruende"] or "", stat["zu_gross"], stat["fehler"], stat["je_mandant"] or "–")
    return stat


def verbinden(e: Einstellungen, umgebung: dict | None = None, timeout: float = 60):
    """Echte IMAP-Verbindung über TLS (Zertifikat geprüft), angemeldet und Ordner gewählt."""
    umgebung = os.environ if umgebung is None else umgebung
    benutzer, passwort = umgebung.get(e.benutzer_variable), umgebung.get(e.passwort_variable)
    if not benutzer or not passwort:
        raise PostfachFehler(f"Zugangsdaten fehlen: Umgebungsvariablen {e.benutzer_variable} und {e.passwort_variable} setzen")
    imap = imaplib.IMAP4_SSL(e.server, e.port, ssl_context=ssl.create_default_context(), timeout=timeout)
    try:
        imap.login(benutzer, passwort)
        typ, _ = imap.select(e.ordner)
        if typ != "OK":
            raise PostfachFehler(f"Postfach-Ordner {e.ordner!r} nicht gefunden")
    except BaseException:
        try:
            imap.logout()
        except Exception:  # noqa: BLE001 – Verbindung ist ohnehin unbrauchbar
            pass
        raise
    return imap


def lauf(grund_cfg: dict, basis: Path, imap=None, umgebung: dict | None = None) -> dict:
    """Ein Abholvorgang für alle Mandanten: Einstellungen prüfen, verbinden (oder ``imap`` nutzen), abholen, Quarantäne aufräumen."""
    e = einstellungen(grund_cfg)
    if not e.aktiv:
        raise PostfachFehler("Postfach ist ausgeschaltet (config.yaml → postfach → aktiv: true) – es wurde nichts abgeholt")
    ordner_q = basis / "daten" / QUARANTAENE
    eigene = imap is None
    imap = verbinden(e, umgebung) if eigene else imap
    try:
        stat = abholen(imap, e, ziele(grund_cfg, basis), ordner_q)
    finally:
        if eigene:
            try:
                imap.logout()
            except Exception:  # noqa: BLE001
                pass
    stat["quarantaene_geloescht"] = quarantaene_aufraeumen(ordner_q, e.quarantaene_tage)
    return stat
