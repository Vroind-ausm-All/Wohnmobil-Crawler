"""Bezahlung über Stripe (P8c-03/04, ADR-083): Bezahlseite, Kundenportal, Rechnungen und Webhooks. Ab Werk aus (``config.yaml → zahlung``).

Zahlungsdaten gibt der Kunde nur bei Stripe ein. Hier stehen Kundennummer, Abo und Status, sonst nichts. Eine Meldung von Stripe ist nur der
Anlass, den Stand dort frisch abzurufen (``abgleich``): Doppelte, verspätete und vertauschte Meldungen richten so keinen Schaden an, und die
tägliche Wartung holt verlorene nach. Zwei Wege zum Abo: Lastschrift, PayPal und Karte über die Bezahlseite; Überweisung als Rechnung mit
Zahlungsziel, weil Stripes Bezahlseite sie für Abos nicht anbietet.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from urllib.parse import urlparse

import requests

from .lebenszyklus import ABO_LAEUFT, Lebenszyklus
from .mandanten import MandantenFehler
from .plattform import AKTIV, GEKUENDIGT, GELOESCHT, GESPERRT, SCHREIBBAR, TEST, UEBERFAELLIG, Plattform, StatusKonflikt

log = logging.getLogger("scout.zahlung")

SCHLUESSEL, WEBHOOK = "SCOUT_STRIPE_SCHLUESSEL", "SCOUT_STRIPE_WEBHOOK"          # Umgebungsvariablen
API, VERSION = "https://api.stripe.com/v1/", "2025-06-30.basil"                 # Version fest: Antworten ändern sich nicht von selbst
STANDARD = {"aktiv": False, "preise": {}, "steuersatz": "", "zahlungsarten": ["sepa_debit", "paypal"], "ueberweisung": True,
            "zahlungsziel_tage": 14, "portal_konfiguration": ""}
ARTEN = {"sepa_debit": "SEPA-Lastschrift", "paypal": "PayPal", "card": "Karte"}
ONLINE, UEBERWEISUNG = "online", "ueberweisung"
WER = "Stripe"                                               # „wer“ im Protokoll
GUT, OFFEN = ("trialing", "active"), ("past_due", "unpaid")
TOLERANZ = 300                                               # Sekunden: ältere Meldungen gelten als wiederholt eingespielt
PREISE_ALTER = 3600
EREIGNISSE = ("customer.subscription.", "checkout.session.", "invoice.")
ADRESSE = {"firma": ("Firma", 200), "strasse": ("Straße und Hausnummer", 200), "plz": ("Postleitzahl", 5), "ort": ("Ort", 100), "email": ("E-Mail", 254)}


class ZahlungFehler(MandantenFehler):
    """Verständliche Meldung, ohne Zugangsdaten und ohne Angaben des Kunden."""


class Voruebergehend(ZahlungFehler):
    """Stripe nicht erreichbar oder Anfrage abgelehnt – später erneut versuchen."""

    def __init__(self, text: str, status: int = 0, code: str = ""):
        super().__init__(text)
        self.status, self.code = status, code


class SignaturFalsch(ZahlungFehler):
    pass


def einstellungen(cfg: dict) -> dict:
    roh = cfg.get("zahlung") or {}
    if not isinstance(roh, dict) or set(roh) - set(STANDARD):
        raise ZahlungFehler(f"zahlung: erlaubt sind {', '.join(STANDARD)}")
    e = {**STANDARD, **roh}
    for f in ("aktiv", "ueberweisung"):
        if not isinstance(e[f], bool):
            raise ZahlungFehler(f"zahlung → {f}: true oder false erwartet")
    tarife = (cfg.get("tarife") or {}).get("liste") or {}
    preise = e["preise"] or {}
    if not isinstance(preise, dict) or any(t not in tarife for t in preise):
        raise ZahlungFehler("zahlung → preise: je Tarif aus tarife → liste eine Preis-Kennung von Stripe erwartet (price_…)")
    if any(not re.fullmatch(r"price_\w+", str(p)) for p in preise.values()) or len(set(preise.values())) != len(preise):
        raise ZahlungFehler("zahlung → preise: Preis-Kennungen beginnen mit price_ und dürfen nur einmal vorkommen")
    if not isinstance(e["zahlungsarten"], list) or any(a not in ARTEN for a in e["zahlungsarten"]):
        raise ZahlungFehler(f"zahlung → zahlungsarten: möglich sind {', '.join(ARTEN)}")
    steuer = str(e["steuersatz"] or "")
    if steuer and steuer != "ohne" and not re.fullmatch(r"txr_\w+", steuer):
        raise ZahlungFehler("zahlung → steuersatz: Kennung von Stripe (txr_…) oder „ohne“ erwartet")
    ziel = e["zahlungsziel_tage"]
    if isinstance(ziel, bool) or not isinstance(ziel, int) or not 1 <= ziel <= 90:
        raise ZahlungFehler("zahlung → zahlungsziel_tage: ganze Zahl von 1 bis 90 erwartet")
    portal = str(e["portal_konfiguration"] or "")
    if portal and not re.fullmatch(r"bpc_\w+", portal):
        raise ZahlungFehler("zahlung → portal_konfiguration: Kennung von Stripe (bpc_…) erwartet")
    return {**e, "preise": preise, "steuersatz": steuer, "portal_konfiguration": portal}


def _flach(daten: dict, vor: str = "") -> list[tuple[str, str]]:
    """Verschachtelte Angaben in Stripes Schreibweise: ``{"a": {"b": [1]}}`` → ``a[b][0]=1``."""
    erg = []
    for k, w in daten.items():
        name = f"{vor}[{k}]" if vor else str(k)
        if isinstance(w, dict):
            erg += _flach(w, name)
        elif isinstance(w, list):
            erg += _flach(dict(enumerate(w)), name)
        elif w is not None:
            erg.append((name, str(w).lower() if isinstance(w, bool) else str(w)))
    return erg


class Stripe:
    """Schmaler Zugang zur Schnittstelle von Stripe. Schlüssel und Antworttexte kommen nie ins Log."""

    def __init__(self, schluessel: str, adresse: str = API):
        self._schluessel, self.adresse = schluessel, adresse
        self.echt = "_live_" in schluessel

    def __call__(self, methode: str, pfad: str, daten: dict | None = None, einmalig: str | None = None) -> dict:
        """``einmalig``: Schlüssel, unter dem Stripe eine wiederholte Anfrage erkennt und nicht ein zweites Mal ausführt."""
        felder, kopf = _flach(daten or {}), {"Stripe-Version": VERSION, **({"Idempotency-Key": einmalig} if einmalig else {})}
        try:
            r = requests.request(methode, self.adresse + pfad, auth=(self._schluessel, ""), headers=kopf, timeout=(5, 20),
                                 allow_redirects=False, **{"params" if methode == "GET" else "data": felder})
            antwort = r.json()
        except (requests.RequestException, ValueError) as e:
            log.warning("Stripe: %s %s nicht möglich (%s)", methode, pfad.split("/")[0], type(e).__name__)
            raise Voruebergehend("Der Zahlungsanbieter ist zurzeit nicht erreichbar – bitte später erneut versuchen") from None
        if r.status_code != 200 or not isinstance(antwort, dict):
            fehler = antwort.get("error") if isinstance(antwort, dict) else None
            code = str((fehler or {}).get("code") or (fehler or {}).get("type") or "")[:60] if isinstance(fehler, dict) or not fehler else ""
            log.warning("Stripe: %s %s abgelehnt (%s %s, Anfrage %s)", methode, pfad.split("/")[0], r.status_code, code, r.headers.get("Request-Id", "?"))
            raise Voruebergehend("Der Zahlungsanbieter hat die Anfrage abgelehnt – bitte später erneut versuchen", r.status_code, code)
        return antwort


def _nummer(w) -> str | None:
    """Kennung eines Objekts, das Stripe als Text oder ausgeklappt liefert."""
    w = w.get("id") if isinstance(w, dict) else w
    return w if isinstance(w, str) else None


def _adresse(url) -> str | None:
    """Nur echte Adressen von Stripe weitergeben – sie landen als Link oder Weiterleitung beim Kunden."""
    t = urlparse(url) if isinstance(url, str) else None
    return url if t and t.scheme == "https" and (t.hostname or "").endswith(".stripe.com") else None


def _betrag(cent: int, waehrung: str) -> str:
    text = f"{cent // 100:,}".replace(",", ".") + f",{cent % 100:02d}"
    return f"{text} {'€' if waehrung == 'eur' else waehrung.upper()}"


def pruefe_signatur(roh: bytes, kopf: str, geheimnis: str, jetzt: float) -> dict:
    """Meldung nur annehmen, wenn Stripe sie unterschrieben hat und sie frisch ist (HMAC-SHA256 über „Zeit.Inhalt“, Verfahren v1)."""
    teile = [t.strip().partition("=") for t in (kopf or "").split(",")]
    zeit = next((w for n, _, w in teile if n == "t"), "")
    if not geheimnis or not re.fullmatch(r"[0-9]{1,12}", zeit) or abs(jetzt - int(zeit)) > TOLERANZ:
        raise SignaturFalsch("Signatur fehlt oder ist abgelaufen")
    soll = hmac.new(geheimnis.encode(), zeit.encode() + b"." + roh, hashlib.sha256).hexdigest()
    if not any(n == "v1" and hmac.compare_digest(w.encode(), soll.encode()) for n, _, w in teile):
        raise SignaturFalsch("Signatur stimmt nicht")
    try:
        ereignis = json.loads(roh)
    except (ValueError, RecursionError):
        ereignis = None
    if not isinstance(ereignis, dict):
        raise SignaturFalsch("Inhalt ist nicht lesbar")
    return ereignis


class Zahlung:
    def __init__(self, plattform: Plattform, leben: Lebenszyklus | None = None, stripe: Callable | None = None, uhr: Callable[[], float] = time.time):
        self.plattform, self.e, self.uhr = plattform, einstellungen(plattform.cfg), uhr
        self.leben = leben or Lebenszyklus(plattform)
        schluessel = (os.environ.get(SCHLUESSEL) or "").strip()
        self.webhook_geheimnis = (os.environ.get(WEBHOOK) or "").strip()
        self.stripe = stripe or (Stripe(schluessel) if re.fullmatch(r"[sr]k_(test|live)_\w+", schluessel) else None)
        self._sperre = threading.Lock()                      # Bestellung und Abgleich nacheinander
        self._preise: tuple[float, list[dict]] = (0.0, [])

    # ---------- Bereitschaft ----------
    def gruende(self) -> list[str]:
        """Was zur Bezahlung noch fehlt (leer = bereit)."""
        g = []
        if not self.e["aktiv"]:
            g.append("zahlung → aktiv ist nicht true (Freigabe durch den Betreiber)")
        if not self.e["preise"]:
            g.append("zahlung → preise fehlt")
        if not self.e["steuersatz"]:
            g.append("zahlung → steuersatz fehlt (txr_… oder „ohne“)")
        if not self.e["zahlungsarten"] and not self.e["ueberweisung"]:
            g.append("zahlung → zahlungsarten: mindestens eine Zahlungsart einschalten")
        if self.stripe is None:
            g.append(f"Umgebungsvariable {SCHLUESSEL} fehlt oder ist kein geheimer Schlüssel (sk_… oder rk_…)")
        return g

    @property
    def bereit(self) -> bool:
        return not self.gruende()

    def _ruf(self, methode: str, pfad: str, daten: dict | None = None, einmalig: str | None = None) -> dict:
        """``aktiv`` schaltet nur neue Bestellungen: Laufende Abos werden weiter abgeglichen und beendet."""
        if self.stripe is None:
            raise ZahlungFehler("Die Bezahlung ist nicht eingerichtet")
        if einmalig:
            einmalig = hashlib.sha256(json.dumps([einmalig, pfad, daten], sort_keys=True).encode()).hexdigest()
        return self.stripe(methode, pfad, daten, einmalig)

    # ---------- Datenbank ----------
    def eintrag(self, kennung: str) -> dict | None:
        if not self.plattform.pfad.exists():
            return None
        with self.plattform.db() as con:
            r = con.execute("SELECT * FROM zahlungen WHERE kennung=?", (kennung,)).fetchone()
        return dict(r) if r else None

    def eintraege(self) -> dict[str, dict]:
        if not self.plattform.pfad.exists():
            return {}
        with self.plattform.db() as con:
            return {r["kennung"]: dict(r) for r in con.execute("SELECT * FROM zahlungen ORDER BY kennung")}

    def _merke(self, kennung: str, **felder) -> None:
        with self.plattform.db(schreiben=True) as con:
            self._setze(con, kennung, **felder)

    @staticmethod
    def _setze(con, kennung: str, **felder) -> None:
        con.execute(f"UPDATE zahlungen SET {', '.join(f'{f}=?' for f in felder)} WHERE kennung=?", (*felder.values(), kennung))

    # ---------- Preise ----------
    def preise(self) -> list[dict]:
        """Preise der bestellbaren Tarife, wie sie bei Stripe stehen – dort gepflegt, damit Anzeige und Rechnung nie auseinanderlaufen."""
        zeit, liste = self._preise
        if liste and time.monotonic() - zeit < PREISE_ALTER:
            return liste
        liste = []
        for tarif, kennung in self.e["preise"].items():
            p = self._ruf("GET", f"prices/{kennung}")
            takt = p.get("recurring") or {}
            einheit = {("month", 1): "Monat", ("month", 3): "Quartal", ("year", 1): "Jahr"}.get((takt.get("interval"), takt.get("interval_count")))
            if p.get("active") is not True or p.get("currency") != "eur" or not isinstance(p.get("unit_amount"), int) or not einheit:
                raise ZahlungFehler(f"Preis für Tarif „{tarif}“ passt nicht: aktiv, in Euro und je Monat, Quartal oder Jahr erwartet")
            steuer = "" if self.e["steuersatz"] == "ohne" else " inkl. USt" if p.get("tax_behavior") == "inclusive" else " zzgl. USt"
            liste.append({"tarif": tarif, "name": self.leben.tarife["liste"][tarif]["name"],
                          "preis": f"{_betrag(p['unit_amount'], 'eur')} je {einheit}{steuer}"})
        self._preise = (time.monotonic(), liste)
        return liste

    # ---------- Bestellen ----------
    @staticmethod
    def pruefe_adresse(daten) -> dict:
        erg = {}
        for f, (titel, laenge) in ADRESSE.items():
            w = daten.get(f) if isinstance(daten, dict) else None
            w = " ".join(w.split()) if isinstance(w, str) else ""
            if not w or len(w) > laenge or not w.isprintable():
                raise ZahlungFehler(f"Bitte prüfen: {titel}")
            erg[f] = w
        if not re.fullmatch(r"[0-9]{5}", erg["plz"]):
            raise ZahlungFehler("Bitte prüfen: Postleitzahl (5 Ziffern)")
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", erg["email"]):
            raise ZahlungFehler("Bitte prüfen: E-Mail")
        return erg

    def bestellbar(self, k: dict, z: dict | None) -> bool:
        """Wer gerade kein Abo hat, darf eins bestellen – auch nach abgelaufener Testzeit. Nicht bei offener Kündigung und nicht, wenn der
        Anbieter gesperrt oder gekündigt hat."""
        if z and z["abo_status"] in ABO_LAEUFT:
            return False
        if k["status"] == GEKUENDIGT:
            return k["ende_von"] != "Betreiber"
        return not k["ende_am"] and (k["status"] in SCHREIBBAR or (k["status"] == GESPERRT and k["sperrgrund"] == "zahlung"))

    def bestellen(self, kennung: str, tarif, art, adresse, zurueck: str) -> str | None:
        """Abo bestellen. Ergebnis: Adresse der Bezahlseite, oder None bei Überweisung (das Abo läuft, die Rechnung kommt per Mail)."""
        if not self.bereit:
            raise ZahlungFehler("Die Bezahlung ist nicht eingerichtet")
        if not isinstance(tarif, str) or tarif not in self.e["preise"]:
            raise ZahlungFehler("Bitte einen Tarif wählen")
        if art not in ((ONLINE,) if self.e["zahlungsarten"] else ()) + ((UEBERWEISUNG,) if self.e["ueberweisung"] else ()):
            raise ZahlungFehler("Bitte eine Zahlungsart wählen")
        adresse = self.pruefe_adresse(adresse)
        with self._sperre:
            if not self.bestellbar(self.plattform.kunde(kennung), self.eintrag(kennung)):
                raise StatusKonflikt("Es gibt schon ein Abo oder der Vertrag ist gekündigt – bitte die Seite neu laden")
            z = self._stripe_kunde(kennung, adresse)
            self._abgleich(kennung)                          # lief eine Meldung noch nicht ein, gäbe es sonst zwei Abos
            k, z = self.plattform.kunde(kennung), self.eintrag(kennung)
            if not self.bestellbar(k, z):
                raise StatusKonflikt("Es gibt schon ein Abo oder der Vertrag ist gekündigt – bitte die Seite neu laden")
            if z["sitzung"]:
                self._sitzung_schliessen(kennung, z["sitzung"])
            if art == UEBERWEISUNG and any(r["status"] != "bezahlt" for r in self.rechnungen(kennung)):
                raise ZahlungFehler("Es gibt noch eine offene Rechnung – bitte zuerst bezahlen oder eine andere Zahlungsart wählen")
            # Gilt, bis das Abo da ist oder jemand kündigt: Wer erst nach Ablauf der Testzeit bezahlt, wird wieder aktiv
            self._merke(kennung, neu_bestellt=1)
            posten, steuer = [{"price": self.e["preise"][tarif], "quantity": 1}], [] if self.e["steuersatz"] == "ohne" else [self.e["steuersatz"]]
            beginn = self._testende(k)
            if art == UEBERWEISUNG:
                bisher = self._ruf("GET", "subscriptions", {"customer": z["stripe_kunde"], "status": "all", "limit": 100}).get("data") or []
                self._ruf("POST", "subscriptions", {
                    "customer": z["stripe_kunde"], "items": posten, "collection_method": "send_invoice", "days_until_due": self.e["zahlungsziel_tage"],
                    "default_tax_rates": steuer, "trial_end": beginn, "payment_settings": {
                        "payment_method_types": ["customer_balance"], "payment_method_options": {"customer_balance": {
                            "funding_type": "bank_transfer", "bank_transfer": {"type": "eu_bank_transfer", "eu_bank_transfer": {"country": "DE"}}}}}},
                    einmalig=f"{kennung}-{len(bisher)}")
                self._abgleich(kennung)
                return None
            s = self._ruf("POST", "checkout/sessions", {
                "mode": "subscription", "customer": z["stripe_kunde"], "line_items": posten, "payment_method_types": self.e["zahlungsarten"],
                "subscription_data": {"default_tax_rates": steuer, "trial_end": beginn},
                "tax_id_collection": {"enabled": True}, "customer_update": {"name": "auto", "address": "auto"}, "locale": "de",
                "success_url": f"{zurueck}?zahlung=ok", "cancel_url": f"{zurueck}?zahlung=abgebrochen"})
            if not (url := _adresse(s.get("url"))):
                raise Voruebergehend("Der Zahlungsanbieter hat keine Bezahlseite geliefert – bitte später erneut versuchen")
            self._merke(kennung, sitzung=_nummer(s))
            return url

    def _testende(self, k: dict) -> int | None:
        """Wer während der Testzeit bestellt, zahlt erst danach. In den letzten zwei Tagen beginnt das Abo sofort: Stripes Bezahlseite nimmt nur
        einen Beginn an, der mindestens 48 Stunden entfernt ist."""
        if k["status"] != TEST or not k["frist"]:
            return None
        ende = self._mitternacht_nach(k["frist"])
        return ende if ende > self.uhr() + 49 * 3600 else None

    @staticmethod
    def _mitternacht_nach(tag: str) -> int:
        return int(datetime.combine(date.fromisoformat(tag) + timedelta(days=1), datetime.min.time()).timestamp())

    def _stripe_kunde(self, kennung: str, a: dict) -> dict:
        daten = {"name": a["firma"], "email": a["email"], "address": {"line1": a["strasse"], "postal_code": a["plz"], "city": a["ort"], "country": "DE"},
                 "preferred_locales": ["de"], "metadata": {"kennung": kennung}}
        z = self.eintrag(kennung)
        if z:
            self._ruf("POST", f"customers/{z['stripe_kunde']}", daten)
            return z
        nummer = _nummer(self._ruf("POST", "customers", daten, einmalig=kennung))
        with self.plattform.db(schreiben=True) as con:
            con.execute("INSERT INTO zahlungen (kennung, stripe_kunde) VALUES (?,?)", (kennung, nummer))
        return self.eintrag(kennung)

    def _sitzung_beenden(self, sitzung: str) -> str | None:
        """Offene Bezahlseite schließen; Ergebnis: ihr Zustand danach („complete“: Der Kunde war schneller)."""
        try:
            self._ruf("POST", f"checkout/sessions/{sitzung}/expire")
            return "expired"
        except Voruebergehend as e:
            if e.status != 400:
                raise
        return self._ruf("GET", f"checkout/sessions/{sitzung}").get("status")

    def _sitzung_schliessen(self, kennung: str, sitzung: str) -> None:
        """Vor einer neuen Bestellung: Sonst ließen sich zwei Abos bezahlen."""
        zustand = self._sitzung_beenden(sitzung)
        if zustand == "complete":                            # gerade eben bezahlt? Ein schon wieder beendetes Abo stört dagegen nicht
            self._abgleich(kennung)
        if zustand not in ("complete", "expired") or not self.bestellbar(self.plattform.kunde(kennung), self.eintrag(kennung)):
            raise StatusKonflikt("Eine frühere Zahlung wird gerade verarbeitet – bitte in ein paar Minuten die Seite neu laden")
        self._sitzung_vergessen(kennung, sitzung)

    def _sitzung_vergessen(self, kennung: str, sitzung: str) -> None:
        with self.plattform.db(schreiben=True) as con:
            con.execute("UPDATE zahlungen SET sitzung=NULL WHERE kennung=? AND sitzung=?", (kennung, sitzung))

    # ---------- Kundenportal und Rechnungen ----------
    def portal(self, kennung: str, zurueck: str) -> str:
        z = self.eintrag(kennung)
        if not z:
            raise ZahlungFehler("Es gibt noch keine Zahlungsdaten")
        s = self._ruf("POST", "billing_portal/sessions", {"customer": z["stripe_kunde"], "return_url": zurueck, "locale": "de",
                                                         "configuration": self.e["portal_konfiguration"] or None})
        if not (url := _adresse(s.get("url"))):
            raise Voruebergehend("Der Zahlungsanbieter ist zurzeit nicht erreichbar – bitte später erneut versuchen")
        return url

    def rechnungen(self, kennung: str) -> list[dict]:
        z = self.eintrag(kennung)
        if not z:
            return []
        namen, erg = {"paid": "bezahlt", "open": "offen", "uncollectible": "offen"}, []
        for r in self._ruf("GET", "invoices", {"customer": z["stripe_kunde"], "limit": 36}).get("data") or []:
            if r.get("status") not in namen or not r.get("total") or _nummer(r.get("customer")) != z["stripe_kunde"]:
                continue                                     # Entwürfe, Stornos und Nullrechnungen der Testzeit
            faellig = r.get("due_date")
            erg.append({"nummer": r.get("number") or "", "datum": self._tag(r["created"]), "betrag": _betrag(r["total"], r.get("currency") or "eur"),
                        "status": "überfällig" if r["status"] != "paid" and faellig and faellig < self.uhr() else namen[r["status"]],
                        "faellig": self._tag(faellig) if faellig and r["status"] != "paid" else None,
                        "seite": _adresse(r.get("hosted_invoice_url")), "pdf": _adresse(r.get("invoice_pdf"))})
        return erg

    @staticmethod
    def _tag(zeit: float | None) -> str | None:
        return f"{datetime.fromtimestamp(zeit):%Y-%m-%d}" if zeit else None

    # ---------- Meldungen von Stripe ----------
    def webhook(self, roh: bytes, kopf: str) -> str | None:
        """Geprüfte Meldung auswerten; Ergebnis: Kennung des abgeglichenen Kunden. ``Voruebergehend`` → Stripe sendet die Meldung erneut."""
        ereignis = pruefe_signatur(roh, kopf, self.webhook_geheimnis, self.uhr())
        if self.stripe is None:
            raise Voruebergehend("Die Bezahlung ist nicht eingerichtet")
        if ereignis.get("livemode") is not getattr(self.stripe, "echt", False):
            log.warning("Stripe: Meldung aus dem %s verworfen", "Echtbetrieb" if ereignis.get("livemode") else "Testmodus")
            return None
        if not str(ereignis.get("type") or "").startswith(EREIGNISSE):
            return None
        daten = ereignis.get("data")
        objekt = daten.get("object") if isinstance(daten, dict) else None
        kunde = _nummer(objekt.get("customer")) if isinstance(objekt, dict) else None
        with self.plattform.db() as con:
            r = con.execute("SELECT kennung FROM zahlungen WHERE stripe_kunde=?", (kunde,)).fetchone()
        if not r:
            log.info("Stripe: Meldung ohne bekannten Kunden verworfen")
            return None
        self.abgleich(r[0])
        return r[0]

    # ---------- Abgleich ----------
    def abgleich(self, kennung: str) -> dict | None:
        """Stand des Abos bei Stripe übernehmen und das Vertragsende dorthin übertragen. Beliebig oft wiederholbar."""
        with self._sperre:
            return self._abgleich(kennung)

    def _abgleich(self, kennung: str) -> dict | None:
        try:
            return self._abgleichen(kennung)
        except (AttributeError, KeyError, IndexError, TypeError) as e:
            log.error("Stripe: unerwartete Antwort beim Abgleich von „%s“ (%s)", kennung, type(e).__name__)
            raise ZahlungFehler("Unerwartete Antwort des Zahlungsanbieters") from None

    def _lage(self, kennung: str) -> dict:
        """Vertrag und Abo in EINER Abfrage: Zwei Abfragen könnten zwischen sich die Zahlung verpassen, die ein anderer Prozess gerade einträgt."""
        with self.plattform.db() as con:
            return dict(con.execute("SELECT z.*, k.status, k.ende_am, k.frist, k.geloescht_am FROM zahlungen z JOIN kunden k USING (kennung) WHERE kennung=?",
                                    (kennung,)).fetchone())

    def _abgleichen(self, kennung: str) -> dict | None:
        z = self.eintrag(kennung)
        if not z:
            return None
        if z["sitzung"]:                                     # vor dem Abruf der Abos: Was hier noch bezahlt wurde, steht dann in der Liste
            x = self._lage(kennung)
            vorbei = x["status"] == GELOESCHT or (x["status"] == GEKUENDIGT and (not x["neu_bestellt"] or self.leben.loeschung_faellig(x)))
            zustand = self._sitzung_beenden(z["sitzung"]) if vorbei or x["ende_am"] and x["status"] != GEKUENDIGT \
                else self._ruf("GET", f"checkout/sessions/{z['sitzung']}").get("status")
            if zustand in ("complete", "expired"):
                self._sitzung_vergessen(kennung, z["sitzung"])
        beginn = self.uhr()
        abos = [a for a in self._ruf("GET", "subscriptions", {"customer": z["stripe_kunde"], "status": "all", "limit": 100}).get("data") or []
                if _nummer(a.get("customer")) == z["stripe_kunde"]]
        if not all(isinstance(a["id"], str) and isinstance(a["status"], str) for a in abos):
            raise TypeError
        laufend = [a for a in abos if a["status"] in ABO_LAEUFT]
        abo = next((a for a in laufend if a["id"] == z["stripe_abo"]), None) or next(iter(sorted(laufend, key=lambda a: a.get("status") not in GUT)), None) \
            or next((a for a in abos if a["id"] == z["stripe_abo"]), None)
        if abo:
            self._uebernehmen(kennung, abo, len(laufend), beginn)
        self._ende_uebertragen(kennung, laufend)
        return self.eintrag(kennung)

    def _uebernehmen(self, kennung: str, abo: dict, anzahl: int, beginn: float) -> None:
        """Status des Abos speichern und, wenn er sich GEÄNDERT hat, den Status des Kunden nachführen – in einer Transaktion. Ohne Änderung
        gilt, was der Betreiber inzwischen von Hand entschieden hat. Ausnahmen: Wer ein Abo hat, ist nicht mehr in der Testzeit, und eine
        neue Bestellung nimmt den Vertrag wieder auf."""
        posten = ((abo.get("items") or {}).get("data") or [{}])[0]
        preis = _nummer(posten.get("price"))
        tarif = next((t for t, p in self.e["preise"].items() if p == preis), None)
        status = abo["status"]
        with self.plattform.db(schreiben=True) as con:
            z = con.execute("SELECT * FROM zahlungen WHERE kennung=?", (kennung,)).fetchone()
            if z["stand"] and z["stand"] > beginn:
                return                                       # ein anderer Prozess hat inzwischen einen neueren Stand geholt
            alt = z["abo_status"] if z["stripe_abo"] == abo["id"] else None
            k = con.execute("SELECT * FROM kunden WHERE kennung=?", (kennung,)).fetchone()
            felder, neu = {}, k["status"] == TEST or (k["status"] == GEKUENDIGT and z["neu_bestellt"])
            if status in GUT:
                if neu or (alt not in GUT and (k["status"] == UEBERFAELLIG or (k["status"] == GESPERRT and k["sperrgrund"] == "zahlung"))):
                    felder = {"status": AKTIV, "frist": None, "sperrgrund": None}
            elif status in OFFEN and (neu or (alt not in OFFEN and k["status"] == AKTIV)):
                felder = {"status": UEBERFAELLIG, "frist": self.leben.zahlungsfrist(), "sperrgrund": None}
            if felder and k["status"] == GEKUENDIGT:
                felder.update(ende_am=None, ende_von=None)
            uebernommen = status in (*GUT, *OFFEN)
            if uebernommen and tarif and tarif != (z["abo_tarif"] if alt else None) and k["status"] != GELOESCHT:
                felder["tarif"] = tarif
            if felder:
                self.plattform.aendern(con, kennung, **felder)
                if "status" in felder:
                    self.plattform.protokolliere(con, WER, "zahlung_ok" if felder["status"] == AKTIV else "zahlung_offen", kennung)
                if felder.get("tarif", k["tarif"]) != k["tarif"]:
                    self.plattform.protokolliere(con, WER, "tarif_gesetzt", f"{kennung}: {tarif}")
            self._setze(con, kennung, stripe_abo=abo["id"], abo_status=status, abo_tarif=tarif if uebernommen else z["abo_tarif"],
                        abo_anzahl=anzahl, neu_bestellt=0 if uebernommen else z["neu_bestellt"], stand=beginn,
                        art=UEBERWEISUNG if abo.get("collection_method") == "send_invoice" else ONLINE,
                        bis=self._tag(posten.get("current_period_end")), ende=abo.get("cancel_at"))
        if felder:
            log.info("Kunde „%s“ nach Meldung von Stripe geändert (%s)", kennung, status)

    def _ende_uebertragen(self, kennung: str, laufend: list[dict]) -> None:
        """Nach dem Vertragsende darf Stripe nichts mehr abbuchen; eine zurückgenommene Kündigung gilt auch dort."""
        x = self._lage(kennung)
        soll = self._mitternacht_nach(x["ende_am"]) if x["ende_am"] else None
        wieder = x["status"] == GEKUENDIGT and x["neu_bestellt"]                    # gerade neu bestellt, Zahlung noch nicht bestätigt
        if wieder:
            return
        beendet = x["status"] in (GEKUENDIGT, GELOESCHT) or (soll is not None and soll <= self.uhr())
        for a in laufend:
            ende = a.get("cancel_at")
            if beendet:
                self._ruf("DELETE", f"subscriptions/{a['id']}")
                if a["id"] == x["stripe_abo"]:
                    self._merke(kennung, abo_status="canceled", ende=None)
                continue
            if soll and (not ende or ende > soll or (ende != soll and ende == x["ende_gesetzt"])):
                neu = soll
            elif not soll and ende and ende == x["ende_gesetzt"]:
                neu = None
            else:
                continue
            self._ruf("POST", f"subscriptions/{a['id']}", {"cancel_at": neu or ""})
            # Den Abo-Status aus dieser Antwort nicht speichern: Ein gerade eingetretener Wechsel gälte sonst als schon verarbeitet
            self._merke(kennung, ende_gesetzt=neu, **({"ende": neu} if a["id"] == x["stripe_abo"] else {}))

    def trennen(self, kennung: str, wer: str) -> None:
        """Verknüpfung mit Stripe entfernen, z. B. nach Versuchen im Testmodus. Bei Stripe selbst ändert sich nichts."""
        with self.plattform.db(schreiben=True) as con:
            if not con.execute("DELETE FROM zahlungen WHERE kennung=?", (kennung,)).rowcount:
                raise ZahlungFehler(f"Für „{kennung}“ gibt es keine Verknüpfung mit Stripe")
            self.plattform.protokolliere(con, wer, "stripe_getrennt", kennung)

    def nachziehen(self, kennung: str) -> threading.Thread | None:
        """Nach einer Kündigung oder deren Rücknahme im Hintergrund abgleichen; misslingt es, holt es die tägliche Wartung nach."""
        if not self.eintrag(kennung):
            return None

        def lauf():
            try:
                self.abgleich(kennung)
            except Exception as e:  # noqa: BLE001 – die Wartung wiederholt es
                log.warning("Stripe: Abgleich von „%s“ verschoben (%s)", kennung, type(e).__name__)
        t = threading.Thread(target=lauf, daemon=True)
        t.start()
        return t

    def wartung(self) -> dict:
        """Tägliche Wartung: erst Zahlungen abgleichen, dann Fristen anwenden, dann beendete Verträge auch bei Stripe beenden."""
        fehler = self._alle_abgleichen(self.eintraege())
        erg = self.leben.wartung(zahlung_unklar=fehler)
        fehler += self._alle_abgleichen(k for k, _, nach in erg["gewechselt"] if nach == GEKUENDIGT and k not in fehler)
        erg["fehler"] = sorted({*erg["fehler"], *fehler})
        return erg

    def _alle_abgleichen(self, kennungen) -> list[str]:
        """Kunden ohne gelungenen Abgleich. Ist Stripe mehrmals hintereinander nicht erreichbar, wird der Rest nicht mehr versucht."""
        fehler, kunden, stumm = [], self.plattform.kunden(), 0
        for kennung in list(kennungen):
            z = self.eintrag(kennung)
            offen = z and (z["abo_status"] in ABO_LAEUFT or z["sitzung"])
            if not z or (not offen and (kunden[kennung]["status"] == GELOESCHT or self.stripe is None)):
                continue
            if stumm >= 3:
                fehler.append(kennung)
                continue
            try:
                self.abgleich(kennung)
                stumm = 0
            except Exception as e:  # noqa: BLE001 – ein Kunde hält die anderen nicht auf
                stumm = stumm + 1 if isinstance(e, Voruebergehend) and not e.status else 0
                log.error("Zahlung von „%s“ nicht abgeglichen: %s", kennung, e if isinstance(e, MandantenFehler) else type(e).__name__)
                fehler.append(kennung)
        return fehler

    # ---------- Anzeige ----------
    def fuer_kunden(self, kennung: str) -> dict:
        """Abschnitt „Zahlung“ der Vertragsseite, mit Anfragen an Stripe."""
        k, z = self.plattform.kunde(kennung), self.eintrag(kennung)
        abo = None
        if z and z["abo_status"] in ABO_LAEUFT:
            abo = {"status": z["abo_status"], "art": z["art"], "bis": z["bis"], "ende": self._tag(z["ende"] and z["ende"] - 1),
                   "tarif": (self.leben.tarife["liste"].get(z["abo_tarif"]) or {}).get("name")}
        bestellbar, preise = self.bereit and self.bestellbar(k, z), []
        if bestellbar:
            try:
                preise = self.preise()
            except Voruebergehend:
                raise
            except ZahlungFehler as e:                       # z. B. Preis bei Stripe archiviert: Rechnungen bleiben erreichbar
                log.error("Bestellung nicht möglich: %s", e)
                bestellbar = False
        return {"abo": abo, "bestellbar": bestellbar, "preise": preise, "rechnungen": self.rechnungen(kennung),
                "portal": z is not None, "ueberweisung": self.e["ueberweisung"], "zahlungsziel": self.e["zahlungsziel_tage"],
                "online": " oder ".join(ARTEN[a] for a in self.e["zahlungsarten"]),
                "beginn": k["frist"] if bestellbar and self._testende(k) else None}

    def fuer_betreiber(self, k: dict, z: dict | None) -> dict | None:
        """Kurzfassung und Auffälligkeiten für die Betreiber-Verwaltung, ohne Anfrage an Stripe."""
        if not z:
            return None
        laeuft, hinweise = z["abo_status"] in ABO_LAEUFT, []
        if laeuft and (z["abo_anzahl"] or 0) > 1:
            hinweise.append(f"{z['abo_anzahl']} laufende Abos – bitte in Stripe prüfen")
        if laeuft and k["status"] in (GEKUENDIGT, GELOESCHT) and not z["neu_bestellt"]:
            hinweise.append("Der Vertrag ist beendet, das Abo läuft noch – die Wartung beendet es")
        if laeuft and z["ende"] and z["ende"] != z["ende_gesetzt"]:
            hinweise.append(f"In Stripe zum {date.fromisoformat(self._tag(z['ende'])):%d.%m.%Y} beendet, hier aber nicht gekündigt")
        if laeuft and z["abo_tarif"] != k["tarif"]:
            hinweise.append("Der Tarif hier weicht vom bezahlten Abo ab")
        if z["abo_status"] == "paused":
            hinweise.append("Das Abo ist bei Stripe pausiert, der Zugang bleibt offen")
        if k["status"] == GELOESCHT:
            hinweise.append("Kundendaten und Rechnungen liegen noch bei Stripe – nach Ablauf der Aufbewahrungsfrist dort löschen")
        if not laeuft and z["abo_status"] and k["status"] in (AKTIV, UEBERFAELLIG):
            hinweise.append("Kein laufendes Abo")
        return {"laeuft": laeuft, "status": z["abo_status"], "art": z["art"], "bis": z["bis"], "hinweise": hinweise,
                "link": f"https://dashboard.stripe.com/{'' if getattr(self.stripe, 'echt', False) else 'test/'}customers/{z['stripe_kunde']}"}

    def pruefen(self) -> list[str]:
        """Einrichtung prüfen (nur lesend): Schlüssel, Preise, Steuersatz."""
        if g := self.gruende():
            raise ZahlungFehler("Noch nicht bereit:\n  - " + "\n  - ".join(g))
        zeilen = ["Echtbetrieb" if getattr(self.stripe, "echt", False) else "Testmodus"] + [f"{p['name']}: {p['preis']}" for p in self.preise()]
        if self.e["steuersatz"] != "ohne":
            s = self._ruf("GET", f"tax_rates/{self.e['steuersatz']}")
            if s.get("active") is not True:
                raise ZahlungFehler("Der Steuersatz ist bei Stripe nicht aktiv")
            zeilen.append(f"Steuersatz: {s.get('percentage')} % ({'im Preis enthalten' if s.get('inclusive') else 'zusätzlich'})")
        zeilen.append("Meldungen: " + (f"{WEBHOOK} ist gesetzt" if self.webhook_geheimnis.startswith("whsec_") else f"{WEBHOOK} FEHLT – Zahlungen "
                                       "kommen nur über die tägliche Wartung an"))
        return zeilen
