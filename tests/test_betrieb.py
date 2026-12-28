"""P8b-07 (ADR-079): Betreiber-Verwaltung – Zugang, keine Fachdaten, Sperre „nur lesen“ sofort wirksam, jede Aktion im Protokoll.

GRENZE: Tailscale ist nicht beteiligt; geprüft werden nur Hostnamen und Kopfzeilen, wie ``tailscale serve`` bzw. ``funnel`` sie setzt.
"""
# ruff: noqa: F811 – Fixtures aus anderen Testmodulen werden importiert und als Parameter genutzt
from __future__ import annotations

import json
import re
import shutil
import socket
import sqlite3
import threading
import time
from datetime import datetime

import pytest

from tests.daten import BASIS
from tests.test_cli import _scout
from tests.test_handy import Client
from tests.test_portal import GUELTIG, Uhr, anfrage, formular, foto, rufe, status_token
from tests.test_registrierung import GUT, pcfg  # noqa: F401 – Fixture
from wmscout import betrieb, mandanten, plattform
from wmscout import registrierung as reg
from wmscout.app import AutoSuche, erstelle_server_mandanten
from wmscout.datenbank import Datenbank
from wmscout.mandanten import MandantenFehler
from wmscout.plattform import AKTIV, GESPERRT, WARTET, Plattform, StatusKonflikt
from wmscout.web.betrieb import COOKIE, DAUER, LEERLAUF, erstelle_betrieb, starte_betrieb
from wmscout.web.portal import erstelle_portal

PW = "ein-langes-passwort"


def starte(srv):
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture
def grund(pcfg, tmp_path):
    for k in "ab":
        mandanten.anlegen(pcfg, tmp_path, f"firma-{k}", f"Firma {k.upper()}", f"https://{k}.test")
    return pcfg


@pytest.fixture
def app(grund, tmp_path):
    srv = starte(erstelle_server_mandanten(grund, tmp_path, port=0))
    k = srv.mandanten["firma-a"][0]
    k.team.nutzer_anlegen("Geheimname Anna", "sicher1234", "inhaber")
    k.team.nutzer_anlegen("Mia", "sicher1234", "mitarbeiter")
    srv.mandanten["firma-b"][0].team.nutzer_anlegen("Bert", "sicher1234", "inhaber")
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def uhr():
    return Uhr()


@pytest.fixture
def srv(grund, tmp_path, uhr):
    p = Plattform(grund, tmp_path)
    p.abgleich()
    betrieb.Zugaenge(p).setzen("Chef", PW, "Test")
    s = starte(erstelle_betrieb(grund, tmp_path, port=0, uhr=uhr))
    yield s
    s.shutdown()
    s.server_close()


def anmelden(srv, name="Chef", pw=PW):
    s, d, kopf = rufe(srv, "POST", "/api/anmelden", {"name": name, "passwort": pw})
    assert s == 200, d
    cookie = kopf["Set-Cookie"].split(";")[0]
    html = rufe(srv, "GET", "/betrieb", kopf={"Cookie": cookie})[1]
    return {"Cookie": cookie, "X-Betrieb-Token": re.search(r'CSRF = "([^"]+)"', html).group(1)}


def aktionen(srv):
    return [(z["wer"], z["aktion"], z["objekt"]) for z in reversed(srv.kontext.plattform.protokoll())]


# ---------------------------------------------------------------- Zugang
def test_ohne_anmeldung_kein_zugriff(srv):
    s, html, kopf = rufe(srv, "GET", "/betrieb")
    assert s == 200 and "Anmelden" in html and "Firma A" not in html and "firma-a" not in html
    assert kopf["Cache-Control"] == "no-store"
    for pfad in ("/api/kunden/firma-a/sperren", "/api/registrierungen/1/freigeben", "/api/abmelden", "/api/gibtsnicht"):
        assert rufe(srv, "POST", pfad, {})[0] == 401
    assert srv.kontext.plattform.kunden()["firma-a"]["status"] == AKTIV
    assert rufe(srv, "GET", "/")[2]["Location"] == "/betrieb" and rufe(srv, "GET", "/gesund")[1] == {"ok": True}
    assert rufe(srv, "GET", "/static/mobil.js")[0] == rufe(srv, "GET", "/login")[0] == 404


def test_csrf_herkunft_und_cookie(srv):
    k = anmelden(srv)
    pfad = "/api/kunden/firma-a/sperren"
    assert rufe(srv, "POST", pfad, {}, kopf={"Cookie": k["Cookie"]})[0] == 403
    assert rufe(srv, "POST", pfad, {}, kopf={**k, "X-Betrieb-Token": "ä"})[0] == 403
    assert rufe(srv, "POST", pfad, {}, kopf={**k, "Origin": "https://a.test"})[0] == 403
    assert rufe(srv, "POST", pfad, {}, kopf={**k, "Content-Type": "text/plain"})[0] == 415
    assert srv.kontext.plattform.kunden()["firma-a"]["status"] == AKTIV
    c = rufe(srv, "POST", "/api/anmelden", {"name": "Chef", "passwort": PW})[2]["Set-Cookie"]
    assert "HttpOnly" in c and "SameSite=Strict" in c and "Secure" not in c


def test_nur_lokal_oder_tailscale(grund, tmp_path):
    for url in ("https://scout.example.de", "http://pc.tail1.ts.net", "https://ts.net.example.de", "https://pc.tail1.ts.net/x"):
        with pytest.raises(betrieb.BetriebFehler, match="Tailscale"):
            betrieb.einstellungen({"betrieb": {"oeffentliche_url": url}})
    grund["betrieb"] = {"oeffentliche_url": "https://pc.tail1.ts.net:8443"}
    p = Plattform(grund, tmp_path)
    betrieb.Zugaenge(p).setzen("Chef", PW, "Test")
    s = starte(erstelle_betrieb(grund, tmp_path, port=0))
    try:
        assert s.server_address[0] == "127.0.0.1"
        host = "pc.tail1.ts.net:8443"
        assert rufe(s, "GET", "/betrieb", host=host)[0] == 200
        assert "; Secure" in rufe(s, "POST", "/api/anmelden", {"name": "Chef", "passwort": PW}, host=host)[2]["Set-Cookie"]
        assert rufe(s, "GET", "/betrieb", host=host, kopf={"Tailscale-Funnel-Request": "?1"})[0] == 403       # öffentlich freigegeben
        assert rufe(s, "GET", "/betrieb", host="scout.example.de")[0] == 403
    finally:
        s.shutdown()
        s.server_close()


def test_bremse_und_protokoll_der_anmeldung(srv):
    assert rufe(srv, "POST", "/api/anmelden", {"name": PW, "passwort": "x"})[0] == 401                  # Passwort im falschen Feld
    for _ in range(5):
        assert rufe(srv, "POST", "/api/anmelden", {"name": "chef", "passwort": "falsch"})[0] == 401
    assert rufe(srv, "POST", "/api/anmelden", {"name": "Chef", "passwort": PW})[0] == 429
    a = aktionen(srv)
    assert a[1] == ("unbekannt", "anmeldung_fehlgeschlagen", None) and a.count(("Chef", "anmeldung_fehlgeschlagen", None)) == 5
    assert PW not in str(a)


def test_sitzung_endet(srv, uhr):
    def drin(k):
        return "Kunden (" in rufe(srv, "GET", "/betrieb", kopf=k)[1]
    k = anmelden(srv)
    uhr.t += LEERLAUF - 1
    assert drin(k)
    uhr.t += LEERLAUF
    assert not drin(k)
    k = anmelden(srv)
    for _ in range(DAUER // (LEERLAUF // 2) - 1):
        uhr.t += LEERLAUF // 2
        assert drin(k)
    uhr.t += LEERLAUF // 2
    assert not drin(k)                                                                               # Höchstdauer trotz Nutzung
    k = anmelden(srv)
    srv.kontext.zugaenge.setzen("Chef", PW + "2", "Test")                                              # neues Passwort: alte Sitzung endet sofort
    assert not drin(k) and rufe(srv, "POST", "/api/kunden/firma-a/sperren", {}, kopf=k)[0] == 401
    k = anmelden(srv, pw=PW + "2")
    srv.kontext.zugaenge.loeschen("Chef", "Test")
    assert not drin(k)


def test_abmelden(srv):
    k = anmelden(srv)
    assert rufe(srv, "POST", "/api/abmelden", {}, kopf=k)[0] == 200 and "Kunden (" not in rufe(srv, "GET", "/betrieb", kopf=k)[1]


# ---------------------------------------------------------------- keine Fachdaten
def test_uebersicht_zeigt_zahlen_aber_keine_fachdaten(app, srv):
    k = app.mandanten["firma-a"][0]
    anna = Client(app.server_address[1], host="a.test").anmelden("Geheimname Anna")
    con = k.db.con
    con.execute("INSERT INTO anzeigen (id, titel, url) VALUES ('g1', 'GEHEIM Hymer', 'https://geheim.example/1')")
    con.commit()
    assert anna("POST", "/api/notiz", {"id": "g1", "text": "GEHEIM Notiz"})[0] == 200
    vorher = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("anzeigen", "audit", "nutzer")}
    html = rufe(srv, "GET", "/betrieb", kopf=anmelden(srv))[1]
    assert "Firma A" in html and "a.test" in html and f"{datetime.now():%d.%m.%Y}" in html
    assert not re.search("geheim|Mia|Bert|0171999|Hymer", html, re.I)
    z = betrieb.kennzahlen(srv.kontext.plattform.cfg, srv.kontext.plattform.basis, "firma-a")
    assert z["lesbar"] and z["nutzer"] == 2 and z["zaehler"]["anmeldungen"] == 1 and z["zaehler"]["aktive_nutzer"] == 1 and z["speicher"] > 100_000
    assert z["letzte_anmeldung"] == datetime.now().strftime("%Y-%m-%d") and "geheim" not in str(z).lower()
    assert vorher == {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in vorher}          # nur gelesen
    assert anna("GET", "/api/ich")[0] == 200


def test_kaputte_kundendatenbank_haelt_die_anderen_nicht_auf(srv, grund, tmp_path):
    m = mandanten.mandant_cfg(grund, tmp_path, "firma-a")
    Datenbank(str(tmp_path / m["ausgabe"]["datenbank"])).con.close()
    pfad = tmp_path / "mandanten" / "firma-b" / "daten" / "anzeigen.sqlite"            # ohne laufende App: Windows löscht keine offenen Dateien
    pfad.parent.mkdir(parents=True, exist_ok=True)
    pfad.write_bytes(b"kaputt" * 1000)
    html = rufe(srv, "GET", "/betrieb", kopf=anmelden(srv))[1]
    assert "Firma A" in html and "Firma B" in html and html.count("noch nicht vorhanden oder nicht lesbar") == 1
    assert pfad.read_bytes() == b"kaputt" * 1000


# ---------------------------------------------------------------- Sperre
def test_sperre_wirkt_sofort_schreiben_403_lesen_bleibt(app, srv):
    port = app.server_address[1]
    anna, bert = Client(port, host="a.test").anmelden("Geheimname Anna"), Client(port, host="b.test").anmelden("Bert")
    k = app.mandanten["firma-a"][0]
    werte = {"werte": {"anschreiben.ort": "Köln"}}
    assert anna("POST", "/api/einstellungen", werte)[0] == 200
    b = anmelden(srv)
    assert rufe(srv, "POST", "/api/kunden/firma-a/sperren", {}, kopf=b)[0] == 200
    s, d, _ = anna("POST", "/api/einstellungen", {"werte": {"anschreiben.ort": "Bonn"}})
    assert s == 403 and d["grund"] == "gesperrt" and k.cfg["anschreiben"]["ort"] == "Köln"
    for pfad in ("/api/suchlauf", "/api/import/text", "/api/nutzer/einladen", "/api/status", "/api/zugaenge/mobilede/test",
                 "/api/einrichtung", "/api/gibtsnicht", "/api/verkaufsanfrage/1/status"):
        assert anna("POST", pfad, {})[:2] == (403, d), pfad
    for pfad in ("/", "/m", "/api/heute", "/api/fahrzeuge", "/einstellungen", "/api/ich"):
        assert anna("GET", pfad)[0] == 200, pfad                                                      # auch keine Umleitung in den Assistenten
    assert 'id="gesperrt"' in anna("GET", "/")[1] and anna("GET", "/api/ich")[1]["gesperrt"] is True
    neu = Client(port, host="a.test").anmelden("Mia")                                                  # anmelden, abmelden, Vorschau, Löschpflicht
    assert neu("POST", "/api/einstellungen", werte)[0] == 403 and neu("POST", "/api/logout", {})[0] == 200
    assert anna("POST", "/api/verkaufsanfrage/999/widerruf", {})[0] == 404 and anna("POST", "/api/datenschutz/ausfuehren", {})[0] == 400
    assert bert("POST", "/api/einstellungen", werte)[0] == 200 and bert("GET", "/api/ich")[1]["gesperrt"] is False
    assert rufe(srv, "POST", "/api/kunden/firma-a/sperren", {}, kopf=b)[0] == 409                         # schon gesperrt
    assert rufe(srv, "POST", "/api/kunden/firma-a/entsperren", {}, kopf=b)[0] == 200
    assert anna("POST", "/api/einstellungen", {"werte": {"anschreiben.ort": "Bonn"}})[0] == 200
    assert [x for x in aktionen(srv) if x[2] == "firma-a"] == [("Chef", "gesperrt", "firma-a"), ("Chef", "entsperrt", "firma-a")]


def test_sperre_haelt_neustart_stoerung_und_lokal(app, srv, grund, tmp_path, monkeypatch):
    p = srv.kontext.plattform
    p.wechseln("firma-a", AKTIV, GESPERRT, "Test")
    s2 = starte(erstelle_server_mandanten(grund, tmp_path, port=0, lokal="firma-a"))                      # Neustart; auch über --lokal
    try:
        port = s2.server_address[1]
        for host in ("a.test", None):
            c = Client(port, host=host).anmelden("Geheimname Anna")
            assert c("GET", "/api/fahrzeuge")[0] == 200 and c("POST", "/api/notiz", {})[0] == 403
        c = Client(port, host="a.test").anmelden("Geheimname Anna")
        for m in ("bedienter_mandant", "status"):
            monkeypatch.setattr(s2.wahl.plattform, m, lambda *a: (_ for _ in ()).throw(MandantenFehler("belegt")))
        assert c("POST", "/api/notiz", {})[1]["grund"] == "gesperrt"                                      # Verzeichnis gestört: letzter Stand
    finally:
        s2.shutdown()
        s2.server_close()


def test_sperre_keine_neuen_inserate(app, srv):
    k, suchlauf = app.mandanten["firma-a"]
    gestartet = []
    suchlauf._lauf = lambda *a: gestartet.append(1)
    srv.kontext.plattform.wechseln("firma-a", AKTIV, GESPERRT, "Test")
    k.cfg["app"].update(auto_suche_stunden=1, auto_suche_von=0, auto_suche_bis=24)
    assert AutoSuche(k.cfg, suchlauf)._schritt(k.db) is False and suchlauf.starte() is False
    assert not gestartet and "gesperrt" in suchlauf.stand["meldung"] and not suchlauf.stand["laeuft"]


def test_postfach_laesst_mails_gesperrter_kunden_liegen(srv, grund, tmp_path, monkeypatch):
    import scout
    monkeypatch.setattr(scout, "BASIS", tmp_path)
    srv.kontext.plattform.wechseln("firma-a", AKTIV, GESPERRT, "Test")
    grund["eingaenge"]["email"] = {"aktiv": True}
    fehler = []
    erg = scout._postfach_einlesen(grund, ["firma-a", "firma-b"], fehler)
    assert "gesperrt" in erg["firma-a"] and isinstance(erg["firma-b"], dict) and not fehler


def test_portal_eines_gesperrten_kunden(srv, grund, tmp_path, uhr, monkeypatch):
    m = mandanten.mandant_cfg(grund, tmp_path, "firma-a")
    db = Datenbank(str(tmp_path / m["ausgabe"]["datenbank"]))
    portal = starte(erstelle_portal(m, db, tmp_path, port=0, schluessel="s" * 40, uhr=uhr))
    p = srv.kontext.plattform
    try:
        s, d, _ = anfrage(portal, uhr)
        assert s == 200
        token = formular(portal, uhr)
        p.wechseln("firma-a", AKTIV, GESPERRT, "Test")
        seite = rufe(portal, "GET", "/verkaufen")[1]
        assert "keine neuen Anfragen" in seite and "<form" not in seite and "Impressum" in seite
        monkeypatch.setattr(Plattform, "status", lambda *a: (_ for _ in ()).throw(MandantenFehler("belegt")))         # letzter Stand gilt
        assert rufe(portal, "POST", "/api/portal/anfrage", {**GUELTIG, "formular": token, "feld_leer": ""})[0] == 503
        assert foto(portal, d["upload"])[0] == 503
        t = status_token(d)
        assert rufe(portal, "POST", "/api/portal/status", {"token": t})[0] == 200                              # Rechte der Verkäufer bleiben
        assert rufe(portal, "POST", "/api/portal/loeschen", {"token": t, "bestaetigt": True})[0] == 200
        assert db.con.execute("SELECT COUNT(*) FROM verkaufsanfragen").fetchone()[0] == 1
    finally:
        portal.shutdown()
        portal.server_close()
        db.con.close()


def test_sperre_gilt_fuer_schon_begonnene_anfragen(app, srv):
    """QA M1: Kopf und Anfang des Inhalts vor der Sperre gesendet, Rest danach."""
    port, k = app.server_address[1], app.mandanten["firma-a"][0]
    anna = Client(port, host="a.test").anmelden("Geheimname Anna")
    inhalt = json.dumps({"werte": {"anschreiben.ort": "Zuspaet"}}).encode()
    with socket.create_connection(("127.0.0.1", port), timeout=10) as v:
        v.sendall(f"POST /api/einstellungen HTTP/1.1\r\nHost: a.test\r\nCookie: {anna.cookie}\r\nX-Scout-Token: {anna.csrf}\r\n"
                  f"Content-Type: application/json\r\nContent-Length: {len(inhalt)}\r\nConnection: close\r\n\r\n".encode() + inhalt[:5])
        time.sleep(0.4)
        srv.kontext.plattform.wechseln("firma-a", AKTIV, GESPERRT, "Test")
        v.sendall(inhalt[5:])
        assert b" 403 " in v.recv(4096).split(b"\r\n")[0]
    assert k.cfg["anschreiben"]["ort"] != "Zuspaet"


def test_sperre_nach_neustart_mit_gestoertem_verzeichnis(app, srv, grund, tmp_path, monkeypatch):
    """QA M2: Der letzte bekannte Stand kommt schon vom Start, nicht erst von der ersten Anfrage."""
    srv.kontext.plattform.wechseln("firma-a", AKTIV, GESPERRT, "Test")
    s2 = erstelle_server_mandanten(grund, tmp_path, port=0)
    try:
        for m in ("bedienter_mandant", "status"):
            monkeypatch.setattr(s2.wahl.plattform, m, lambda *a: (_ for _ in ()).throw(MandantenFehler("belegt")))
        assert s2.wahl("a.test") is not None and s2.mandanten["firma-a"][1].gesperrt() is True and s2.mandanten["firma-b"][1].gesperrt() is False
    finally:
        s2.server_close()


def test_sperre_verraet_sich_unangemeldeten_nicht(app, srv):
    k = app.mandanten["firma-a"][0]
    token = k.team.einladen("Neu", "mitarbeiter")[1]
    srv.kontext.plattform.wechseln("firma-a", AKTIV, GESPERRT, "Test")
    fremd = Client(app.server_address[1], host="a.test")
    assert fremd("POST", "/api/zugaenge/mobilede/test", {})[0] == 401
    assert fremd("POST", "/api/einladung", {"token": "x" * 43, "passwort": "sicher1234"})[0] == 410
    assert fremd("POST", "/api/einladung", {"token": token, "passwort": "sicher1234"})[1]["grund"] == "gesperrt"
    srv.kontext.plattform.wechseln("firma-a", GESPERRT, AKTIV, "Test")
    assert fremd("POST", "/api/einladung", {"token": token, "passwort": "sicher1234"})[0] == 200          # Einladung blieb gültig
    z = betrieb.kennzahlen(srv.kontext.plattform.cfg, srv.kontext.plattform.basis, "firma-a")
    assert z["letzte_anmeldung"] == datetime.now().strftime("%Y-%m-%d")                                  # Einlösen meldet an (QA N2)


def test_anmeldung_bei_stoerung_und_ungueltigen_zeichen(srv):
    assert rufe(srv, "POST", "/api/anmelden", roh=b'{"name": "\\ud800a", "passwort": "x"}')[0] == 400
    for _ in range(4):
        rufe(srv, "POST", "/api/anmelden", {"name": "Chef", "passwort": "falsch"})
    anmelden(srv)
    rufe(srv, "POST", "/api/anmelden", {"name": "Chef", "passwort": "falsch"})
    anmelden(srv)                                                                                       # Erfolg setzt die Bremse zurück (QA N5)
    srv.kontext.plattform.pfad.write_bytes(b"kaputt" * 500)
    s, d, _ = rufe(srv, "POST", "/api/anmelden", {"name": "Chef", "passwort": PW})
    assert s == 503 and "sqlite" not in d["fehler"] and "/" not in d["fehler"]


def test_wechseln_nur_erlaubt_und_mit_protokoll(srv, monkeypatch):
    p = srv.kontext.plattform
    p.status_setzen("firma-b", WARTET)
    for kennung, fehler in (("firma-b", StatusKonflikt), ("gibts-nicht", MandantenFehler)):
        with pytest.raises(fehler):
            p.wechseln(kennung, AKTIV, GESPERRT, "Test")
    monkeypatch.setattr(p, "protokolliere", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("voll")))
    with pytest.raises(MandantenFehler):
        p.wechseln("firma-a", AKTIV, GESPERRT, "Test")
    assert p.kunden()["firma-a"]["status"] == AKTIV                                                    # ohne Protokoll keine Aktion


# ---------------------------------------------------------------- Registrierungen, Protokoll, Migration, Kommandozeile
def antrag(srv, email, firma):
    r, tokens = srv.kontext.registrierungen, []
    r._mail = lambda art, an, **w: tokens.append(w.get("link", "").split("#")[-1])
    r.beantragen({**GUT, "email": email, "firma": firma}, {"agb": "1", "av": "1"})
    r.bestaetigen(tokens[0], GUT["passwort"])
    return next(a["id"] for a in r.liste() if a["email"] == email)


def test_registrierung_freischalten_und_ablehnen(app, srv):
    n1, n2 = antrag(srv, "eins@example.de", "Eins GmbH"), antrag(srv, "zwei@example.de", "Zwei <b>GmbH</b>")
    k = anmelden(srv)
    html = rufe(srv, "GET", "/betrieb", kopf=k)[1]
    assert "eins@example.de" in html and "Zwei &lt;b&gt;" in html and "Zwei <b>" not in html and "scrypt" not in html
    s, d, _ = rufe(srv, "POST", f"/api/registrierungen/{n1}/freigeben", {"kennung": "firma-a"}, kopf=k)
    assert s == 400 and "vergeben" in d["fehler"]
    s, d, _ = rufe(srv, "POST", f"/api/registrierungen/{n1}/freigeben", {"kennung": "eins"}, kopf=k)
    assert s == 200 and d["adresse"] == "https://eins.scout.example.de"
    assert Client(app.server_address[1], host="eins.scout.example.de").anmelden(GUT["name"], GUT["passwort"])("GET", "/api/ich")[0] == 200
    assert rufe(srv, "POST", f"/api/registrierungen/{n2}/ablehnen", {}, kopf=k)[0] == 400                 # ohne Bestätigung
    assert rufe(srv, "POST", f"/api/registrierungen/{n2}/ablehnen", {"bestaetigt": True}, kopf=k)[0] == 200
    assert "zwei@example.de" not in rufe(srv, "GET", "/betrieb", kopf=k)[1]
    a = aktionen(srv)
    assert ("Chef", "freigeschaltet", f"Nr. {n1} → eins") in a and ("Chef", "abgelehnt", f"Nr. {n2}") in a
    assert "example.de" not in str(a) and "Zwei" not in str(a)                                         # abgelehnt heißt gelöscht, auch hier


def test_protokoll_nur_anfuegbar(srv):
    con = sqlite3.connect(srv.kontext.plattform.pfad)
    try:
        for sql in ("UPDATE protokoll SET wer='x'", "DELETE FROM protokoll"):
            with pytest.raises(sqlite3.IntegrityError, match="nur anfügbar"):
                con.execute(sql)
    finally:
        con.close()


def test_migration_von_v2_mit_altbestand(grund, tmp_path, monkeypatch):
    p = Plattform(grund, tmp_path)
    with monkeypatch.context() as m:
        m.setattr(plattform, "SCHEMA", 2)
        con = sqlite3.connect(tmp_path / "alt.sqlite", isolation_level=None)
        p._schritte(con)
        con.execute("INSERT INTO kunden VALUES ('firma-a', 'Firma A', 'aktiv', 'T1', '2026-12-01T10:00:00', '2026-12-01T10:00:00')")
        con.execute("INSERT INTO hostnamen VALUES ('a.test', 'firma-a')")
        con.close()
    p.wurzel.mkdir(exist_ok=True)
    shutil.copy(tmp_path / "alt.sqlite", p.pfad)
    assert p.kunden()["firma-a"]["tarif"] == "T1" and p.bedienter_mandant("a.test") == ("firma-a", False) and p.protokoll() == []
    assert len(list((p.wurzel / plattform.SICHERUNGEN).glob(f"*vor-v{plattform.SCHEMA}*"))) == 1
    p.kunden()
    assert len(list((p.wurzel / plattform.SICHERUNGEN).glob(f"*vor-v{plattform.SCHEMA}*"))) == 1                            # zweites Öffnen: nichts zu tun


def test_kein_start_ohne_zugang_und_passwortregeln(grund, tmp_path):
    with pytest.raises(betrieb.BetriebFehler, match="zugang NAME"):
        starte_betrieb(grund, tmp_path, port=0)
    z = betrieb.Zugaenge(Plattform(grund, tmp_path))
    for name, pw in (("Chef", "zu-kurz"), ("", PW), ("C\x00ef", PW)):
        with pytest.raises(betrieb.BetriebFehler):
            z.setzen(name, pw, "Test")
    assert z.namen() == [] and COOKIE != "scout_sitzung"


def test_kommandozeile(cfg, tmp_path):
    cfg["mandanten"] = {"ordner": str(tmp_path / "mandanten")}
    mandanten.anlegen(cfg, tmp_path, "firma-a", "Firma A", "https://a.test")
    p = Plattform(cfg, tmp_path)
    p.abgleich()
    r = _scout(cfg, tmp_path, "betrieb", "sperren", "firma-a")
    assert r.returncode == 0 and p.kunden()["firma-a"]["status"] == GESPERRT, r.stderr
    r = _scout(cfg, tmp_path, "betrieb", "sperren", "firma-a")
    assert r.returncode == 1 and "gesperrt" in r.stderr and "Traceback" not in r.stderr
    assert "Kommandozeile" in (t := _scout(cfg, tmp_path, "betrieb", "protokoll").stdout) and "firma-a" in t
    r = _scout(cfg, tmp_path, "betrieb")
    assert r.returncode == 1 and "zugang NAME" in r.stderr


def test_systemd_dienst():
    text = (BASIS / "betrieb" / "systemd" / "wohnmobil-scout-betrieb.service").read_text(encoding="utf-8")
    assert "ExecStart=/opt/wohnmobil-scout/.venv/bin/python scout.py betrieb\n" in text and "8775" not in text
    assert "8785" not in (BASIS / "betrieb" / "Caddyfile").read_text(encoding="utf-8")                     # nie öffentlich
    assert reg.STANDARD["port"] != betrieb.STANDARD["port"]
