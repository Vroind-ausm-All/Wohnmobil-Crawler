"""P8b-02 (ADR-074): Kundenverzeichnis und Mandanten zur Laufzeit – neuer Mandant ohne Neustart, Bestand unverändert übernommen."""
from __future__ import annotations

import copy
import logging
import os
import sqlite3
import stat as statmod
import threading
from pathlib import Path

import pytest
import yaml

from tests.test_cli import _scout
from tests.test_handy import Client
from wmscout import app, mandanten, plattform
from wmscout.app import erstelle_server_mandanten
from wmscout.mandanten import MandantenFehler
from wmscout.plattform import AKTIV, WARTET, Plattform


@pytest.fixture
def grund(cfg, tmp_path):
    c = copy.deepcopy(cfg)
    c["mandanten"] = {"ordner": str(tmp_path / "mandanten")}
    return c


@pytest.fixture
def p(grund, tmp_path):
    """Altbestand: zwei Mandantenordner wie vor P8b-02, noch keine Plattform-Datenbank."""
    for k in "ab":
        mandanten.anlegen(grund, tmp_path, f"firma-{k}", f"Firma {k.upper()}", f"https://{k}.test")
    return Plattform(grund, tmp_path)


@pytest.fixture
def server(p, grund, tmp_path):
    srv = erstelle_server_mandanten(grund, tmp_path, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def ruf(srv, host):
    """200: ein Mandant hat geantwortet (ohne Nutzer verweist er aufs Anlegen); 403: Hostname abgewiesen, kein Mandant beteiligt."""
    s, d, _ = Client(srv.server_address[1], host=host)("GET", "/api/ich")
    if "Zugriff von außen erst" in str(d):
        return 200
    assert "Dieser Hostname ist nicht freigegeben" in str(d) and "firma" not in str(d)
    return s


def hosts(p):
    con = sqlite3.connect(p.pfad)
    try:
        return dict(con.execute("SELECT host, kennung FROM hostnamen"))
    finally:
        con.close()


def dateien(wurzel):
    return {str(f.relative_to(wurzel)): f.read_bytes() for f in sorted(wurzel.rglob("*")) if f.is_file() and not f.name.startswith("plattform")}


def sicherungen(p):
    o = p.wurzel / plattform.SICHERUNGEN
    return sorted(x.name for x in o.iterdir()) if o.is_dir() else []


def yaml_aendern(p, kennung, **neu):
    pfad = p.wurzel / kennung / "mandant.yaml"
    pfad.write_text(yaml.safe_dump({**yaml.safe_load(pfad.read_text(encoding="utf-8")), **neu}, allow_unicode=True), encoding="utf-8")


# ---------------------------------------------------------------- Übernahme des Bestands
def test_bestand_wird_uebernommen_ohne_die_ordner_zu_aendern(p):
    vorher = dateien(p.wurzel)
    assert p.kunden() == {} and not p.pfad.exists()                               # Lesen legt nichts an
    assert p.abgleich()["neu"] == ["firma-a", "firma-b"]
    assert dateien(p.wurzel) == vorher
    assert {k: (v["name"], v["status"]) for k, v in p.kunden().items()} == {"firma-a": ("Firma A", AKTIV), "firma-b": ("Firma B", AKTIV)}
    assert hosts(p) == {"a.test": "firma-a", "b.test": "firma-b"}
    if os.name == "posix":
        assert statmod.S_IMODE(p.pfad.stat().st_mode) == 0o600
    p.status_setzen("firma-b", WARTET)
    roh = p.pfad.read_bytes()
    assert p.abgleich() == {"neu": [], "geaendert": [], "ohne_ordner": [], "fehler": {}}
    assert p.pfad.read_bytes() == roh and sicherungen(p) == []                    # idempotent; der Status bleibt
    assert mandanten.kennungen(p.cfg, p.basis) == ["firma-a", "firma-b"]


def test_geaenderte_adresse_und_fehlender_ordner_mit_sicherung(p):
    p.abgleich()
    p.zustimmung_merken("firma-b", "agb", "1.0", "Bert")
    yaml_aendern(p, "firma-a", name="Neu A", app={"oeffentliche_url": "https://neu.test"})
    assert p.abgleich()["geaendert"] == ["firma-a"] and hosts(p) == {"neu.test": "firma-a", "b.test": "firma-b"}
    alt = sqlite3.connect(p.wurzel / plattform.SICHERUNGEN / sicherungen(p)[0])
    assert dict(alt.execute("SELECT host, kennung FROM hostnamen")) == {"a.test": "firma-a", "b.test": "firma-b"}
    alt.close()
    (p.wurzel / "firma-b").rename(p.basis / "weg")
    assert p.abgleich()["ohne_ordner"] == ["firma-b"] and hosts(p) == {"neu.test": "firma-a"}
    assert p.zustimmungen("firma-b")[0]["version"] == "1.0"                       # Eintrag und Zustimmung bleiben
    with pytest.raises(MandantenFehler, match="schon vergeben"):
        p.anlegen("firma-b", "Andere Firma", "https://x.test")
    p.anlegen("firma-c", "C", "https://b.test")                                   # Hostname ist wieder frei
    (p.basis / "weg").rename(p.wurzel / "firma-b")
    with pytest.raises(MandantenFehler, match="nur einmal"):
        p.abgleich()


def test_hostnamen_tauschen(p):
    p.abgleich()
    yaml_aendern(p, "firma-a", app={"oeffentliche_url": "https://b.test"})
    yaml_aendern(p, "firma-b", app={"oeffentliche_url": "https://a.test"})
    p.abgleich()
    assert hosts(p) == {"b.test": "firma-a", "a.test": "firma-b"}


# ---------------------------------------------------------------- Schema
def test_migration_sichert_vorher_und_ist_atomar(p, monkeypatch):
    p.abgleich()
    alt = plattform.SCHEMA
    neu = alt + 1
    monkeypatch.setattr(plattform, "SCHEMA", neu)
    monkeypatch.setitem(plattform.SCHRITTE, neu, ("ALTER TABLE kunden ADD COLUMN neu TEXT", "KEIN SQL"))
    with pytest.raises(MandantenFehler):
        p.kunden()
    con = sqlite3.connect(p.pfad)
    assert con.execute("PRAGMA user_version").fetchone()[0] == alt and "neu" not in [r[1] for r in con.execute("PRAGMA table_info(kunden)")]
    con.close()
    monkeypatch.setitem(plattform.SCHRITTE, neu, ("ALTER TABLE kunden ADD COLUMN neu TEXT",))
    assert p.kunden()["firma-a"]["neu"] is None and len(p.kunden()) == 2          # zweites Öffnen migriert nicht erneut
    assert len([s for s in sicherungen(p) if f"vor-v{neu}" in s]) == 2                 # je Versuch eine
    monkeypatch.setattr(plattform, "SCHEMA", alt)
    with pytest.raises(MandantenFehler, match="aktualisieren"):
        p.kunden()


@pytest.mark.parametrize("inhalt", [b"kein sqlite" * 100, b""], ids=["defekt", "leer"])
def test_beschaedigte_oder_leere_datei_wird_gemeldet_nicht_ersetzt(p, inhalt):
    p.pfad.write_bytes(inhalt)
    with pytest.raises(MandantenFehler, match="plattform.sqlite"):
        p.abgleich()
    assert p.pfad.read_bytes() == inhalt


# ---------------------------------------------------------------- Anlegen
def test_anlegen_ganz_oder_gar_nicht(p, monkeypatch):
    for kennung, url, text in (("firma-c", "https://A.test", "nur einmal"), ("firma-a", "https://c.test", "gibt es schon"),
                               ("../x", "https://c.test", "Kennung"), ("firma-c", "http://c.test", "https")):
        with pytest.raises(MandantenFehler, match=text):
            p.anlegen(kennung, "C", url)
    with pytest.raises(MandantenFehler, match="Status"):
        p.anlegen("firma-c", "C", "https://c.test", status="vielleicht")

    def voll(*a, **k):
        raise OSError("Platte voll")
    with monkeypatch.context() as m:
        m.setattr(mandanten, "anlegen", voll)
        with pytest.raises(MandantenFehler, match="Platte voll"):
            p.anlegen("firma-c", "C", "https://c.test")
    assert set(p.kunden()) == {"firma-a", "firma-b"} and not (p.wurzel / "firma-c").exists()
    echt = Path.write_text

    def halb(self, text, **k):                                                    # Datei ist offen, dann ist die Platte voll (QA H1)
        echt(self, "", **k)
        raise OSError("Platte voll")
    with monkeypatch.context() as m:
        m.setattr(Path, "write_text", halb)
        with pytest.raises(MandantenFehler, match="Platte voll"):
            p.anlegen("firma-c", "C", "https://c.test")
    assert set(p.kunden()) == {"firma-a", "firma-b"} and mandanten.alle(p.cfg, p.basis)              # Start weiter möglich
    p.anlegen("firma-c", "C", "https://c.test")
    assert hosts(p)["c.test"] == "firma-c"


def test_abbruch_beim_anlegen_schaltet_niemanden_frei(p, monkeypatch):
    """QA H2: Prozess stirbt nach dem Schreiben des Ordners, vor dem letzten Eintrag."""
    echt = mandanten.anlegen

    def stirbt(*a):
        echt(*a)
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(mandanten, "anlegen", stirbt)
        with pytest.raises(KeyboardInterrupt):
            p.anlegen("firma-c", "C", "https://c.test", status=WARTET)
    assert "nicht abgeschlossen" in p.abgleich()["fehler"]["firma-c"]
    assert p.kunden()["firma-c"]["status"] == plattform.ANLAGE and p.bedienter_mandant("c.test") is None
    with pytest.raises(MandantenFehler, match="anderen Adresse"):
        p.anlegen("firma-c", "C", "https://d.test", status=WARTET)
    p.anlegen("firma-c", "C", "https://c.test", status=WARTET)
    assert p.kunden()["firma-c"]["status"] == WARTET and hosts(p)["c.test"] == "firma-c"


@pytest.mark.parametrize("inhalt", ["app: [kaputt", "app: text", "app: {erlaubte_hosts: 5}", "app: {oeffentliche_url: 5}", "name: A"])
def test_kaputter_mandant_verhindert_anlegen_nicht_und_behaelt_seinen_hostnamen(p, inhalt):
    p.abgleich()
    (p.wurzel / "firma-a" / "mandant.yaml").write_text(inhalt, encoding="utf-8")
    with pytest.raises(MandantenFehler):                                          # Start: verständliche Meldung statt Traceback
        p.abgleich()
    p.anlegen("firma-c", "C", "https://c.test")
    assert hosts(p) == {"a.test": "firma-a", "b.test": "firma-b", "c.test": "firma-c"}
    with pytest.raises(MandantenFehler, match="nur einmal"):
        p.anlegen("firma-d", "D", "https://a.test")


def test_gleichzeitig_anlegen_nur_einer_bekommt_den_hostnamen(p):
    ergebnisse = []

    def los(i):
        try:
            p.anlegen(f"neu-{i}", "N", "https://n.test")
            ergebnisse.append("ok")
        except MandantenFehler:
            ergebnisse.append("nein")
    t = [threading.Thread(target=los, args=(i,)) for i in range(5)]
    [x.start() for x in t]
    [x.join(60) for x in t]
    assert sorted(ergebnisse) == ["nein"] * 4 + ["ok"]
    assert len([k for k in mandanten.kennungen(p.cfg, p.basis) if k.startswith("neu-")]) == 1


def test_abgleich_waehrend_des_anlegens_nimmt_keinen_hostnamen_weg(p):
    p.abgleich()
    halt = threading.Event()

    def dauernd():
        while not halt.is_set():
            p.abgleich(streng=False)
    t = threading.Thread(target=dauernd)
    t.start()
    try:
        for i in range(15):
            p.anlegen(f"neu-{i}", "N", f"https://n{i}.test")
    finally:
        halt.set()
        t.join(60)
    assert set(hosts(p)) == {"a.test", "b.test", *(f"n{i}.test" for i in range(15))} and sicherungen(p) == []


# ---------------------------------------------------------------- Laufender Server
def test_neuer_mandant_sofort_erreichbar_und_getrennt(server, p):
    assert ruf(server, "c.test") == 403 and ruf(server, "a.test") == 200
    gestartet = []
    server.wahl.bei_neu = lambda k, s: gestartet.append(k.cfg["mandant"]["kennung"])
    p.anlegen("firma-c", "Firma C", "https://c.test")
    assert ruf(server, "c.test") == 200 and ruf(server, "c.test") == 200 and gestartet == ["firma-c"]
    server.mandanten["firma-c"][0].team.nutzer_anlegen("Carla", "sicher1234", "inhaber")
    port = server.server_address[1]
    Client(port, host="c.test").anmelden("Carla")
    server.mandanten["firma-a"][0].team.nutzer_anlegen("Anna", "sicher1234", "inhaber")
    assert Client(port, host="a.test")("POST", "/api/login", {"name": "Carla", "passwort": "sicher1234"})[0] == 401
    assert (p.wurzel / "firma-c" / "daten" / "anzeigen.sqlite").is_file()
    assert ruf(server, "unbekannt.test") == 403 and ruf(server, "' OR 1=1 --") == 403


def test_gleichzeitige_erste_aufrufe_oeffnen_genau_einmal(server, p, monkeypatch):
    p.anlegen("firma-c", "Firma C", "https://c.test")
    echt, geoeffnet = app._kontext, []

    def zaehle(*a):
        geoeffnet.append(1)
        return echt(*a)
    monkeypatch.setattr(app, "_kontext", zaehle)
    antworten = []
    t = [threading.Thread(target=lambda: antworten.append(ruf(server, "c.test"))) for _ in range(8)]
    [x.start() for x in t]
    [x.join(60) for x in t]
    assert antworten == [200] * 8 and len(geoeffnet) == 1


def test_nur_aktive_werden_bedient(server, p, grund, tmp_path):
    p.anlegen("firma-c", "Firma C", "https://c.test", status=WARTET)
    assert ruf(server, "c.test") == 403 and "firma-c" not in server.mandanten
    p.status_setzen("firma-c", AKTIV)
    assert ruf(server, "c.test") == 200                                           # Freischalten wirkt ohne Neustart
    p.status_setzen("firma-b", WARTET)
    srv = erstelle_server_mandanten(grund, tmp_path, port=0)
    try:
        assert set(srv.mandanten) == {"firma-a", "firma-c"}
    finally:
        srv.server_close()
    with pytest.raises(MandantenFehler, match="nicht aktiv"):
        erstelle_server_mandanten(grund, tmp_path, port=0, lokal="firma-b")


def test_fehlerhafter_neuer_mandant_stoert_die_anderen_nicht(server, p):
    p.anlegen("firma-c", "Firma C", "https://c.test")
    pfad = p.wurzel / "firma-c" / "mandant.yaml"
    gut = pfad.read_text(encoding="utf-8")
    pfad.write_text("app: [kaputt", encoding="utf-8")
    assert ruf(server, "c.test") == 403 and ruf(server, "a.test") == 200
    pfad.write_text(gut, encoding="utf-8")
    assert ruf(server, "c.test") == 403                                           # Pause: nicht bei jeder Anfrage neu versuchen
    server.wahl._pause.clear()
    assert ruf(server, "c.test") == 200


def test_fremder_hostname_in_mandant_yaml_uebernimmt_nichts(server, p):
    p.anlegen("firma-c", "Firma C", "https://c.test")
    yaml_aendern(p, "firma-c", app={"oeffentliche_url": "https://c.test", "erlaubte_hosts": ["a.test"]})
    assert ruf(server, "c.test") == 200 and ruf(server, "a.test") == 200
    assert server.wahl("a.test") is server.mandanten["firma-a"][0]


@pytest.mark.parametrize("ordner_weg", [True, False])
def test_neu_vergebene_adresse_landet_nie_beim_alten_mandanten(server, p, ordner_weg):
    """QA K1: firma-a ist geöffnet, ihre Adresse geht an firma-c."""
    server.mandanten["firma-a"][0].team.nutzer_anlegen("Anna", "sicher1234", "inhaber")
    if ordner_weg:
        (p.wurzel / "firma-a" / "mandant.yaml").unlink()
    else:
        yaml_aendern(p, "firma-a", app={"oeffentliche_url": "https://umzug.test"})
    p.anlegen("firma-c", "Firma C", "https://a.test")
    s, _, _ = Client(server.server_address[1], host="a.test")("POST", "/api/login", {"name": "Anna", "passwort": "sicher1234"})
    assert s != 200 and server.wahl("a.test") is server.mandanten["firma-c"][0]
    assert ruf(server, "umzug.test") == 403                                       # neue Adresse eines offenen Mandanten: nach Neustart


def test_statuswechsel_wirkt_sofort(server, p):
    p.status_setzen("firma-a", WARTET)
    assert ruf(server, "a.test") == 403 and ruf(server, "b.test") == 200
    alt = server.mandanten["firma-a"][0]
    p.status_setzen("firma-a", AKTIV)
    assert ruf(server, "a.test") == 200 and server.wahl("a.test") is alt          # kein zweiter Kontext


def test_gesperrte_oder_fehlende_datenbank_haelt_offene_mandanten_nicht_an(server, p):
    con = sqlite3.connect(p.pfad, isolation_level=None)
    con.execute("BEGIN EXCLUSIVE")
    try:
        assert ruf(server, "a.test") == 200 and ruf(server, "c.test") == 403
    finally:
        con.close()
    p.pfad.rename(p.wurzel / "weg.sqlite")
    assert ruf(server, "a.test") == 200 and not p.pfad.exists()                   # eine Anfrage legt kein leeres Verzeichnis an


def test_adresse_mit_grossbuchstaben(server, p):
    p.anlegen("firma-c", "Firma C", "https://Neu.Test")
    assert ruf(server, "neu.test") == 200 and ruf(server, "NEU.test") == 200


def test_fehlgeschlagenes_oeffnen_hinterlaesst_nichts(server, p, monkeypatch):
    p.anlegen("firma-c", "Firma C", "https://c.test")
    yaml_aendern(p, "firma-c", team={"reservierung_tage": "viele"})
    vorher, offen = len(logging.getLogger("scout").handlers), []
    echt = app.Datenbank
    monkeypatch.setattr(app, "Datenbank", lambda *a, **k: offen.append(echt(*a, **k)) or offen[-1])
    for _ in range(3):
        server.wahl._pause.clear()
        assert ruf(server, "c.test") == 403
    assert len(logging.getLogger("scout").handlers) == vorher and len(offen) == 3
    for db in offen:
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            db.con.execute("SELECT 1")


def test_fehler_der_auto_suche_verhindert_die_antwort_nicht(server, p):
    p.anlegen("firma-c", "Firma C", "https://c.test")
    yaml_aendern(p, "firma-c", app={"oeffentliche_url": "https://c.test", "auto_suche_stunden": "alle 3"})
    server.wahl.bei_neu = lambda k, s: app.AutoSuche(k.cfg, s)
    assert ruf(server, "c.test") == 200


def test_meldungen_anderer_mandanten_erscheinen_nicht_im_suchlauf(server, p):
    lauf = server.mandanten["firma-a"][1]
    lauf.stand["laeuft"] = True

    def eigener():
        lauf.thread = threading.current_thread()
        logging.getLogger("scout").warning("eigene Meldung")
    t = threading.Thread(target=eigener)
    t.start()
    t.join(10)
    logging.getLogger("scout").warning("Mandant „geheimkunde“ geöffnet")
    lauf.stand["laeuft"] = False
    assert lauf.stand["meldung"] == "eigene Meldung"


# ---------------------------------------------------------------- Kommandozeile
def test_cli(grund, tmp_path):
    for k in "ab":
        r = _scout(grund, tmp_path, "mandant", "anlegen", f"firma-{k}", "--url", f"https://{k}.test")
        assert r.returncode == 0 and "ohne Neustart" in r.stdout, r.stderr
    r = _scout(grund, tmp_path, "mandant", "anlegen", "firma-c", "--url", "https://a.test")
    assert r.returncode != 0 and "gehört schon zu" in r.stderr and "Traceback" not in r.stderr
    r = _scout(grund, tmp_path, "mandant", "liste")
    assert r.returncode == 0 and r.stdout.count("aktiv") == 2
    r = _scout(grund, tmp_path, "mandant", "abgleich")
    assert r.returncode == 0 and "neu – · geändert –" in r.stdout, r.stderr
    r = _scout(grund, tmp_path, "--mandant", "firma-a", "nutzer", "anlegen", "Anna", "--rolle", "inhaber",
               umgebung={"SCOUT_NEUES_PASSWORT": "sicher1234"})
    assert r.returncode == 0, r.stderr
    r = _scout(grund, tmp_path, "sichern", "--alle-mandanten")
    wurzel = tmp_path / "mandanten"
    assert r.returncode == 0 and "firma-b: noch keine Daten" in r.stdout, r.stderr
    assert list((wurzel / plattform.SICHERUNGEN).glob("plattform-sicherung-*.sqlite"))
    assert list((wurzel / "firma-a" / "daten" / "sicherungen").glob("anzeigen-sicherung-*.sqlite"))
    (wurzel / "firma-b" / "mandant.yaml").write_text("app: [kaputt", encoding="utf-8")
    r = _scout(grund, tmp_path, "sichern", "--alle-mandanten")
    assert r.returncode == 1 and "firma-b: Sicherung fehlgeschlagen" in r.stderr and "firma-a: " in r.stdout
