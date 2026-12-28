"""Phase 8d (ADR-081): Zwei-Faktor-Anmeldung – Codes nach RFC 6238, Notfallcodes, Anmeldung, Bremse, kein Weg daran vorbei.

GRENZE: Eine echte Authenticator-App ist nicht beteiligt; die Codes rechnet der Test nach dem Standard selbst.
"""
# ruff: noqa: F811 – Fixtures aus anderen Testmodulen werden importiert und als Parameter genutzt
from __future__ import annotations

import base64
import http.client
import json
import sqlite3
import threading
import zipfile

import pytest

from tests.test_betrieb import app, grund  # noqa: F401 – Fixtures
from tests.test_cli import _scout
from tests.test_handy import Client
from tests.test_registrierung import pcfg  # noqa: F401 – Fixture
from wmscout import export, migrationen, zwei_faktor
from wmscout.datenbank import Datenbank
from wmscout.team import TeamSpeicher
from wmscout.web import api

ANNA = "Geheimname Anna"
PW = "sicher1234"


@pytest.fixture(autouse=True)
def ohne_pausen(monkeypatch):
    monkeypatch.setattr(api.time, "sleep", lambda s: None)


class Zeit:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


@pytest.fixture
def k(app):
    k = app.mandanten["firma-a"][0]
    k.zwei_faktor.uhr = Zeit()
    return k


def code(k, geheimnis, versatz=0):
    return zwei_faktor.berechne(geheimnis, int(k.zwei_faktor.uhr.t // 30) + versatz)


def client(app):
    return Client(app.server_address[1], host="a.test")


def einschalten(app, k):
    c = client(app).anmelden(ANNA)
    s, d, _ = c("POST", "/api/zwei-faktor/start", {"passwort": PW})
    assert s == 200 and d["qr"].startswith("<svg") and d["geheimnis"] in d["adresse"]
    s, e, _ = c("POST", "/api/zwei-faktor/aktivieren", {"code": code(k, d["geheimnis"])})
    assert s == 200 and len(set(e["codes"])) == 10
    k.zwei_faktor.uhr.t += 60                                             # der Einrichtungscode ist verbraucht
    return c, d["geheimnis"], e["codes"]


def login(app, name=ANNA, passwort=PW, **mehr):
    return client(app)("POST", "/api/login", {"name": name, "passwort": passwort, **mehr})


@pytest.mark.parametrize("zeit, erwartet", [(59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (20000000000, "353130")])
def test_codes_nach_rfc_6238(zeit, erwartet):
    geheimnis = base64.b32encode(b"12345678901234567890").decode()
    assert zwei_faktor.berechne(geheimnis, zeit // 30) == erwartet


def test_anmeldung_verlangt_code_und_jeder_gilt_einmal(app, k):
    _, g, _ = einschalten(app, k)
    s, d, kopf = login(app)
    assert (s, d["grund"]) == (401, "zwei_faktor") and not kopf.getheader("Set-Cookie")
    assert login(app, passwort="falsch1234", code=code(k, g))[1].get("grund") != "zwei_faktor"            # verrät den Code-Stand nicht
    assert login(app, code="000000" if code(k, g) != "000000" else "111111")[0] == 401
    s, d, kopf = login(app, code=f" {code(k, g)[:3]} {code(k, g)[3:]} ")
    assert s == 200 and "scout_sitzung=" in kopf.getheader("Set-Cookie")
    assert login(app, code=code(k, g))[0] == 401                                                          # mitgelesener Code
    assert login(app, code=code(k, g, -1))[0] == 401                                                      # älterer Code nach neuerem
    assert login(app, code=code(k, g, 1))[0] == 200                                                       # Uhr des Handys geht etwas vor
    k.zwei_faktor.uhr.t += 300
    assert login(app, code=code(k, g, -2))[0] == 401
    assert login(app, name="Mia")[0] == 200                                                               # Mitarbeiter wie bisher


def test_notfallcode_gilt_einmal(app, k):
    c, _, codes = einschalten(app, k)
    assert login(app, code=codes[0].upper())[0] == 200 and login(app, code=codes[0])[0] == 401
    assert k.zwei_faktor.stand(1)["codes"] == 9 and "Noch 9 von 10" in c("GET", "/zwei-faktor")[1]
    s, d, _ = c("POST", "/api/zwei-faktor/codes", {"passwort": PW, "code": codes[1]})
    assert s == 200 and login(app, code=codes[2])[0] == 401 and login(app, code=d["codes"][0])[0] == 200


def test_gleichzeitig_benutzter_code_gilt_nur_einmal(app, k):
    _, g, _ = einschalten(app, k)
    erg, c = [], code(k, g)
    faeden = [threading.Thread(target=lambda: erg.append(login(app, code=c)[0])) for _ in range(5)]
    [f.start() for f in faeden]
    [f.join() for f in faeden]
    assert sorted(erg) == [200, 401, 401, 401, 401]


def test_bremse_je_zugang_auch_bei_wechselndem_absender(app, k):
    _, g, _ = einschalten(app, k)
    k.vertrauter_proxy = True

    def von(ip, code):
        v = http.client.HTTPConnection("127.0.0.1", app.server_address[1], timeout=30)
        v.request("POST", "/api/login", json.dumps({"name": ANNA, "passwort": PW, "code": code}),
                  {"Content-Type": "application/json", "Host": "a.test", "X-Forwarded-For": ip})
        return v.getresponse().status
    falsch = [von(f"203.0.113.{i}", "abcdefgh") for i in range(10)]
    assert falsch == [401] * 10
    assert von("203.0.113.99", code(k, g)) == 429                                                         # auch der richtige Code wartet
    assert login(app, name="Mia")[0] == 200


def test_passwortschritt_hebt_fehlversuche_nicht_auf(app, k):
    einschalten(app, k)
    for _ in range(5):
        assert login(app)[0] == 401                                                                       # zählt nicht als Fehlversuch
        assert login(app, code="zzz")[0] == 401
    assert login(app)[0] == 429


def test_einladung_umgeht_den_zweiten_faktor_nicht(app, k):
    _, g, _ = einschalten(app, k)
    _, token, _ = k.team.einladen(ANNA, "inhaber", erneut=True)
    s, d, kopf = client(app)("POST", "/api/einladung", {"token": token, "passwort": "neu-sicher-99"})
    assert s == 200 and d["anmelden"] is True and not kopf.getheader("Set-Cookie")
    assert login(app, passwort="neu-sicher-99")[1]["grund"] == "zwei_faktor"
    assert login(app, passwort="neu-sicher-99", code=code(k, g))[0] == 200


def test_passwort_link_umgeht_den_zweiten_faktor_nicht(app, k):
    _, g, _ = einschalten(app, k)
    k.team.email_setzen(1, "anna@example.de")
    token = k.team.passwort_link("anna@example.de")["token"]
    s, _, kopf = client(app)("POST", "/api/passwort/neu", {"token": token, "passwort": "neu-sicher-99"})
    assert s == 200 and not kopf.getheader("Set-Cookie") and login(app, passwort="neu-sicher-99")[1]["grund"] == "zwei_faktor"
    assert login(app, passwort="neu-sicher-99", code=code(k, g))[0] == 200


def test_anmeldung_waehrend_des_einschaltens(app, k, monkeypatch):
    """QA M3: Zwischen Prüfung und Sitzung wird der zweite Faktor eingeschaltet."""
    einschalten(app, k)
    echt, antworten = k.zwei_faktor.aktiv, iter([False])
    monkeypatch.setattr(k.zwei_faktor, "aktiv", lambda nid: next(antworten, echt(nid)))
    s, d, kopf = login(app)
    assert (s, d["grund"]) == (401, "zwei_faktor") and not kopf.getheader("Set-Cookie")


@pytest.mark.parametrize("unsinn", ["\uff11\uff12\uff13\uff14\uff15\uff16", "\ud800", "ä" * 16, "-", "12345"])
def test_unerwartete_zeichen_sind_ein_falscher_code(app, k, unsinn):
    """QA N2"""
    c = client(app).anmelden(ANNA)
    c("POST", "/api/zwei-faktor/start", {"passwort": PW})
    assert c("POST", "/api/zwei-faktor/aktivieren", {"code": unsinn})[0] == 400
    k.zwei_faktor.ausschalten(1)
    einschalten(app, k)
    assert login(app, code=unsinn)[0] == 401


def test_einschalten_ist_gebremst(app, k):
    """QA N1"""
    c = client(app).anmelden(ANNA)
    g = c("POST", "/api/zwei-faktor/start", {"passwort": PW})[1]["geheimnis"]
    assert [c("POST", "/api/zwei-faktor/aktivieren", {"code": "abc"})[0] for _ in range(11)] == [400] * 10 + [429]
    assert c("POST", "/api/zwei-faktor/aktivieren", {"code": code(k, g)})[0] == 429


def test_einrichten_nur_mit_passwort_und_richtigem_code(app, k):
    c, fremd = client(app).anmelden(ANNA), client(app).anmelden(ANNA)
    assert c("POST", "/api/zwei-faktor/start", {"passwort": "falsch"})[0] == 403
    assert c("POST", "/api/zwei-faktor/start", {"passwort": PW}, token=False)[0] == 403                    # ohne CSRF-Token
    g = c("POST", "/api/zwei-faktor/start", {"passwort": PW})[1]["geheimnis"]
    assert c("POST", "/api/zwei-faktor/aktivieren", {"code": "abc"})[0] == 400
    assert login(app)[0] == 200                                                                           # angefangen gilt nicht
    assert c("POST", "/api/zwei-faktor/aktivieren", {"code": code(k, g)})[0] == 200
    assert fremd("GET", "/api/ich")[0] == 401 and c("GET", "/api/ich")[0] == 200                          # andere Anmeldungen enden
    assert c("POST", "/api/zwei-faktor/start", {"passwort": PW})[0] == 409                                # kein Überschreiben
    mia = client(app).anmelden("Mia")
    assert mia("GET", "/zwei-faktor")[0] == 403 and mia("POST", "/api/zwei-faktor/start", {"passwort": PW})[0] == 403
    assert client(app)("POST", "/api/zwei-faktor/start", {"passwort": PW})[0] == 401


def test_ausschalten_braucht_passwort_und_code(app, k):
    c, g, _ = einschalten(app, k)
    assert c("POST", "/api/zwei-faktor/aus", {"passwort": PW})[0] == 403
    assert c("POST", "/api/zwei-faktor/aus", {"passwort": "falsch", "code": code(k, g)})[0] == 403
    assert c("POST", "/api/zwei-faktor/aus", {"passwort": PW, "code": code(k, g)})[0] == 200
    assert login(app)[0] == 200 and not k.db.con.execute("SELECT 1 FROM zwei_faktor UNION SELECT 1 FROM zwei_faktor_codes").fetchone()


def test_geheimnisse_nicht_in_export_audit_und_seite(app, k, tmp_path):
    c, g, codes = einschalten(app, k)
    login(app, code=codes[0])
    assert g not in c("GET", "/zwei-faktor")[1]
    zeilen = str([tuple(r) for r in k.db.con.execute("SELECT * FROM audit")])
    assert "/api/zwei-faktor/aktivieren" in zeilen and g not in zeilen and codes[0] not in zeilen
    export.schreibe(k.cfg, k.basis, tmp_path / "e.zip")
    with zipfile.ZipFile(tmp_path / "e.zip") as z:
        assert not [n for n in z.namelist() if "zwei_faktor" in n]
        assert all(g.encode() not in z.read(n) for n in z.namelist())


def test_kommandozeile_schaltet_aus(cfg, tmp_path):
    pfad = tmp_path / "a.sqlite"
    cfg["ausgabe"]["datenbank"] = str(pfad)
    db = Datenbank(str(pfad))
    team = TeamSpeicher(db, tmp_path / "fotos")
    team.nutzer_anlegen("Anna", PW, "inhaber")
    nid = team.login_daten("Anna")[0]
    z = zwei_faktor.ZweiFaktor(db)
    assert z.aktiviere(nid, zwei_faktor.berechne(z.beginne(nid), int(z.uhr() // 30)), "x")
    team.sitzung_anlegen(nid)
    db.con.close()
    r = _scout(cfg, tmp_path, "nutzer", "zwei-faktor-aus", "Anna")
    assert r.returncode == 0 and "ausgeschaltet" in r.stdout, r.stdout + r.stderr
    con = sqlite3.connect(pfad)
    assert con.execute("SELECT (SELECT COUNT(*) FROM zwei_faktor), (SELECT COUNT(*) FROM sitzungen)").fetchone() == (0, 0)
    con.close()
    assert _scout(cfg, tmp_path, "nutzer", "zwei-faktor-aus", "Anna").returncode != 0


def test_migration_v26_auf_v27_mit_altbestand(tmp_path, monkeypatch):
    pfad = tmp_path / "alt.sqlite"
    with monkeypatch.context() as m:
        m.setattr(migrationen, "AKTUELLE_VERSION", 26)
        m.setattr(migrationen, "SCHRITTE", {v: f for v, f in migrationen.SCHRITTE.items() if v <= 26})
        migrationen.migriere(pfad, tmp_path / "s")
    con = sqlite3.connect(pfad)
    con.execute("INSERT INTO nutzer (name, rolle, passwort_hash) VALUES ('Alt', 'inhaber', 'scrypt$x')")
    con.commit()
    con.close()
    assert migrationen.migriere(pfad, tmp_path / "s") == [27] and migrationen.migriere(pfad, tmp_path / "s") == []
    con = sqlite3.connect(pfad)
    assert con.execute("SELECT name FROM nutzer").fetchall() == [("Alt",)] and con.execute("SELECT COUNT(*) FROM zwei_faktor").fetchone() == (0,)
    con.close()
    assert list((tmp_path / "s").glob("*vor-v27*"))
