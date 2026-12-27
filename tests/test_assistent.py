"""P8b-06 (ADR-078): Einrichtungsassistent beim ersten Login – Reihenfolge, überspringbar, fortsetzbar, nur Inhaber, nur Mandanten."""
# ruff: noqa: F811 – Fixtures aus anderen Testmodulen werden importiert und als Parameter genutzt
from __future__ import annotations

import copy
import http.client
import json

import pytest

from tests.daten import BASIS
from tests.test_handy import Client, server, team  # noqa: F401 – Fixtures
from tests.test_kontomail import mserver, w  # noqa: F401 – Fixtures
from wmscout import assistent
from wmscout import firmeneinstellungen as fe

URL = "/api/einrichtung"
FIRMA = {"anschreiben.firma": "Firma A", "anschreiben.ansprechpartner": "Anna A", "anschreiben.telefon": "0711 123456"}
ORT = {"anschreiben.plz": "70173", "anschreiben.ort": "Stuttgart"}


@pytest.fixture
def k(mserver):
    return mserver.mandanten["firma-a"][0]


@pytest.fixture
def anna(mserver):
    return Client(mserver.server_address[1], host="a.test").anmelden("Anna")


def oeffne(c, pfad, modus="navigate", accept="*/*"):
    """Wie ein Browser, der die Seite öffnet: (Status, Ziel der Weiterleitung)"""
    v = http.client.HTTPConnection("127.0.0.1", c.port, timeout=30)
    v.request("GET", pfad, headers={"Host": c.host or f"127.0.0.1:{c.port}", "Cookie": c.cookie, "Accept": accept,
                                    **({"Sec-Fetch-Mode": modus} if modus else {})})
    r = v.getresponse()
    r.read()
    return r.status, r.getheader("Location")


def test_erster_login_bis_fertig(k, anna):
    assert oeffne(anna, "/") == (303, "/einrichtung?von=liste") and oeffne(anna, "/m") == (303, "/einrichtung?von=m")
    assert oeffne(anna, "/m", "cors") == oeffne(anna, "/m", None) == (200, None)                         # Service Worker legt /m ab: nie den Assistenten
    assert oeffne(anna, "/m", None, "text/html,*/*;q=0.8")[0] == 303 and oeffne(anna, "/m", "cors", "text/html")[0] == 200
    seite = anna("GET", "/einrichtung")[1]
    assert "Ihre Firma" in seite and "Ansprechpartner" in seite and "Marge" not in seite
    s, d, _ = anna("POST", "/api/einstellungen", {"werte": {**FIRMA, "anschreiben.telefon": ""}})
    assert s == 400 and d["felder"] == {"anschreiben.telefon": "Bitte ausfüllen"}
    assert anna("POST", "/api/einstellungen", {"werte": FIRMA})[0] == 200 and anna("POST", URL, {"schritt": 2, "stand": "offen"})[0] == 200
    assert "Ihr Standort" in anna("GET", "/einrichtung")[1] and oeffne(anna, "/")[0] == 303              # Browser geschlossen: hier geht es weiter
    assert anna("POST", "/api/einstellungen", {"werte": ORT})[0] == 200
    anna("POST", URL, {"schritt": 3, "stand": "offen"})
    k.cfg["postfach"]["adresse"] = "eingang@example.de"
    seite = anna("GET", "/einrichtung")[1]
    assert "Suchagent anlegen" in seite and seite.count("✓") == 3                                        # Firma, Standort, Team (Mia)
    assert "Mia" in anna("GET", "/einrichtung?schritt=4")[1]
    assert anna("POST", URL, {"schritt": 4, "stand": "fertig"})[0] == 200
    assert oeffne(anna, "/") == (200, None) and "einrichtung-offen" not in anna("GET", "/")[1] and anna("GET", "/api/ich")[1]["einrichtung"] is False
    anna("POST", URL, {"schritt": 2, "stand": "offen"})                                                  # später noch einmal nachgesehen
    assert oeffne(anna, "/") == (200, None) and assistent.lies(k.db.con)["stand"] == "fertig"
    assert ("Anna", "einrichtung:fertig") in [(a["nutzer"], a["objekt"]) for a in k.audit.liste()]


def test_spaeter_und_fortsetzen(k, anna):
    anna("POST", URL, {"schritt": 3, "stand": "spaeter"})
    assert oeffne(anna, "/") == (200, None) and 'href="/einrichtung">Einrichtung fortsetzen' in anna("GET", "/")[1]
    assert anna("GET", "/api/ich")[1]["einrichtung"] is True and "Inserate per Mail empfangen" in anna("GET", "/einrichtung")[1]
    anna("POST", URL, {"schritt": 4, "stand": "offen"})                                                  # noch einen Schritt weiter, dann weg
    assert oeffne(anna, "/") == (200, None) and "Ihr Team" in anna("GET", "/einrichtung")[1]
    assert anna("POST", URL, {"schritt": 3, "stand": "fertig"})[1] == {"ok": True, "schritt": 3, "stand": "fertig"}


def test_nur_inhaber_und_csrf(k, mserver, anna):
    mia = Client(mserver.server_address[1], host="a.test").anmelden("Mia")
    assert oeffne(mia, "/") == (200, None) and mia("GET", "/api/ich")[1]["einrichtung"] is False and "einrichtung-offen" not in mia("GET", "/")[1]
    assert mia("GET", "/einrichtung")[0] == mia("POST", URL, {"schritt": 1, "stand": "fertig"})[0] == 403
    assert Client(mserver.server_address[1], host="a.test")("POST", URL, {"stand": "fertig"})[0] == 401
    k.team.nutzer_anlegen("Stand", "sicher1234", "haendler", standort_id=k.haendler.standort_anlegen("S", "70173", "Stuttgart"))
    stand = Client(mserver.server_address[1], host="a.test").anmelden("Stand")
    assert stand("GET", "/einrichtung")[0] == stand("POST", URL, {"stand": "fertig"})[0] == 403 and oeffne(stand, "/m") == (303, "/haendler")
    anna.csrf = "falsch"
    assert anna("POST", URL, {"stand": "fertig"})[0] == 403 and assistent.lies(k.db.con) is None


@pytest.mark.parametrize("daten", [{}, {"stand": "x"}, {"schritt": 0, "stand": "offen"}, {"schritt": 5, "stand": "offen"}, {"schritt": True, "stand": "offen"},
                                   {"schritt": "2", "stand": "offen"}, {"schritt": 1.0, "stand": "offen"}, {"schritt": 1, "stand": ["offen"]}], ids=str)
def test_unbekannte_angaben(k, anna, daten):
    assert anna("POST", URL, daten)[0] == 400 and assistent.lies(k.db.con) is None


def test_vollstaendiger_mandant_wird_nicht_aufgehalten(k, anna):
    k.firma.speichere({**FIRMA, **ORT}, None)
    assert oeffne(anna, "/") == (200, None) and "einrichtung-offen" not in anna("GET", "/")[1]
    anna("POST", URL, {"schritt": 2, "stand": "offen"})                                                  # freiwillig geöffnet und verlassen (QA M1)
    k.team.nutzer_anlegen("Otto", "sicher1234", "inhaber")
    assert oeffne(anna, "/")[0] == oeffne(Client(anna.port, host="a.test").anmelden("Otto"), "/m")[0] == 200


def test_fehler_im_eingang_ist_keine_sackgasse(k, anna, monkeypatch):
    def kaputt(*a):
        raise OSError("Platte")
    monkeypatch.setattr("wmscout.web.api.postfach.suffix_lesen", kaputt)
    monkeypatch.setattr("wmscout.web.api.einrichtung.nicht_erkannte_mails", kaputt)
    for n in "1234":
        assert anna("GET", f"/einrichtung?schritt={n}")[0] == 200
    seite = anna("GET", "/einrichtung?schritt=3")[1]
    assert "noch nicht freigeschaltet" in seite and "config.yaml" not in seite


def test_team_zaehlt_nur_aktive(k):
    assert assistent.erledigt(k.cfg, None, [{"aktiv": 1}, {"aktiv": 0}])[3] is False
    assert assistent.erledigt(k.cfg, "a@b.de", [{"aktiv": 1}] * 2)[2:] == [True, True]


def test_eigener_betrieb_ohne_mandant(server, team, cfg):
    cfg["anschreiben"]["telefon"] = ""
    c = Client(server.server_address[1]).anmelden("Anna")
    assert oeffne(c, "/") == (200, None) and "einrichtung-offen" not in c("GET", "/")[1]
    assert c("GET", "/einrichtung?schritt=3")[0] == 200 and 'href="/einrichtung"' in c("GET", "/einstellungen")[1]


def test_eintrag_stoert_die_einstellungen_nicht(cfg, db, caplog):
    e = fe.Firmeneinstellungen(cfg, db, BASIS)
    vorher = copy.deepcopy(cfg)
    assistent.merke(db, 2, "offen", None)
    assert e.uebernehmen() is False and fe.Firmeneinstellungen(cfg, db, BASIS).uebersicht() and cfg == vorher and "passt nicht" not in caplog.text
    with pytest.raises(fe.EinstellungsFehler):
        e.speichere({"assistent": "x"}, None)
    for kaputt in ("{", "[]", json.dumps({"schritt": 9, "stand": "offen"}), json.dumps({"schritt": 1, "stand": []})):
        db.con.execute("UPDATE einstellungen SET wert=? WHERE schluessel='assistent'", (kaputt,))
        assert assistent.lies(db.con) is None
    db.con.commit()


def test_seite_gibt_eingaben_nicht_roh_aus(k, anna):
    k.firma.speichere({"anschreiben.firma": '"><script>alert(1)</script>'}, None)
    for n in "1234":
        assert "<script>alert(1)" not in anna("GET", f"/einrichtung?schritt={n}")[1]
