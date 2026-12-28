"""P8c-03/04 (ADR-083): Bezahlung über Stripe – Bestellung, Meldungen, Statuswechsel, Vertragsende, Rechnungen, Rechte.

GRENZE: Stripe ist nachgebildet (``tests/stripe_nachbau.py``), kein echter Testmodus.
"""
# ruff: noqa: F811 – Fixtures aus anderen Testmodulen werden importiert und als Parameter genutzt
from __future__ import annotations

import configparser
import http.client
import json
import logging
import sqlite3
from datetime import date, datetime, timedelta

import pytest

from tests.daten import BASIS
from tests.stripe_nachbau import BETRIEB, GEHEIMNIS, START, StripeNachbau, starte_http
from tests.test_betrieb import anmelden, app, grund, srv, starte, uhr  # noqa: F401 – Fixtures
from tests.test_cli import _scout
from tests.test_handy import Client
from tests.test_portal import rufe
from tests.test_registrierung import pcfg  # noqa: F401 – Fixture
from wmscout import mandanten, plattform
from wmscout import zahlung as zm
from wmscout.lebenszyklus import Lebenszyklus, LebenszyklusFehler
from wmscout.plattform import AKTIV, GEKUENDIGT, GESPERRT, TEST, UEBERFAELLIG, Plattform, StatusKonflikt
from wmscout.web.registrierung import erstelle_plattform
from wmscout.zahlung import SignaturFalsch, Voruebergehend, Zahlung, ZahlungFehler, einstellungen

ADRESSE = {"firma": "Firma A GmbH", "strasse": "Weg 1", "plz": "70173", "ort": "Stuttgart", "email": "rechnung@example.de"}
SEITE = "https://a.test/konto"


class Zeit:
    """Eine Uhr für Fristen (Tage) und Meldungen (Sekunden)."""
    def __init__(self):
        self.t = datetime(2027, 1, 10, 12).timestamp()

    def __call__(self):
        return self.t

    def heute(self):
        return date.fromtimestamp(self.t)

    def weiter(self, tage):
        self.t = (datetime.fromtimestamp(self.t) + timedelta(days=tage)).timestamp()


@pytest.fixture(autouse=True)
def kein_netz(monkeypatch):
    """Kein Test erreicht das echte Stripe, auch wenn eine Stelle den Nachbau vergisst."""
    monkeypatch.setattr(zm, "API", "http://127.0.0.1:9/v1/")
    monkeypatch.setattr(zm.Stripe.__init__, "__defaults__", ("http://127.0.0.1:9/v1/",))


@pytest.fixture
def zeit():
    return Zeit()


@pytest.fixture
def zcfg(grund, monkeypatch):
    grund["kunden"] = {"test_tage": 30, "zahlungsfrist_tage": 14, "kuendigungsfrist_tage": 14, "loeschen_nach_tagen": 30}
    grund["zahlung"] = {"aktiv": True, "preise": {"start": START, "betrieb": BETRIEB}, "steuersatz": "txr_19"}
    monkeypatch.setenv(zm.WEBHOOK, GEHEIMNIS)
    monkeypatch.setenv(zm.SCHLUESSEL, "sk_test_abc")
    return grund


@pytest.fixture
def stripe(zeit):
    return StripeNachbau(zeit)


@pytest.fixture
def z(zcfg, tmp_path, zeit, stripe):
    p = Plattform(zcfg, tmp_path)
    p.abgleich()
    return Zahlung(p, Lebenszyklus(p, zeit.heute), stripe, zeit)


def kunde(z, k="firma-a"):
    return z.plattform.kunde(k)


def setze(z, k="firma-a", **felder):
    with z.plattform.db(schreiben=True) as con:
        z.plattform.aendern(con, k, **felder)


def bestelle(z, art="online", tarif="start", k="firma-a"):
    return z.bestellen(k, tarif, art, ADRESSE, SEITE)


def abo_aktiv(z, stripe, k="firma-a"):
    bestelle(z, k=k)
    abo = stripe.bezahle(z.eintrag(k)["sitzung"])
    z.webhook(*stripe.meldung(abo))
    return abo


def protokoll(z, k="firma-a"):
    return [(p["wer"], p["aktion"]) for p in reversed(z.plattform.protokoll()) if (p["objekt"] or "").startswith(k)]


# ---------------------------------------------------------------- Bestellen
def test_bestellen_in_der_testzeit_zahlt_erst_danach(z, stripe, zeit):
    setze(z, **z.leben.beginn())
    assert bestelle(z).startswith("https://checkout.stripe.com/")
    d = stripe.rufe[-1][2]
    ende = int(datetime.combine(zeit.heute() + timedelta(days=31), datetime.min.time()).timestamp())
    assert d["mode"] == "subscription" and d["subscription_data[trial_end]"] == str(ende) and d["success_url"] == SEITE + "?zahlung=ok"
    assert (d["payment_method_types[0]"], d["payment_method_types[1]"], d["subscription_data[default_tax_rates][0]"]) == ("sepa_debit", "paypal", "txr_19")
    assert "payment_method_types[2]" not in d and kunde(z)["status"] == TEST                          # bestellt ist nicht bezahlt
    k = stripe.kunden[d["customer"]]
    assert k["name"] == "Firma A GmbH" and k["address[postal_code]"] == "70173" and k["metadata[kennung]"] == "firma-a"
    abo = stripe.bezahle(z.eintrag("firma-a")["sitzung"])
    assert z.webhook(*stripe.meldung({"customer": abo["customer"]}, "checkout.session.completed")) == "firma-a"
    k = kunde(z)
    assert (k["status"], k["frist"], k["tarif"]) == (AKTIV, None, "start") and protokoll(z) == [("Stripe", "zahlung_ok"), ("Stripe", "tarif_gesetzt")]
    e = z.fuer_kunden("firma-a")
    assert e["abo"]["status"] == "trialing" and e["bestellbar"] is False and e["preise"] == []


def test_kurz_vor_ende_der_testzeit_beginnt_das_abo_sofort(z, stripe, zeit):
    setze(z, status=TEST, frist=(zeit.heute() + timedelta(days=1)).isoformat())
    bestelle(z)
    assert "subscription_data[trial_end]" not in stripe.rufe[-1][2] and z.fuer_kunden("firma-a")["beginn"] is None


def test_ueberweisung_als_rechnung_mit_zahlungsziel(z, stripe):
    assert bestelle(z, "ueberweisung") is None
    d = next(d for m, p, d in stripe.rufe if (m, p) == ("POST", "subscriptions"))
    assert d["collection_method"] == "send_invoice" and d["days_until_due"] == "14" and d["payment_settings[payment_method_types][0]"] == "customer_balance"
    assert z.eintrag("firma-a")["art"] == "ueberweisung" and kunde(z)["status"] == AKTIV and kunde(z)["tarif"] == "start"


def test_nie_zwei_abos(z, stripe):
    bestelle(z)
    erste = z.eintrag("firma-a")["sitzung"]
    bestelle(z)
    zweite = z.eintrag("firma-a")["sitzung"]
    assert stripe.sitzungen[erste]["status"] == "expired" and stripe.sitzungen[zweite]["status"] == "open"
    stripe.bezahle(zweite)                                                                             # bezahlt, die Meldung ist noch unterwegs
    for art in ("online", "ueberweisung"):
        with pytest.raises(StatusKonflikt):
            bestelle(z, art)
    assert len(stripe.abos) == 1 and len(stripe.kunden) == 1 and kunde(z)["tarif"] == "start"


def test_bezahlt_genau_zwischen_abgleich_und_schliessen(z, stripe, monkeypatch):
    bestelle(z)
    echt = z._abgleich

    def zuerst(kennung):
        monkeypatch.setattr(z, "_abgleich", echt)
        erg = echt(kennung)
        stripe.bezahle(z.eintrag(kennung)["sitzung"])
        return erg
    monkeypatch.setattr(z, "_abgleich", zuerst)
    with pytest.raises(StatusKonflikt):
        bestelle(z)
    assert len(stripe.abos) == 1


def test_nach_beendetem_abo_wieder_bestellbar(z, stripe):
    abo = abo_aktiv(z, stripe)
    abo["status"] = "canceled"
    z.webhook(*stripe.meldung(abo, "customer.subscription.deleted"))
    assert "Kein laufendes Abo" in z.fuer_betreiber(kunde(z), z.eintrag("firma-a"))["hinweise"] and kunde(z)["status"] == AKTIV
    assert bestelle(z, tarif="betrieb") and stripe.bezahle(z.eintrag("firma-a")["sitzung"])
    z.abgleich("firma-a")
    assert kunde(z)["tarif"] == "betrieb" and z.eintrag("firma-a")["abo_status"] == "active"


@pytest.mark.parametrize("felder, ok", [
    ({"status": AKTIV}, True), ({"status": UEBERFAELLIG}, True), ({"status": AKTIV, "ende_am": "2027-03-01", "ende_von": "Kunde"}, False),
    ({"status": GESPERRT}, False), ({"status": GESPERRT, "sperrgrund": "zahlung"}, True), ({"status": GEKUENDIGT}, True),
    ({"status": GEKUENDIGT, "ende_von": "Kunde"}, True), ({"status": GEKUENDIGT, "ende_von": "Betreiber"}, False)])
def test_wer_bestellen_darf(z, stripe, felder, ok):
    setze(z, **felder)
    assert z.fuer_kunden("firma-a")["bestellbar"] is ok
    if ok:
        assert bestelle(z)
    else:
        with pytest.raises(StatusKonflikt):
            bestelle(z)
        assert not stripe.sitzungen and not stripe.abos


@pytest.mark.parametrize("tarif, art, adresse", [
    ("gibtsnicht", "online", {}), (["start"], "online", {}), ("start", "klarna", {}), ("start", None, {}), ("start", "online", {"plz": "123"}),
    ("start", "online", {"firma": "  "}), ("start", "online", {"email": "ohne"}), ("start", "online", {"ort": 5}), ("start", "online", {"ort": "x" * 101}),
    ("start", "online", {"strasse": "Weg\u202e 1"})])
def test_falsche_angaben(z, stripe, tarif, art, adresse):
    with pytest.raises(ZahlungFehler):
        z.bestellen("firma-a", tarif, art, {**ADRESSE, **adresse}, SEITE)
    assert stripe.rufe == []


# ---------------------------------------------------------------- Meldungen
def test_nur_echte_frische_meldungen(z, stripe, zeit):
    abo = abo_aktiv(z, stripe)
    abo["status"] = "past_due"
    roh, kopf = stripe.meldung(abo)
    for r, k in ((roh + b" ", kopf), (roh, ""), (roh, "t=,v1="), (roh, kopf.replace("v1=", "v0=")), (roh, "v1=" + kopf.split("v1=")[1]), (roh, "t=ä,v1=ä"),
                 stripe.meldung(abo, geheimnis="falsch"), stripe.meldung(abo, zeit=zeit() - 301), stripe.meldung(abo, zeit=zeit() + 301)):
        with pytest.raises(SignaturFalsch):
            z.webhook(r, k)
    assert kunde(z)["status"] == AKTIV
    assert z.webhook(*stripe.meldung(abo, echt=True)) is None and kunde(z)["status"] == AKTIV           # Echtbetrieb und Testmodus getrennt
    assert z.webhook(roh, kopf) == "firma-a" and kunde(z)["status"] == UEBERFAELLIG
    z.webhook_geheimnis = ""
    with pytest.raises(SignaturFalsch):
        z.webhook(*stripe.meldung(abo, geheimnis=""))                                                  # ohne Geheimnis nie offen


def test_doppelt_und_vertauscht(z, stripe):
    """Es zählt der Stand bei Stripe, nicht der Inhalt der Meldung."""
    abo = abo_aktiv(z, stripe)
    alt = stripe.meldung({**abo, "status": "past_due"}, "invoice.payment_failed")
    n = len(protokoll(z))
    for _ in range(3):
        z.webhook(*alt)
    z.webhook(*stripe.meldung({**abo, "status": "canceled"}, "customer.subscription.deleted"))
    assert kunde(z)["status"] == AKTIV and len(protokoll(z)) == n
    assert z.webhook(*stripe.meldung({"customer": "cus_fremd"})) is None and z.webhook(*stripe.meldung({}, "payout.paid")) is None
    assert z.webhook(*stripe.meldung(None)) is None and z.webhook(*stripe.meldung({"customer": {"id": abo["customer"]}})) == "firma-a"


def test_zahlungsverzug_sperre_und_zahlung(z, stripe, zeit):
    abo = abo_aktiv(z, stripe)
    abo["status"] = "past_due"
    z.webhook(*stripe.meldung(abo))
    assert (kunde(z)["status"], kunde(z)["frist"]) == (UEBERFAELLIG, "2027-01-24")
    zeit.weiter(3)
    z.webhook(*stripe.meldung(abo, "invoice.payment_failed"))
    assert kunde(z)["frist"] == "2027-01-24"                                                           # weitere Fehlversuche verlängern nichts
    zeit.weiter(12)
    assert z.wartung()["gewechselt"] == [("firma-a", UEBERFAELLIG, GESPERRT)] and kunde(z)["sperrgrund"] == "zahlung"
    abo["status"] = "active"
    z.webhook(*stripe.meldung(abo, "invoice.paid"))
    assert (kunde(z)["status"], kunde(z)["sperrgrund"]) == (AKTIV, None) and kunde(z, "firma-b")["status"] == AKTIV


def test_entscheidung_des_betreibers_bleibt(z, stripe):
    abo = abo_aktiv(z, stripe)
    abo["status"] = "past_due"
    z.abgleich("firma-a")
    z.leben.aktion("firma-a", "aktivieren", "Chef")                                                    # „Zahlung ist da“
    z.abgleich("firma-a")
    assert kunde(z)["status"] == AKTIV
    z.leben.aktion("firma-a", "sperren", "Chef")
    abo["status"] = "active"
    z.abgleich("firma-a")
    assert kunde(z)["status"] == GESPERRT and kunde(z)["sperrgrund"] is None
    z.leben.tarif_setzen("firma-a", "betrieb", "Chef")
    z.abgleich("firma-a")
    assert kunde(z)["tarif"] == "betrieb" and "Tarif" in " ".join(z.fuer_betreiber(kunde(z), z.eintrag("firma-a"))["hinweise"])


def test_wartung_holt_verlorene_zahlung_nach(z, stripe, zeit):
    """Bezahlt, aber keine Meldung kam an: Der Kunde wird nicht nach der Testzeit beendet."""
    setze(z, **z.leben.beginn())
    bestelle(z)
    stripe.bezahle(z.eintrag("firma-a")["sitzung"])
    zeit.weiter(31)
    assert z.wartung() == {"gewechselt": [], "loeschen": [], "fehler": []} and kunde(z)["status"] == AKTIV


def test_aelterer_stand_ueberschreibt_keinen_neueren(z, stripe):
    abo = abo_aktiv(z, stripe)
    z._merke("firma-a", stand=z.uhr() + 5)
    z._uebernehmen("firma-a", {**abo, "status": "past_due"}, 1, z.uhr())
    assert z.eintrag("firma-a")["abo_status"] == "active" and kunde(z)["status"] == AKTIV


def test_stoerung_bei_stripe(z, stripe):
    abo = abo_aktiv(z, stripe)
    stripe.stoerung = Voruebergehend("nicht erreichbar")
    with pytest.raises(Voruebergehend):
        z.webhook(*stripe.meldung(abo))
    assert z.wartung()["fehler"] == ["firma-a"] and kunde(z)["status"] == AKTIV
    z.stripe = None
    assert z.wartung()["fehler"] == ["firma-a"]                                                        # fehlender Schlüssel fällt auf


# ---------------------------------------------------------------- Vertragsende
def test_kuendigung_beendet_das_abo_und_ruecknahme_setzt_es_fort(z, stripe, zeit):
    abo = abo_aktiv(z, stripe)
    z.leben.kuendigen("firma-a", "Kunde", "2027-02-10")
    z.nachziehen("firma-a").join(5)
    assert abo["cancel_at"] == int(datetime(2027, 2, 11).timestamp())
    z.leben.kuendigung_zuruecknehmen("firma-a", "Kunde")
    z.nachziehen("firma-a").join(5)
    assert abo["cancel_at"] is None and abo["status"] == "active"
    z.leben.kuendigen("firma-a", "Kunde", "2027-02-10")                                                # ohne Verbindung: die Wartung holt es nach
    zeit.weiter(40)
    erg = z.wartung()
    assert erg["gewechselt"] == [("firma-a", AKTIV, GEKUENDIGT)] and abo["status"] == "canceled" and z.eintrag("firma-a")["abo_status"] == "canceled"


def test_kuendigung_direkt_bei_stripe_bleibt_und_faellt_auf(z, stripe):
    abo = abo_aktiv(z, stripe)
    abo["cancel_at"] = int(datetime(2027, 2, 1).timestamp())
    z.webhook(*stripe.meldung(abo))
    assert abo["cancel_at"] and "In Stripe zum 01.02.2027 beendet" in " ".join(z.fuer_betreiber(kunde(z), z.eintrag("firma-a"))["hinweise"])


def test_wiederaufnahme_nach_testzeit_nur_durch_neue_bestellung(z, stripe, zeit):
    setze(z, **z.leben.beginn())
    zeit.weiter(31)
    z.wartung()
    assert kunde(z)["status"] == GEKUENDIGT
    bestelle(z)
    z.abgleich("firma-a")
    assert kunde(z)["status"] == GEKUENDIGT
    z.webhook(*stripe.meldung(stripe.bezahle(z.eintrag("firma-a")["sitzung"])))
    k = kunde(z)
    assert (k["status"], k["ende_am"], k["frist"]) == (AKTIV, None, None) and z.eintrag("firma-a")["neu_bestellt"] == 0


def test_loeschen_erst_nach_ende_des_abos(z, stripe, zeit):
    abo_aktiv(z, stripe)
    z.leben.kuendigen("firma-a", "Chef", sofort=True)
    zeit.weiter(1)
    z.leben.wartung()                                                                                  # ohne Abgleich mit Stripe
    zeit.weiter(31)
    with pytest.raises(LebenszyklusFehler, match="Stripe"):
        z.leben.loeschen("firma-a", "Chef")
    assert z.wartung()["loeschen"] == ["firma-a"]
    z.leben.loeschen("firma-a", "Chef")
    stripe.stoerung = Voruebergehend("x")
    assert z.wartung()["fehler"] == []                                                                 # gelöschte Kunden werden nicht mehr abgefragt


def test_mehrere_laufende_abos_fallen_auf(z, stripe):
    abo = abo_aktiv(z, stripe)
    zweites = stripe.abo(abo["customer"], BETRIEB)
    z.abgleich("firma-a")
    assert z.eintrag("firma-a")["stripe_abo"] == abo["id"] and "2 laufende Abos" in z.fuer_betreiber(kunde(z), z.eintrag("firma-a"))["hinweise"][0]
    z.leben.kuendigen("firma-a", "Chef", sofort=True)
    z.abgleich("firma-a")
    assert abo["cancel_at"] and zweites["cancel_at"]


# ---------------------------------------------------------------- Befunde der QA: bezahlt heißt aktiv
def test_bezahlt_erst_nach_ablauf_der_testzeit(z, stripe, zeit):
    setze(z, status=TEST, frist=zeit.heute().isoformat())
    bestelle(z)
    zeit.weiter(1)
    assert z.wartung()["gewechselt"] == [("firma-a", TEST, GEKUENDIGT)]
    abo = stripe.bezahle(z.eintrag("firma-a")["sitzung"])
    z.webhook(*stripe.meldung(abo))
    assert kunde(z)["status"] == AKTIV and kunde(z)["ende_am"] is None and abo["status"] == "active"
    z.wartung()
    assert abo["status"] == "active" and z.eintrag("firma-a")["sitzung"] is None


@pytest.mark.parametrize("status", [TEST, UEBERFAELLIG])
def test_ausfall_in_der_wartung_laesst_keine_frist_ablaufen(z, stripe, zeit, status):
    setze(z, status=status, frist=zeit.heute().isoformat())
    setze(z, "firma-b", status=status, frist=zeit.heute().isoformat())
    bestelle(z)
    abo = stripe.bezahle(z.eintrag("firma-a")["sitzung"])                                              # die Meldung ging verloren
    zeit.weiter(1)
    stripe.stoerung = Voruebergehend("weg")
    erg = z.wartung()
    assert erg["fehler"] == ["firma-a"] and kunde(z)["status"] == status and [w[0] for w in erg["gewechselt"]] == ["firma-b"]
    stripe.stoerung = None
    z.wartung()
    assert kunde(z)["status"] == AKTIV and abo["status"] == "active"


def test_sperre_in_der_testzeit_und_zahlung(z, stripe, zeit):
    setze(z, **z.leben.beginn())
    bestelle(z)
    z.leben.aktion("firma-a", "sperren", "Chef")
    abo = stripe.bezahle(z.eintrag("firma-a")["sitzung"])
    z.webhook(*stripe.meldung(abo))
    assert kunde(z)["status"] == GESPERRT
    assert z.leben.aktion("firma-a", "entsperren", "Chef") == TEST
    zeit.weiter(40)
    z.wartung()
    assert kunde(z)["status"] == AKTIV and abo["status"] == "trialing"


@pytest.mark.parametrize("kaputt", [{"status": None}, {"items": [1]}, {"items": {"data": "x"}}, "ohne status", "ohne id"])
def test_unerwartete_antwort_haelt_andere_kunden_nicht_auf(z, stripe, zeit, kaputt):
    abo = abo_aktiv(z, stripe)
    setze(z, "firma-b", status=UEBERFAELLIG, frist="2027-01-01")
    if isinstance(kaputt, str):
        del abo[kaputt.split()[1]]
    else:
        abo.update(kaputt)
    erg = z.wartung()
    assert ("firma-b", UEBERFAELLIG, GESPERRT) in erg["gewechselt"] and kunde(z)["status"] == AKTIV
    assert erg["fehler"] == ["firma-a"] and z.eintrag("firma-a")["abo_status"] == "active"


def test_ueberweisung_nicht_mit_offener_rechnung(z, stripe):
    abo = abo_aktiv(z, stripe)
    abo["status"] = "canceled"
    r = stripe.rechnung(abo["customer"])
    z.abgleich("firma-a")
    setze(z, status=GESPERRT, sperrgrund="zahlung")
    with pytest.raises(ZahlungFehler, match="offene Rechnung"):
        bestelle(z, "ueberweisung")
    assert kunde(z)["status"] == GESPERRT and len(stripe.abos) == 1
    r["status"] = "paid"
    bestelle(z, "ueberweisung")
    assert kunde(z)["status"] == AKTIV


def test_zwei_prozesse_gleichzeitig(z, stripe, zeit):
    """Prozess B liest den Vertrag, kurz bevor Prozess A die Zahlung einträgt – das bezahlte Abo darf nicht enden."""
    setze(z, status=TEST, frist=zeit.heute().isoformat())
    bestelle(z)
    zeit.weiter(1)
    z.wartung()
    abo = stripe.bezahle(z.eintrag("firma-a")["sitzung"])
    b = Zahlung(z.plattform, z.leben, stripe, zeit)
    echt = b._uebernehmen
    b._uebernehmen = lambda *a: (echt(*a), z.abgleich("firma-a"))
    b.abgleich("firma-a")
    assert kunde(z)["status"] == AKTIV and abo["status"] == "active"
    b._uebernehmen = lambda *a: z.abgleich("firma-a")                                                  # B selbst trägt nichts ein
    b.abgleich("firma-a")
    assert abo["status"] == "active"


def test_zahlung_waehrend_die_kuendigung_uebertragen_wird(z, stripe, zeit):
    abo = abo_aktiv(z, stripe)
    abo["status"] = "past_due"
    z.abgleich("firma-a")
    z.leben.kuendigen("firma-a", "Kunde", "2027-03-10")
    echt = z.stripe

    def zahlt_dazwischen(methode, pfad, *a):
        if methode == "POST" and pfad.startswith("subscriptions/"):
            abo["status"] = "active"
        return echt(methode, pfad, *a)
    z.stripe = zahlt_dazwischen
    z.abgleich("firma-a")
    z.stripe = echt
    z.abgleich("firma-a")
    assert kunde(z)["status"] == AKTIV and abo["cancel_at"]


def test_abgeschaltet_bucht_nach_vertragsende_nicht_weiter_ab(z, stripe, zeit):
    abo = abo_aktiv(z, stripe)
    z.e["aktiv"] = False
    with pytest.raises(ZahlungFehler):
        bestelle(z)
    assert z.fuer_kunden("firma-a")["abo"] and z.fuer_kunden("firma-a")["bestellbar"] is False
    z.leben.kuendigen("firma-a", "Kunde", "2027-02-10")
    zeit.weiter(40)
    assert z.wartung()["fehler"] == [] and abo["status"] == "canceled"


def test_loeschen_schliesst_die_bezahlseite(z, stripe, zeit):
    setze(z, status=TEST, frist=zeit.heute().isoformat())
    bestelle(z)
    s = stripe.sitzungen[z.eintrag("firma-a")["sitzung"]]
    zeit.weiter(1)
    z.leben.wartung()
    zeit.weiter(31)
    with pytest.raises(LebenszyklusFehler, match="Bezahlseite"):
        z.leben.loeschen("firma-a", "Chef")
    z.wartung()
    assert s["status"] == "expired"
    z.leben.loeschen("firma-a", "Chef")
    assert "liegen noch bei Stripe" in z.fuer_betreiber(kunde(z), z.eintrag("firma-a"))["hinweise"][0]


def test_kuendigung_hebt_eine_offene_bestellung_auf(z, stripe, zeit):
    bestelle(z)
    s = stripe.sitzungen[z.eintrag("firma-a")["sitzung"]]
    z.leben.kuendigen("firma-a", "Chef", sofort=True)
    z.abgleich("firma-a")
    assert s["status"] == "expired" and z.eintrag("firma-a")["neu_bestellt"] == 0


def test_neues_spaeteres_vertragsende(z, stripe):
    abo = abo_aktiv(z, stripe)
    z.leben.kuendigen("firma-a", "Kunde", "2027-02-10")
    z.abgleich("firma-a")
    z.leben.kuendigung_zuruecknehmen("firma-a", "Kunde")
    z.leben.kuendigen("firma-a", "Kunde", "2027-05-10")
    z.abgleich("firma-a")
    assert abo["cancel_at"] == int(datetime(2027, 5, 11).timestamp())


def test_langer_ausfall_bricht_ab(z, stripe):
    kennungen = ["firma-a", "firma-b"] * 4
    for k in ("firma-a", "firma-b"):
        abo_aktiv(z, stripe, k)
    stripe.stoerung, n = Voruebergehend("weg"), len(stripe.rufe)
    assert len(z._alle_abgleichen(kennungen)) == 8 and len(stripe.rufe) - n == 3


def test_wiederholte_bestellung_ist_einmalig(z, stripe):
    """Die erste Anfrage lief ab, bei Stripe entsteht das Abo trotzdem und fehlt noch in der Liste."""
    bestelle(z, "ueberweisung")
    abo = stripe.abos.popitem()[1]
    setze(z, status=AKTIV)
    z._merke("firma-a", abo_status=None, stripe_abo=None)
    bestelle(z, "ueberweisung")
    assert stripe.abos == {} and len(stripe.einmalig) == 2 and abo["status"] == "active"


@pytest.mark.parametrize("status, kundenstatus, tarif", [
    ("incomplete", TEST, None), ("past_due", UEBERFAELLIG, "start"), ("unpaid", UEBERFAELLIG, "start"), ("paused", TEST, None)])
def test_erster_status_ist_nicht_gut(z, stripe, status, kundenstatus, tarif):
    setze(z, **{**z.leben.beginn(), "tarif": None})
    bestelle(z)
    stripe.bezahle(z.eintrag("firma-a")["sitzung"])["status"] = status
    z.abgleich("firma-a")
    assert (kunde(z)["status"], kunde(z)["tarif"]) == (kundenstatus, tarif)
    assert (status == "paused") == any("pausiert" in h for h in z.fuer_betreiber(kunde(z), z.eintrag("firma-a"))["hinweise"])


def test_archivierter_preis_verdeckt_die_rechnungen_nicht(z, stripe):
    abo = abo_aktiv(z, stripe)
    abo["status"] = "canceled"
    stripe.rechnung(abo["customer"], "paid")
    z.abgleich("firma-a")
    stripe.preise[START]["active"] = False
    e = z.fuer_kunden("firma-a")
    assert e["bestellbar"] is False and len(e["rechnungen"]) == 1


# ---------------------------------------------------------------- Rechnungen und Portal
def test_rechnungen(z, stripe, zeit):
    abo = abo_aktiv(z, stripe)
    stripe.rechnung(abo["customer"], "paid")
    stripe.rechnung(abo["customer"], hosted_invoice_url="https://boese.example/", invoice_pdf="javascript:alert(1)//.stripe.com")
    stripe.rechnung(abo["customer"], due_date=int(zeit()) - 86400, total=123456789)
    for r in ("draft", "void"):
        stripe.rechnung(abo["customer"], r)
    stripe.rechnung(abo["customer"], "paid", total=0)
    stripe.rechnung("cus_fremd", "paid")
    r = z.rechnungen("firma-a")
    assert [x["status"] for x in r] == ["bezahlt", "offen", "überfällig"] and r[0]["betrag"] == "117,81 €" and r[2]["betrag"] == "1.234.567,89 €"
    assert r[0]["seite"].startswith("https://invoice.stripe.com/") and r[1]["seite"] is None and r[1]["pdf"] is None and r[1]["faellig"] == "2027-01-24"
    assert z.rechnungen("firma-b") == [] and z.portal("firma-a", SEITE).startswith("https://billing.stripe.com/")
    with pytest.raises(ZahlungFehler):
        z.portal("firma-b", SEITE)


def test_preise_kommen_von_stripe(z, stripe):
    assert [p["preis"] for p in z.preise()] == ["99,00 € je Monat zzgl. USt", "1.234,50 € je Monat zzgl. USt"]
    n = len(stripe.rufe)
    z.preise()
    assert len(stripe.rufe) == n                                                                       # eine Stunde gemerkt
    z._preise = (0.0, [])
    stripe.preise[START]["active"] = False
    with pytest.raises(ZahlungFehler):
        z.preise()


# ---------------------------------------------------------------- Schnittstelle über HTTP
def test_http_anmeldung_kodierung_und_fehler_ohne_angaben_im_log(stripe, caplog):
    s = starte_http(stripe)
    try:
        ruf = zm.Stripe("sk_test_geheim", f"http://127.0.0.1:{s.server_address[1]}/v1/")
        d = ruf("POST", "customers", {"name": "Müller & Söhne", "address": {"city": "Köln"}, "preferred_locales": ["de"], "leer": None})
        assert stripe.kunden[d["id"]] == {"id": d["id"], "name": "Müller & Söhne", "address[city]": "Köln", "preferred_locales[0]": "de"}
        assert s.koepfe[0]["Authorization"].startswith("Basic ") and s.koepfe[0]["Stripe-Version"] == zm.VERSION and ruf.echt is False
        abo = stripe.abo(d["id"], START)
        ruf("POST", f"subscriptions/{abo['id']}", {"cancel_at": ""})                                   # leerer Wert muss ankommen
        assert abo["cancel_at"] is None and ruf("GET", "subscriptions", {"customer": d["id"]})["data"][0]["id"] == abo["id"]
        stripe.stoerung = Voruebergehend("x", 402, "card_declined")
        with caplog.at_level(logging.INFO), pytest.raises(Voruebergehend) as e:
            ruf("POST", f"customers/{d['id']}", {"name": "x"})
        assert (e.value.status, e.value.code) == (402, "card_declined")
    finally:
        s.shutdown()
        s.server_close()
    with pytest.raises(Voruebergehend):
        ruf("GET", "prices/x")
    assert "card_declined" in caplog.text and not any(t in caplog.text + str(e.value) for t in ("eva@", "geheim", d["id"]))


def test_webhook_am_oeffentlichen_dienst(zcfg, z, stripe, tmp_path, zeit):
    dienst = starte(erstelle_plattform(zcfg, tmp_path, port=0, uhr=zeit))
    dienst.kontext.zahlung = z

    def sende(roh, kopf, host="scout.example.de"):
        c = http.client.HTTPConnection("127.0.0.1", dienst.server_address[1], timeout=10)
        c.request("POST", "/api/stripe", roh, {"Host": host, "Content-Type": "application/json; charset=utf-8", "Stripe-Signature": kopf})
        r = c.getresponse()
        return r.status, r.read().decode()
    try:
        bestelle(z)
        abo = stripe.bezahle(z.eintrag("firma-a")["sitzung"])
        roh, kopf = stripe.meldung(abo)
        assert sende(roh, "t=1,v1=00") == (400, '{"fehler": "ungültige Signatur"}') and sende(roh, kopf, "a.test")[0] == 403
        assert sende(b"", kopf)[0] == 400 and sende(b"x" * 512_001, kopf)[0] == 413 and z.eintrag("firma-a")["abo_status"] is None
        assert sende(roh, kopf)[0] == 200 and z.eintrag("firma-a")["abo_status"] == "active"
        stripe.stoerung = Voruebergehend("weg")
        assert sende(*stripe.meldung(abo))[0] == 503                                                   # Stripe versucht es erneut
        assert rufe(dienst, "GET", "/api/stripe")[0] in (403, 404)
    finally:
        dienst.shutdown()
        dienst.server_close()


# ---------------------------------------------------------------- App, Betreiber-Verwaltung, Kommandozeile
def test_app_nur_inhaber_auch_bei_sperre(zcfg, z, app, stripe):
    konto = app.mandanten["firma-a"][0].konto
    assert konto.zahlung is not None
    konto.zahlung = app.mandanten["firma-b"][0].konto.zahlung = z
    port = app.server_address[1]
    anna, mia = Client(port, "a.test").anmelden("Geheimname Anna"), Client(port, "a.test").anmelden("Mia")
    bert = Client(port, "b.test").anmelden("Bert")
    b = {"tarif": "start", "art": "online", "adresse": ADRESSE, "bestaetigt": True}
    for pfad in ("bestellen", "portal", "pruefen"):
        assert mia("POST", f"/api/konto/zahlung/{pfad}", b)[0] == 403
    assert mia("GET", "/api/konto/zahlung")[0] == 403 and Client(port, "a.test")("GET", "/api/konto/zahlung")[0] == 401 and stripe.rufe == []
    s, html, _ = anna("GET", "/konto")
    assert s == 200 and 'id="zahlung"' in html and "Zahlungspflichtig bestellen" in html
    assert anna("GET", "/api/konto/zahlung")[1]["preise"][0]["preis"] == "99,00 € je Monat zzgl. USt"
    assert anna("POST", "/api/konto/zahlung/bestellen", {**b, "bestaetigt": False})[0] == 400
    z.leben.aktion("firma-a", "ueberfaellig", "Chef")
    setze(z, status=GESPERRT, sperrgrund="zahlung")
    s, d, _ = anna("POST", "/api/konto/zahlung/bestellen", b)
    assert s == 200 and d["weiter"].startswith("https://checkout.stripe.com/") and stripe.rufe[-1][2]["success_url"] == SEITE + "?zahlung=ok"
    stripe.bezahle(z.eintrag("firma-a")["sitzung"])
    assert anna("POST", "/api/konto/zahlung/pruefen", {})[0] == 200 and kunde(z)["status"] == AKTIV
    assert anna("POST", "/api/konto/zahlung/bestellen", b)[0] == 409 and anna("POST", "/api/konto/zahlung/gibtsnicht", {})[0] == 404
    assert anna("POST", "/api/konto/zahlung/portal", {})[1]["weiter"].startswith("https://billing.stripe.com/")
    stripe.stoerung = Voruebergehend("Der Zahlungsanbieter ist zurzeit nicht erreichbar")
    assert anna("GET", "/api/konto/zahlung")[0] == 503 and anna("GET", "/konto")[0] == 200              # die Seite selbst hängt nicht an Stripe
    assert anna("POST", "/api/konto/zahlung/portal", {}, token=False)[0] == 403
    assert bert("GET", "/api/konto/zahlung")[0] == 200 and kunde(z, "firma-b")["tarif"] is None


def test_ausgeschaltet_bleibt_alles_beim_alten(app):
    anna = Client(app.server_address[1], "a.test").anmelden("Geheimname Anna")
    assert app.mandanten["firma-a"][0].konto.zahlung is None
    assert 'id="zahlung"' not in anna("GET", "/konto")[1] and anna("GET", "/api/konto/zahlung")[0] == anna("POST", "/api/konto/zahlung/bestellen", {})[0] == 404


def test_betreiber_verwaltung(zcfg, z, srv, stripe):
    srv.kontext.zahlung = z
    z.leben = srv.kontext.leben
    abo = abo_aktiv(z, stripe)
    stripe.abo(abo["customer"], START)
    z.abgleich("firma-a")
    k = anmelden(srv)
    html = rufe(srv, "GET", "/betrieb", kopf=k)[1]
    assert "Abo: läuft" in html and "2 laufende Abos" in html and "https://dashboard.stripe.com/test/customers/cus_" in html and "rechnung@" not in html
    assert rufe(srv, "POST", "/api/wartung", {}, kopf=k)[1]["ok"] is True


def test_kommandozeile(cfg, tmp_path, monkeypatch):
    monkeypatch.delenv(zm.SCHLUESSEL, raising=False)
    cfg["mandanten"] = {"ordner": str(tmp_path / "mandanten")}
    mandanten.anlegen(cfg, tmp_path, "firma-a", "Firma A", "https://a.test")
    Plattform(cfg, tmp_path).abgleich()
    r = _scout(cfg, tmp_path, "zahlung", "pruefen")
    assert r.returncode == 1 and "steuersatz fehlt" in r.stderr and zm.SCHLUESSEL in r.stderr
    assert "nicht mit Stripe verknüpft" in _scout(cfg, tmp_path, "zahlung", "abgleich", "firma-a").stdout
    assert _scout(cfg, tmp_path, "zahlung", "trennen", "firma-a").returncode == 1
    r = _scout(cfg, tmp_path, "zahlung", "trennen", "firma-a", "--bestaetigt")
    assert r.returncode == 1 and "keine Verknüpfung" in r.stderr


def test_trennen(z, stripe):
    bestelle(z)
    z.trennen("firma-a", "Chef")
    assert z.eintrag("firma-a") is None and protokoll(z)[-1] == ("Chef", "stripe_getrennt")


# ---------------------------------------------------------------- Konfiguration, Schema, Dienste
@pytest.mark.parametrize("falsch", [
    {"preise": {"gibtsnicht": "price_1"}}, {"preise": {"start": "prod_1"}}, {"preise": {"start": "price_1", "betrieb": "price_1"}}, {"preise": ["x"]},
    {"zahlungsarten": ["klarna"]}, {"zahlungsarten": "paypal"}, {"steuersatz": "19"}, {"zahlungsziel_tage": 0}, {"zahlungsziel_tage": True},
    {"aktiv": "ja"}, {"portal_konfiguration": "x"}, {"schluessel": "sk_live_x"}, []])
def test_falsche_konfiguration(zcfg, falsch):
    zcfg["zahlung"] = {**zcfg["zahlung"], **falsch} if isinstance(falsch, dict) else ["x"]
    with pytest.raises(ZahlungFehler):
        einstellungen(zcfg)


def test_ohne_schluessel_nicht_bereit(zcfg, tmp_path, monkeypatch):
    for w, ok in (("sk_test_abc", True), ("rk_live_abc", True), ("pk_live_abc", False), ("", False)):
        monkeypatch.setenv(zm.SCHLUESSEL, w)
        z = Zahlung(Plattform(zcfg, tmp_path))
        assert z.bereit is ok and (not ok or z.stripe.echt is ("live" in w))


def test_pruefen(z, stripe):
    t = "\n".join(z.pruefen())
    assert "Testmodus" in t and "99,00 € je Monat" in t and "19.0 % (zusätzlich)" in t and all(m == "GET" for m, _, _ in stripe.rufe)


def test_migration_v4_auf_v5(grund, tmp_path, monkeypatch):
    p = Plattform(grund, tmp_path)
    with monkeypatch.context() as m:
        m.setattr(plattform, "SCHEMA", 4)
        p.abgleich()
        p.status_setzen("firma-b", GESPERRT)
    assert p.kunde("firma-b")["status"] == GESPERRT and p.kunde("firma-b")["sperrgrund"] is None
    with p.db() as con:
        assert con.execute("PRAGMA user_version").fetchone()[0] == 5 and con.execute("SELECT COUNT(*) FROM zahlungen").fetchone()[0] == 0
    sicherung = list((p.wurzel / plattform.SICHERUNGEN).glob("*vor-v5*"))
    assert len(sicherung) == 1
    con = sqlite3.connect(sicherung[0])
    assert con.execute("SELECT COUNT(*) FROM kunden").fetchone()[0] == 2
    con.close()


def test_auslieferung_ohne_geheimnisse():
    ordner = BASIS / "betrieb"
    d = configparser.RawConfigParser(strict=False)
    d.optionxform = str
    d.read(ordner / "systemd" / "wohnmobil-scout-wartung.service", encoding="utf-8")
    assert "umgebung" in d["Service"]["EnvironmentFile"]
    text = (ordner / "umgebung.beispiel").read_text(encoding="utf-8")
    assert f"\n{zm.SCHLUESSEL}=\n" in text and text.rstrip().endswith(f"{zm.WEBHOOK}=")
    assert json.dumps(einstellungen({})["preise"]) == "{}" and einstellungen({})["aktiv"] is False
