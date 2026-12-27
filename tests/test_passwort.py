"""P8b-04 (ADR-076): „Passwort vergessen“ – Link per Mail, nur als Hash, eine Stunde, einmalig, ohne Kontoaufzählung.

GRENZE: Mailversand bis zur Warteschlange geprüft, kein echter Mailanbieter."""
# ruff: noqa: F811 – Fixtures aus anderen Testmodulen werden importiert und als Parameter genutzt
from __future__ import annotations

import re
import sqlite3
import threading
import time

import pytest

from tests.test_cli import _scout
from tests.test_handy import Client
from tests.test_kontomail import mserver, w  # noqa: F401 – Fixtures
from wmscout import kontomail, migrationen
from wmscout.datenbank import Datenbank
from wmscout.team import TeamSpeicher
from wmscout.web import api

VERGESSEN, NEU = "/api/passwort/vergessen", "/api/passwort/neu"


@pytest.fixture
def k(mserver, monkeypatch):
    monkeypatch.setattr(api, "PASSWORT_DAUER", 0)
    k = mserver.mandanten["firma-a"][0]
    k.team.email_setzen(k.team.login_daten("Anna")[0], "anna@example.de")
    return k


@pytest.fixture
def gast(mserver):
    return Client(mserver.server_address[1], host="a.test")


def mails(w):
    if not w.pfad.exists():
        return []
    con = sqlite3.connect(w.pfad)
    try:
        return con.execute("SELECT an, text, mandant FROM konto_mails WHERE art='passwort' AND text IS NOT NULL ORDER BY id").fetchall()
    finally:
        con.close()


def token(w):
    return re.search(r"https://a\.test/passwort#(\S+)", mails(w)[-1][1]).group(1)


def test_ganzer_weg(k, gast, mserver, w):
    offen = Client(mserver.server_address[1], host="a.test").anmelden("Anna")
    einladung = k.team.einladen("Anna", "inhaber", erneut=True)[1]
    assert "/passwort" in gast("GET", "/login")[1] and gast("GET", "/passwort")[0] == 200
    s, d, _ = gast("POST", VERGESSEN, {"email": " ANNA@example.de "})
    assert s == 200 and d == {"meldung": api.PASSWORT_MELDUNG}
    assert mails(w)[0][0].lower() == "anna@example.de" and mails(w)[0][2] == "firma-a/passwort"
    t = token(w)
    assert k.db.con.execute("SELECT COUNT(*) FROM passwort_links WHERE token_hash=?", (t,)).fetchone()[0] == 0           # nur der Hash
    assert gast("POST", NEU, {"token": t, "passwort": "kurz"})[0] == 400 and offen("GET", "/api/zugaenge")[0] == 200
    s, d, r = gast("POST", NEU, {"token": t, "passwort": "ganz-neu-123"})
    assert s == 200 and d == {"ok": True, "name": "Anna"} and not r.getheader("Set-Cookie")
    assert offen("GET", "/api/zugaenge")[0] == 401                                                                       # Sitzungen beendet
    assert gast("POST", NEU, {"token": t, "passwort": "noch-neuer-1"})[0] == 410                                         # einmalig
    assert k.team.einladung(einladung) is None                                                                           # offene Einladung verfällt
    assert gast("POST", "/api/login", {"name": "Anna", "passwort": "sicher1234"})[0] == 401
    gast.anmelden("Anna", "ganz-neu-123")
    audit = [(a["aktion"], a["nutzer"], a["status"]) for a in k.audit.liste()]
    assert ("passwort_vergessen", "Anna", 200) in audit and ("passwort_neu", "Anna", 200) in audit
    assert not any(t in str(a) or "example.de" in str(a) for a in k.audit.liste())


def test_keine_kontoaufzaehlung(k, gast, w, caplog, monkeypatch):
    caplog.set_level("DEBUG")
    k.team.nutzer_anlegen("Weg", "sicher1234", "mitarbeiter")
    k.team.email_setzen(k.team.login_daten("Weg")[0], "weg@example.de")
    k.team.nutzer_aktiv_setzen("Weg", False)
    da = gast("POST", VERGESSEN, {"email": "anna@example.de"})[:2]
    assert da == gast("POST", VERGESSEN, {"email": "niemand@example.de"})[:2] == gast("POST", VERGESSEN, {"email": "weg@example.de"})[:2]
    assert len(mails(w)) == 1 and token(w) not in caplog.text and "example.de" not in caplog.text

    def kaputt(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(kontomail.Warteschlange, "einreihen", kaputt)                                    # Störung nur bei vorhandenem Zugang
    assert gast("POST", VERGESSEN, {"email": "anna@example.de"})[:2] == da and "nicht eingereiht" in caplog.text


def test_antwortzeit_gleich(k, gast, monkeypatch):
    monkeypatch.setattr(api, "PASSWORT_DAUER", 0.6)
    zeiten = []
    for adresse in ("anna@example.de", "niemand@example.de"):
        beginn = time.monotonic()
        gast("POST", VERGESSEN, {"email": adresse})
        zeiten.append(time.monotonic() - beginn)
    assert all(0.6 <= z < 2 for z in zeiten)


def test_bremse(k, gast, w):
    for adresse in ("anna@example.de", "niemand@example.de"):
        assert [gast("POST", VERGESSEN, {"email": adresse})[0] for _ in range(4)] == [200, 200, 200, 429]
    assert gast("POST", VERGESSEN, {"email": "quatsch"})[0] == 400
    assert [gast("POST", NEU, {"token": "x" * 43, "passwort": "sicher1234"})[0] for _ in range(6)] == [410] * 5 + [429]


def test_ablauf_adresswechsel_sperre_und_passwort_entwerten(k, gast, w):
    nid = k.team.login_daten("Anna")[0]

    def link():
        return k.team.passwort_link("anna@example.de")["token"]
    a, b = link(), link()
    assert k.team.passwort_link_gueltig(a) and k.team.passwort_link_gueltig(b)                            # erneutes Anfordern entwertet nicht
    k.db.con.execute("UPDATE passwort_links SET ablauf='2020-01-01T00:00:00'")
    k.db.con.commit()
    assert gast("POST", NEU, {"token": a, "passwort": "sicher12345"})[0] == 410
    t = link()
    assert k.db.con.execute("SELECT COUNT(*) FROM passwort_links").fetchone()[0] == 1                     # abgelaufene aufgeräumt
    k.team.email_setzen(nid, "neu@example.de")
    assert k.team.passwort_link_gueltig(t) is None and k.team.passwort_link("anna@example.de") is None
    k.team.email_setzen(nid, "anna@example.de")
    t = link()
    k.team.passwort_setzen("Anna", "vom-betreiber")
    assert k.team.passwort_link_gueltig(t) is None
    t = link()
    k.team.nutzer_aktiv_setzen("Anna", False)
    assert k.team.passwort_link_gueltig(t) is None and k.team.passwort_link_einloesen(t, "x") is None


def test_laufende_anmeldung_ueberlebt_das_zuruecksetzen_nicht(k, gast, mserver, monkeypatch):
    """QA M1: altes Passwort geprüft, dann Link eingelöst, erst danach die Sitzung angelegt."""
    t, geprueft, weiter, erg = k.team.passwort_link("anna@example.de")["token"], threading.Event(), threading.Event(), []
    echt = api.pruefe_passwort

    def langsam(*a):
        ok = echt(*a)
        geprueft.set()
        weiter.wait(20)
        return ok
    monkeypatch.setattr(api, "pruefe_passwort", langsam)
    alt = Client(mserver.server_address[1], host="a.test")
    th = threading.Thread(target=lambda: erg.append(alt("POST", "/api/login", {"name": "Anna", "passwort": "sicher1234"})[0]))
    th.start()
    assert geprueft.wait(20)
    assert gast("POST", NEU, {"token": t, "passwort": "ganz-neu-123"})[0] == 200
    weiter.set()
    th.join(30)
    assert erg == [401] and alt.cookie is None and k.db.con.execute("SELECT COUNT(*) FROM sitzungen").fetchone()[0] == 0


def test_grenze_je_adresse_gilt_je_stunde_und_mandant(w, tmp_path):
    werte = {"name": "Anna", "link": "https://a.test/passwort#x"}

    def rein(jetzt, mandant="a/passwort"):
        return w.einreihen("passwort", "anna@example.de", werte, mandant=mandant, max_je_tag=200, jetzt=jetzt, je_stunde=True)
    for i in range(5):
        rein(1_000_000 + i)
    with pytest.raises(kontomail.KontoMailFehler, match="einer Stunde"):
        rein(1_000_100)
    assert rein(1_000_100, "b/passwort") and rein(1_003_700)                                             # andere Firma; eine Stunde später


def test_sperren_entwertet_links_dauerhaft(k):
    t = k.team.passwort_link("anna@example.de")["token"]
    k.team.nutzer_aktiv_setzen("Anna", False)
    k.team.nutzer_aktiv_setzen("Anna", True)
    assert k.team.passwort_link_gueltig(t) is None


def test_gleichzeitig_einloesen_nur_einmal(k, mserver):
    t, erg = k.team.passwort_link("anna@example.de")["token"], []

    def los(i):
        erg.append(Client(mserver.server_address[1], host="a.test")("POST", NEU, {"token": t, "passwort": f"passwort-{i}"})[0])
    th = [threading.Thread(target=los, args=(i,)) for i in range(4)]
    [x.start() for x in th]
    [x.join(30) for x in th]
    assert sorted(erg) == [200, 410, 410, 410]


def test_falsche_eingaben_und_fremde_herkunft(k, gast, mserver):
    t = k.team.passwort_link("anna@example.de")["token"]
    for d in ({"token": t, "passwort": "\ud800abcdefgh"}, {"token": t, "passwort": 12345678}, {"token": t}):
        assert gast("POST", NEU, d)[0] == 400
    assert gast("POST", NEU, {"token": "\ud800" * 30, "passwort": "sicher1234"})[0] == 410
    assert gast("POST", NEU, {"token": ["x"], "passwort": "sicher1234"})[0] == 410
    assert Client(mserver.server_address[1], host="fremd.test")("POST", VERGESSEN, {"email": "anna@example.de"})[0] == 403


def test_ohne_mailversand(k, gast):
    k.kontomail = kontomail.einstellungen({})
    assert "/passwort" not in gast("GET", "/login")[1] and gast("POST", VERGESSEN, {"email": "anna@example.de"})[0] == 409


def test_adresse_verwalten_nur_inhaber(k, mserver, w):
    port = mserver.server_address[1]
    anna, mia = Client(port, host="a.test").anmelden("Anna"), Client(port, host="a.test").anmelden("Mia")
    mid = k.team.login_daten("Mia")[0]
    pfad = f"/api/nutzer/{mid}/email"
    assert mia("POST", pfad, {"email": "mia@example.de"})[0] == 403 and mia("GET", "/api/zugaenge")[0] == 403
    assert anna("POST", pfad, {"email": "mia@example.de"})[0] == 200
    assert {n["name"]: n["email"] for n in anna("GET", "/api/zugaenge")[1]["nutzer"]} == {"Anna": "anna@example.de", "Mia": "mia@example.de"}
    assert anna("POST", pfad, {"email": "Anna@Example.de"})[0] == 400 and anna("POST", pfad, {"email": "x"})[0] == 400       # vergeben, ungültig
    assert anna("POST", "/api/nutzer/999/email", {"email": "x@example.de"})[0] == 404
    assert "example.de" not in str(k.team.nutzer_liste())                                                # sonst sähen Mitarbeiter die Adressen
    assert anna("POST", pfad, {"email": ""})[0] == 200 and mid not in k.team.emails()
    s, d, _ = anna("POST", "/api/nutzer/einladen", {"name": "Ben", "rolle": "mitarbeiter", "email": "ben@example.de"})
    assert s == 200 and "ben@example.de" in k.team.emails().values()                                     # Einladung per Mail hinterlegt sie
    s, d, _ = anna("POST", "/api/nutzer/einladen", {"name": "Carl", "rolle": "mitarbeiter", "email": "ben@example.de"})
    assert s == 400 and k.db.con.execute("SELECT COUNT(*) FROM nutzer WHERE name='Carl'").fetchone()[0] == 0


def test_migration_v24_mit_altbestand(tmp_path):
    pfad = tmp_path / "alt.sqlite"
    with pytest.MonkeyPatch.context() as m:
        m.setattr(migrationen, "SCHRITTE", {n: f for n, f in migrationen.SCHRITTE.items() if n <= 24})
        m.setattr(migrationen, "AKTUELLE_VERSION", 24)
        db = Datenbank(str(pfad), str(tmp_path / "s"))
        db.con.execute("INSERT INTO nutzer (name, rolle, passwort_hash, erstellt_am) VALUES ('Alt', 'inhaber', 'h', '2026-01-01')")
        db.con.commit()
        db.con.close()
    assert migrationen.migriere(pfad, tmp_path / "s") == list(range(25, migrationen.AKTUELLE_VERSION + 1))
    assert migrationen.migriere(pfad, tmp_path / "s") == []
    kopie, = [p for p in (tmp_path / "s").iterdir() if "vor-v" in p.name]
    assert migrationen.lese_version(kopie) == 24
    db = Datenbank(str(pfad), str(tmp_path / "s"))
    r = db.con.execute("SELECT name, rolle, passwort_hash, email FROM nutzer").fetchone()
    assert tuple(r) == ("Alt", "inhaber", "h", None)
    migrationen._schritt_25(db.con)                                                                      # erneut ausführbar
    db.con.close()


def test_cli(cfg, tmp_path):
    db = Datenbank(cfg["ausgabe"]["datenbank"])
    team = TeamSpeicher(db, tmp_path / "fotos")
    team.nutzer_anlegen("Anna", "sicher1234", "inhaber")
    s = _scout(cfg, tmp_path, "nutzer", "email", "Anna", "--email", "anna@example.de")
    assert s.returncode == 0 and list(team.emails().values()) == ["anna@example.de"], s.stderr
    for falsch in (("Anna",), ("Anna", "--email", "x"), ("Niemand", "--email", "x@example.de")):
        s = _scout(cfg, tmp_path, "nutzer", "email", *falsch)
        assert s.returncode != 0 and "Traceback" not in s.stderr
    assert _scout(cfg, tmp_path, "nutzer", "email", "Anna", "--email", "").returncode == 0 and team.emails() == {}
    db.con.close()
