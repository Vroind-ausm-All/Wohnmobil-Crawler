"""P8b-08, P8c-01, P8c-02 (ADR-080): Lebenszyklus eines Kunden, Kündigung, Export, Löschung, Auskunft nach Art. 15, Tarife.

GRENZE: Mailversand und systemd sind nicht beteiligt; geprüft werden Warteschlange und Aufruf der Wartung.
"""
# ruff: noqa: F811 – Fixtures aus anderen Testmodulen werden importiert und als Parameter genutzt
from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import sqlite3
import urllib.error
import urllib.request
import zipfile
from datetime import date, timedelta

import pytest

from tests.test_betrieb import anmelden, antrag, app, grund, srv, starte, uhr  # noqa: F401 – Fixtures
from tests.test_cli import _scout
from tests.test_handy import Client
from tests.test_portal import GUELTIG, anfrage, formular, foto, rufe
from tests.test_registrierung import GUT, pcfg  # noqa: F401 – Fixture
from wmscout import auskunft, betrieb, export, kontomail, mandanten, plattform, tarife
from wmscout.datenbank import Datenbank
from wmscout.lebenszyklus import KundenKonto, Kontingent, Lebenszyklus, LebenszyklusFehler
from wmscout.lebenszyklus import einstellungen as fristen
from wmscout.mandanten import MandantenFehler
from wmscout.plattform import (AKTIV, GEKUENDIGT, GELOESCHT, GESPERRT, STATUS, TEST, UEBERFAELLIG, UEBERGAENGE, Plattform, StatusKonflikt)
from wmscout.web.portal import erstelle_portal

HEUTE = date(2027, 1, 10)
VA = {"art": "Alkoven", "marke": "Knaus", "ez_jahr": "2014", "km": "90000", "preisvorstellung": "31000", "name": "Erika Beispiel",
      "telefon": "0170 1234567", "email": "erika@example.de", "plz": "10115", "einwilligung": True, "kanal": "telefon"}


class Kalender:
    def __init__(self, tag=HEUTE):
        self.tag = tag

    def __call__(self):
        return self.tag

    def weiter(self, tage):
        self.tag += timedelta(days=tage)


@pytest.fixture
def heute():
    return Kalender()


@pytest.fixture
def leben(grund, tmp_path, heute):
    grund["kunden"] = {"test_tage": 30, "zahlungsfrist_tage": 14, "kuendigungsfrist_tage": 14, "loeschen_nach_tagen": 30}
    p = Plattform(grund, tmp_path)
    p.abgleich()
    return Lebenszyklus(p, heute)


def status(leben, kennung="firma-a"):
    return leben.plattform.kunde(kennung)["status"]


def aktionen(leben, kennung="firma-a"):
    return [(z["wer"], z["aktion"]) for z in reversed(leben.plattform.protokoll()) if (z["objekt"] or "").startswith(kennung)]


def beenden(leben, heute, kennung="firma-a"):
    """Kündigen und bis nach der Nur-Lesen-Zeit warten: Die Löschung ist fällig."""
    leben.kuendigen(kennung, "Chef", heute().isoformat(), sofort=True)
    heute.weiter(1)
    leben.wartung()
    heute.weiter(31)


# ---------------------------------------------------------------- Übergänge und Fristen
def test_nur_erlaubte_uebergaenge(leben):
    p = leben.plattform
    for von in STATUS:
        for nach in STATUS:
            p.status_setzen("firma-a", von)
            if nach in UEBERGAENGE[von]:
                p.wechseln("firma-a", von, nach, "Test")
                assert status(leben) == nach
            else:
                with pytest.raises(MandantenFehler):
                    p.wechseln("firma-a", von, nach, "Test")
                assert status(leben) == von
    assert UEBERGAENGE[GELOESCHT] == () and set(UEBERGAENGE) == set(STATUS)


def test_testzeit_bis_kuendigung_und_loeschung_faellig(leben, heute):
    p = leben.plattform
    with p.db(schreiben=True) as con:
        p.aendern(con, "firma-a", **leben.beginn())
    assert status(leben) == TEST and p.kunde("firma-a")["frist"] == "2027-02-09" and p.bedienter_mandant("a.test") == ("firma-a", False)
    heute.weiter(30)                                                                                   # letzter Tag gilt noch
    assert leben.wartung() == {"gewechselt": [], "loeschen": [], "fehler": []}
    heute.weiter(1)
    assert leben.wartung()["gewechselt"] == [("firma-a", TEST, GEKUENDIGT)]
    k = p.kunde("firma-a")
    assert k["ende_am"] == "2027-02-09" and k["frist"] == "2027-03-12" and p.bedienter_mandant("a.test") == ("firma-a", True)
    with pytest.raises(LebenszyklusFehler, match="12.03.2027"):
        leben.loeschen("firma-a", "Chef")
    heute.weiter(30)
    assert leben.wartung()["loeschen"] == []
    heute.weiter(1)
    assert leben.wartung() == {"gewechselt": [], "loeschen": ["firma-a"], "fehler": []} and status(leben) == GEKUENDIGT      # nie automatisch
    assert (p.wurzel / "firma-a" / "mandant.yaml").exists() and aktionen(leben) == [("automatisch", "test_abgelaufen")]
    assert status(leben, "firma-b") == AKTIV                                                           # Bestandskunden bleiben, wie sie sind


def test_zahlungsverzug_und_zahlung(leben, heute):
    p = leben.plattform
    assert leben.aktion("firma-a", "ueberfaellig", "Chef") == UEBERFAELLIG and p.bedienter_mandant("a.test") == ("firma-a", False)
    assert leben.aktion("firma-a", "aktivieren", "Chef") == AKTIV and p.kunde("firma-a")["frist"] is None
    leben.aktion("firma-a", "ueberfaellig", "Chef")
    heute.weiter(15)
    assert leben.wartung()["gewechselt"] == [("firma-a", UEBERFAELLIG, GESPERRT)] and p.bedienter_mandant("a.test") == ("firma-a", True)
    assert leben.wartung()["gewechselt"] == []                                                         # zweiter Lauf: nichts zu tun
    with pytest.raises(StatusKonflikt):
        leben.aktion("firma-a", "ueberfaellig", "Chef")
    assert leben.aktion("firma-a", "entsperren", "Chef") == AKTIV
    assert aktionen(leben) == [("Chef", "ueberfaellig"), ("Chef", "aktiviert"), ("Chef", "ueberfaellig"), ("automatisch", "zahlungsfrist_abgelaufen"),
                               ("Chef", "entsperrt")]


def test_sperre_in_der_testzeit_verlaengert_sie_nicht(leben, heute):
    p = leben.plattform
    with p.db(schreiben=True) as con:
        p.aendern(con, "firma-a", **leben.beginn())
    leben.aktion("firma-a", "sperren", "Chef")
    assert leben.aktion("firma-a", "entsperren", "Chef") == TEST and p.kunde("firma-a")["frist"] == "2027-02-09"


def test_kuendigung_mit_frist_und_ruecknahme(leben, heute):
    p = leben.plattform
    konto = KundenKonto(p, "firma-a", heute)
    for ende in ("2027-01-23", "quatsch", "", "2099-01-01"):
        with pytest.raises(LebenszyklusFehler):
            konto.kuendigen(ende or "x")
    assert konto.kuendigen("2027-01-24") == "2027-01-24" and status(leben) == AKTIV and "24.01.2027" in konto.hinweis()
    with pytest.raises(StatusKonflikt):
        konto.kuendigen("2027-02-24")
    konto.kuendigung_zuruecknehmen()
    with pytest.raises(StatusKonflikt):
        konto.kuendigung_zuruecknehmen()
    assert p.kunde("firma-a")["ende_am"] is None
    konto.kuendigen(None)
    heute.weiter(14)
    assert leben.wartung()["gewechselt"] == []                                                         # letzter Vertragstag
    heute.weiter(10)                                                                                   # Wartung lief länger nicht
    assert leben.wartung()["gewechselt"] == [("firma-a", AKTIV, GEKUENDIGT)] and p.kunde("firma-a")["frist"] == "2027-03-05"      # volle 30 Tage
    assert leben.aktion("firma-a", "aktivieren", "Chef") == AKTIV                                       # Vertrag wieder aufgenommen
    k = p.kunde("firma-a")
    assert k["ende_am"] is None and k["frist"] is None and leben.wartung()["gewechselt"] == []
    assert {w for w, _ in aktionen(leben)} == {"Kunde", "automatisch", "Chef"}


def test_wartung_ein_fehler_haelt_die_anderen_nicht_auf(leben, heute, monkeypatch):
    for k in "ab":
        leben.aktion(f"firma-{k}", "ueberfaellig", "Chef")
    heute.weiter(15)
    echt = leben.plattform.wechseln

    def wechseln(kennung, *a, **w):
        if kennung == "firma-a":
            raise MandantenFehler("belegt")
        return echt(kennung, *a, **w)
    monkeypatch.setattr(leben.plattform, "wechseln", wechseln)
    erg = leben.wartung()
    assert erg["fehler"] == ["firma-a"] and erg["gewechselt"] == [("firma-b", UEBERFAELLIG, GESPERRT)]


@pytest.mark.parametrize("kunden", [{"test_tage": -1}, {"test_tage": "30"}, {"test_tage": True}, {"fremd": 1}, [1]])
def test_falsche_fristen(kunden):
    with pytest.raises(LebenszyklusFehler):
        fristen({"kunden": kunden})


def test_migration_v3_auf_v4(grund, tmp_path, monkeypatch):
    p = Plattform(grund, tmp_path)
    with monkeypatch.context() as m:
        m.setattr(plattform, "SCHEMA", 3)
        p.abgleich()
        assert "frist" not in p.kunden()["firma-a"]
    k = p.kunden()["firma-a"]
    assert k["status"] == AKTIV and k["frist"] is None and k["ende_am"] is None and p.bedienter_mandant("a.test") == ("firma-a", False)
    p.kunden()
    assert len(list((p.wurzel / plattform.SICHERUNGEN).glob(f"*vor-v{plattform.SCHEMA}*"))) == 1


# ---------------------------------------------------------------- Löschen
def test_loeschen_entfernt_alles_und_nur_diesen_kunden(app, srv, grund, tmp_path, heute):
    r, k = srv.kontext.registrierungen, anmelden(srv)
    nr = antrag(srv, "eins@example.de", "Eins GmbH")
    rufe(srv, "POST", f"/api/registrierungen/{nr}/freigeben", {"kennung": "eins"}, kopf=k)
    port, p = app.server_address[1], srv.kontext.plattform
    c = Client(port, host="eins.scout.example.de").anmelden(GUT["name"], GUT["passwort"])
    assert c("POST", "/api/verkaufsanfrage", VA)[0] == 200
    mails = kontomail.Warteschlange(tmp_path)
    mails.einreihen("passwort", "mitarbeiter@example.de", {"name": "M", "firma": "Eins", "link": "https://x.test/#t"}, mandant="eins/passwort")
    mails.einreihen("einladung", "mitarbeiter@example.de", {"name": "M", "firma": "Eins", "link": "https://x.test/#t", "eingeladen_von": "A"}, mandant="eins")
    leben = Lebenszyklus(p, heute)
    leben.tag = heute.tag = date.today()
    beenden(leben, heute, "eins")
    if os.name == "nt":                                                                                 # offene Datenbank: erst App beenden, dann wiederholen
        with pytest.raises(LebenszyklusFehler, match="wiederholen"):
            leben.loeschen("eins", "Chef")
        assert p.bedienter_mandant("eins.scout.example.de") is None and p.kunde("eins")["geloescht_am"] is None
        kontext = app.mandanten["eins"][0]
        kontext.audit.con.close()
        kontext.db.con.close()
    assert leben.loeschen("eins", "Chef")["mail"] is True
    assert not (p.wurzel / "eins").exists() and not list(p.wurzel.glob("_geloescht*")) and (p.wurzel / "firma-a" / "mandant.yaml").exists()
    assert c("GET", "/api/ich")[0] in (400, 403, 404, 421) and p.bedienter_mandant("eins.scout.example.de") is None and "eins" not in p.hostnamen()
    with sqlite3.connect(p.pfad) as con:
        inhalt = "\n".join(con.iterdump())
    con.close()
    assert "eins@example.de" not in inhalt and "Eins GmbH" in inhalt and p.kunde("eins")["geloescht_am"] and p.zustimmungen("eins")     # Nachweis bleibt
    with sqlite3.connect(mails.pfad) as con:
        zeilen = con.execute("SELECT mandant, art, an FROM konto_mails").fetchall()
    con.close()
    assert ("_plattform", "geloescht", "eins@example.de") in zeilen and not [z for z in zeilen if z[0].startswith("eins")]
    betreff, text = kontomail.erstelle(tmp_path, "geloescht", {"name": "Anna", "firma": "Eins GmbH", "datum": "01.02.2027"})
    assert "gelöscht" in betreff and "Eins GmbH" in text
    with pytest.raises(LebenszyklusFehler):
        leben.loeschen("eins", "Chef")                                                                  # schon gelöscht
    with pytest.raises(MandantenFehler, match="schon vergeben"):
        p.anlegen("eins", "Neu", "https://neu.test")                                                     # Kennung nie wieder
    assert p.abgleich() == {"neu": [], "geaendert": [], "ohne_ordner": [], "fehler": []} or "eins" not in p.abgleich()["ohne_ordner"]
    assert r.liste() == [] and [b for b in betrieb.uebersicht(leben)][-1]["status"] == GELOESCHT


def test_abgebrochenes_loeschen_wird_fortgesetzt(leben, heute, monkeypatch):
    p = leben.plattform
    beenden(leben, heute)
    echt = shutil.rmtree
    monkeypatch.setattr(shutil, "rmtree", lambda *a, **w: (_ for _ in ()).throw(PermissionError("belegt")))
    with pytest.raises(LebenszyklusFehler, match="wiederholen"):
        leben.loeschen("firma-a", "Chef")
    assert status(leben) == GELOESCHT and p.bedienter_mandant("a.test") is None and leben.wartung()["loeschen"] == ["firma-a"]
    assert not (p.wurzel / "firma-a").exists() and mandanten.kennungen(p.cfg, p.basis) == ["firma-b"]
    monkeypatch.setattr(shutil, "rmtree", echt)
    leben.loeschen("firma-a", "Chef")
    assert not (p.wurzel / "_geloescht-firma-a").exists() and leben.wartung()["loeschen"] == []
    assert [a for _, a in aktionen(leben)][-2:] == ["loeschung_begonnen", "geloescht"]


def test_zurueckgespielter_ordner_wird_nicht_wieder_bedient(leben, heute):
    p = leben.plattform
    shutil.copytree(p.wurzel / "firma-a", p.basis / "kopie")
    beenden(leben, heute)
    leben.loeschen("firma-a", "Chef")
    shutil.copytree(p.basis / "kopie", p.wurzel / "firma-a")
    p.abgleich()
    assert status(leben) == GELOESCHT and p.bedienter_mandant("a.test") is None and "firma-a" not in p.hostnamen()


def test_kaufunterlagen_verhindern_unbemerktes_loeschen(leben, heute, tmp_path):
    p = leben.plattform
    m = mandanten.mandant_cfg(p.cfg, tmp_path, "firma-a")
    db = Datenbank(str(tmp_path / m["ausgabe"]["datenbank"]))
    db.con.execute("PRAGMA foreign_keys=OFF")
    db.con.execute("INSERT INTO ankaeufe (herkunft, besichtigung_id, kaufpreis, plan_json, erstellt_am) VALUES ('anfrage', 1, 20000, '{}', '2027-01-01')")
    db.con.commit()
    db.con.close()
    beenden(leben, heute)
    k = p.kunde("firma-a")
    assert leben.unterlagen_offen(k) and not leben.unterlagen_offen({**k, "export_am": "2027-01-20T10:00:00"})
    with pytest.raises(LebenszyklusFehler, match="Export"):
        leben.loeschen("firma-a", "Chef")
    assert status(leben) == GEKUENDIGT and (p.wurzel / "firma-a").exists()
    leben.loeschen("firma-a", "Chef", unterlagen_uebergeben=True)
    assert not (p.wurzel / "firma-a").exists()


@pytest.mark.parametrize("sql", [
    "INSERT INTO anzeigen (id, status) VALUES ('ka-1', 'gekauft')",
    "INSERT INTO besichtigungen (anzeige_id, status, endpreis, basis_json, erstellt_am) VALUES ('ka-1', 'abgeschlossen', 20000, '{}', '2026-01-01')"])
def test_kaeufe_ohne_ankaufsvorgang_zaehlen(leben, tmp_path, sql):
    """QA H3: Altbestand vor den Ankaufsvorgängen."""
    m = mandanten.mandant_cfg(leben.plattform.cfg, tmp_path, "firma-a")
    db = Datenbank(str(tmp_path / m["ausgabe"]["datenbank"]))
    assert not leben.unterlagen_offen(leben.plattform.kunde("firma-a"))
    db.con.execute(sql)
    db.con.commit()
    db.con.close()
    assert leben.unterlagen_offen(leben.plattform.kunde("firma-a"))


def test_export_vor_dem_nur_lesen_zaehlt_nicht(leben, heute):
    """QA H4: Bis zur Wartung konnte der Kunde noch kaufen."""
    p = leben.plattform
    leben.kuendigen("firma-a", "Chef", heute().isoformat(), sofort=True)
    heute.weiter(1)
    KundenKonto(p, "firma-a", heute).export_merken()
    assert p.kunde("firma-a")["export_am"]
    heute.weiter(10)
    leben.wartung()
    assert status(leben) == GEKUENDIGT and p.kunde("firma-a")["export_am"] is None


def test_ruecknahme_waehrend_der_wartung_gewinnt(leben, heute, monkeypatch):
    """QA M1"""
    p = leben.plattform
    leben.kuendigen("firma-a", "Chef", heute().isoformat(), sofort=True)
    heute.weiter(1)
    stand = p.kunden()
    leben.kuendigung_zuruecknehmen("firma-a", "Chef")
    monkeypatch.setattr(p, "kunden", lambda: stand)
    assert leben.wartung() == {"gewechselt": [], "loeschen": [], "fehler": []} and status(leben) == AKTIV


def test_verknuepfung_wird_nicht_geloescht(leben, heute, tmp_path):
    p = leben.plattform
    beenden(leben, heute)
    (p.wurzel / "firma-a").rename(tmp_path / "woanders")
    try:
        (p.wurzel / "firma-a").symlink_to(tmp_path / "woanders", target_is_directory=True)
    except OSError:
        pytest.skip("Verknüpfungen hier nicht erlaubt")
    with pytest.raises(LebenszyklusFehler, match="Verknüpfung"):
        leben.loeschen("firma-a", "Chef")
    assert (tmp_path / "woanders" / "mandant.yaml").exists() and status(leben) == GEKUENDIGT


# ---------------------------------------------------------------- App: Vertrag, Kündigung, Export
def lade(port, client, host="a.test", pfad="/api/konto/export"):
    r = urllib.request.Request(f"http://127.0.0.1:{port}{pfad}", headers={"Host": host, "Cookie": client.cookie})
    try:
        with urllib.request.urlopen(r, timeout=20) as a:
            return a.status, a.read(), a.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def test_export_vollstaendig_und_nur_eigene_daten(app, tmp_path):
    port, k = app.server_address[1], app.mandanten["firma-a"][0]
    anna, bert = Client(port, host="a.test").anmelden("Geheimname Anna"), Client(port, host="b.test").anmelden("Bert")
    bert("POST", "/api/verkaufsanfrage", {**VA, "name": "Fremde Person"})
    s, a, _ = anna("POST", "/api/verkaufsanfrage", {**VA, "beschreibung": "=HYPERLINK(\"x\")"})
    ordner = k.verkauf.foto_ordner / str(a["id"])
    ordner.mkdir(parents=True)
    (ordner / "bild.jpg").write_bytes(b"\xff\xd8bild")
    k.team.einladen("Neu", "mitarbeiter")
    s, roh, kopf = lade(port, anna)
    assert s == 200 and kopf["Content-Type"] == "application/zip" and "export-firma-a-" in kopf["Content-Disposition"] and kopf["Cache-Control"] == "no-store"
    z = zipfile.ZipFile(io.BytesIO(roh))
    assert z.testzip() is None
    db = k.db.con
    tabellen = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    drin = {n[6:-5] for n in z.namelist() if n.startswith("daten/") and n.endswith(".json")}
    assert tabellen - drin == export.OHNE_TABELLEN and drin <= tabellen
    for t in drin - {"audit"}:                                                                          # der Export selbst kommt ins Audit
        zeilen = json.loads(z.read(f"daten/{t}.json"))
        assert len(zeilen) == db.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0], t
        spalten = {r[1] for r in db.execute(f'PRAGMA table_info("{t}")')} - export.OHNE_SPALTEN.get(t, set())
        assert not zeilen or set(zeilen[0]) == spalten, t
        assert len(list(csv.reader(io.StringIO(z.read(f"daten/{t}.csv").decode("utf-8-sig")), delimiter=";"))) == len(zeilen) + 1, t
    alles = b"".join(z.read(n) for n in z.namelist())
    assert "Erika Beispiel".encode() in alles and b"Fremde Person" not in alles and b"scrypt" not in alles and b"passwort_hash" not in alles
    assert json.loads(z.read("daten/verkaufsanfragen.json"))[0]["beschreibung"].startswith("=HYP")
    assert "'=HYP" in z.read("daten/verkaufsanfragen.csv").decode("utf-8-sig")
    assert any(n.startswith("fotos/") and n.endswith("bild.jpg") for n in z.namelist()) and "LIESMICH.txt" in z.namelist()
    assert db.execute("SELECT COUNT(*) FROM audit WHERE aktion='export' AND status=200").fetchone()[0] == 1
    assert k.export_laeuft.acquire(timeout=5)                                                            # vermerkt nach dem Senden
    assert k.konto.stand()["export_am"] and not list((tmp_path / "mandanten" / "firma-a").rglob(".export-*"))      # keine Kopie bleibt liegen


def test_export_nur_inhaber_einer_nach_dem_anderen(app):
    port, k = app.server_address[1], app.mandanten["firma-a"][0]
    mia, anna = Client(port, host="a.test").anmelden("Mia"), Client(port, host="a.test").anmelden("Geheimname Anna")
    assert lade(port, mia)[0] == 403 and mia("GET", "/konto")[0] == 403 and mia("GET", "/auskunft?suche=x")[0] == 403
    assert mia("POST", "/api/konto/kuendigen", {"ende": "2027-05-01", "bestaetigt": True})[0] == 403
    ohne = Client(port, host="a.test")
    ohne.cookie = ""
    assert b"PK\x03\x04" not in lade(port, ohne)[1]
    k.export_laeuft.acquire()
    assert lade(port, anna)[0] == 429
    k.export_laeuft.release()
    assert lade(port, anna)[0] == 200
    assert k.export_laeuft.acquire(timeout=5)                                                            # wird nach dem Senden wieder frei
    k.export_laeuft.release()
    assert 'id="konto-hinweis"' not in mia("GET", "/")[1]


def test_kein_platz_kein_export(app, monkeypatch):
    port = app.server_address[1]
    anna = Client(port, host="a.test").anmelden("Geheimname Anna")
    monkeypatch.setattr(export.shutil, "disk_usage", lambda *a: type("P", (), {"free": 1000})())
    s, roh, _ = lade(port, anna)
    assert s == 409 and "Platz" in json.loads(roh)["fehler"]


def test_kuendigen_und_export_in_der_app_auch_gesperrt(app, srv):
    port, p, k = app.server_address[1], srv.kontext.plattform, app.mandanten["firma-a"][0]
    anna = Client(port, host="a.test").anmelden("Geheimname Anna")
    html = anna("GET", "/konto")[1]
    assert "Vertrag kündigen" in html and "Export herunterladen" in html and "Aktiv" in html
    p.wechseln("firma-a", AKTIV, GESPERRT, "Test")
    ende = k.konto.leben.fruehestes_ende()
    assert anna("POST", "/api/konto/kuendigen", {"ende": ende})[0] == 400                                # ohne Bestätigung
    assert anna("POST", "/api/konto/kuendigen", {"ende": date.today().isoformat(), "bestaetigt": True})[0] == 400          # Kündigungsfrist
    s, d, _ = anna("POST", "/api/konto/kuendigen", {"ende": ende, "bestaetigt": True})
    assert s == 200 and d["ende"] == ende and anna("POST", "/api/konto/kuendigen", {"ende": ende, "bestaetigt": True})[0] == 409
    assert "Kündigung zurücknehmen" in anna("GET", "/konto")[1] and 'id="konto-hinweis"' in anna("GET", "/")[1]
    assert lade(port, anna)[0] == 200 and anna("POST", "/api/notiz", {})[0] == 403
    assert anna("POST", "/api/konto/kuendigung-zurueck", {})[0] == 200
    assert not any("Anna" in f"{z['wer']}{z['objekt']}" for z in p.protokoll())                          # keine Namen von Mitarbeitern


def test_kunde_nimmt_kuendigung_des_betreibers_nicht_zurueck(app, srv):
    """QA H1"""
    p = srv.kontext.plattform
    anna = Client(app.server_address[1], host="a.test").anmelden("Geheimname Anna")
    srv.kontext.leben.kuendigen("firma-a", "Chef", date.today().isoformat(), sofort=True)
    html = anna("GET", "/konto")[1]
    assert 'id="zurueck"' not in html and "Der Anbieter hat den Vertrag gekündigt" in html
    assert anna("POST", "/api/konto/kuendigung-zurueck", {})[0] == 400 and p.kunde("firma-a")["ende_am"]
    srv.kontext.leben.kuendigung_zuruecknehmen("firma-a", "Chef")
    assert p.kunde("firma-a")["ende_am"] is None


def test_gekuendigter_kunde_liest_und_exportiert(app, srv):
    port, p = app.server_address[1], srv.kontext.plattform
    anna = Client(port, host="a.test").anmelden("Geheimname Anna")
    leben = Lebenszyklus(p, Kalender(date.today()))
    leben.kuendigen("firma-a", "Chef", date.today().isoformat(), sofort=True)
    assert anna("POST", "/api/einstellungen", {"werte": {"anschreiben.ort": "Bonn"}})[0] == 200           # bis Vertragsende unverändert
    leben.heute.weiter(1)
    leben.wartung()
    assert anna("GET", "/api/fahrzeuge")[0] == 200 and lade(port, anna)[0] == 200
    assert anna("POST", "/api/notiz", {})[1]["grund"] == "gesperrt" and "Beendet" in anna("GET", "/konto")[1]
    assert anna("POST", "/api/konto/kuendigen", {"ende": "2028-01-01", "bestaetigt": True})[0] == 409


# ---------------------------------------------------------------- Auskunft
def test_auskunft_zu_einer_person(app):
    port, k = app.server_address[1], app.mandanten["firma-a"][0]
    anna = Client(port, host="a.test").anmelden("Geheimname Anna")
    a = anna("POST", "/api/verkaufsanfrage", {**VA, "beschreibung": "<b>Gut</b>"})[1]
    zweite = anna("POST", "/api/verkaufsanfrage", {**VA, "name": "E. Beispiel", "telefon": "+49 170 1234567", "email": "ERIKA@example.de", "marke": "Hymer"})[1]
    anna("POST", "/api/verkaufsanfrage", {**VA, "name": "Erika Beispiel", "telefon": "0171 9999999", "email": "andere@example.de", "marke": "Dethleffs"})
    s, html, _ = anna("GET", f"/auskunft?suche={a['referenz'].lower()}")
    assert s == 200 and a["referenz"] in html and zweite["referenz"] in html and "Hymer" in html
    assert "andere@example.de" not in html and "Dethleffs" not in html                                   # gleicher Name genügt nicht
    assert "&lt;b&gt;Gut" in html and "Mehrere Einträge" in html and "Art. 15 DSGVO" in html
    assert "Geheimname" not in html and "Max-EK" not in html
    assert k.db.con.execute("SELECT COUNT(*) FROM audit WHERE aktion='auskunft' AND objekt=?", (f"anfrage:{a['id']}",)).fetchone()[0] == 1
    assert anna("GET", "/auskunft?suche=VA-1999-0001")[0] == 404 and anna("GET", "/auskunft")[0] == 404
    bert = Client(port, host="b.test").anmelden("Bert")
    assert bert("GET", f"/auskunft?suche={a['referenz']}")[0] == 404


def test_auskunft_ohne_interne_angaben_der_besichtigung(app):
    """QA H2: nur ausdrücklich benannte Felder; Kalkulation, Vermerke und unbekannte Felder nie."""
    k = app.mandanten["firma-a"][0]
    anna = Client(app.server_address[1], host="a.test").anmelden("Geheimname Anna")
    a = anna("POST", "/api/verkaufsanfrage", VA)[1]
    daten = {"anpassung": {"betrag": 1234, "grund": "Marge GEHEIM"}, "maengel": [{"key": "boden_weich", "stufe": "mittel", "betrag": 7777, "notiz": "GEHEIM"}],
             "fahrzeug": {"fin": "WF0XXX"}, "vertragsdaten": {"anschrift": "Weg 5", "preis": 7778}, "neues_feld": "GEHEIM"}
    protokoll = {"begruendung_unvollstaendig": "GEHEIM", "abgeschlossen_von": "Geheimname Anna", "ergebnis": {"max_ek": 7779}, "bemerkung": "zwei Schlüssel",
                 "verkaeufer": {"name": "Erika Beispiel", "extra": "GEHEIM"}, "unterschrift_verkaeufer": "data:image/png;base64,AAAA"}
    k.db.con.execute("INSERT INTO besichtigungen (anfrage_id, anzeige_id, status, endpreis, daten_json, protokoll_json, basis_json, erstellt_am) "
                     "VALUES (?, '', 'abgeschlossen', 20000, ?, ?, '{\"max_ek\": 7779}', '2027-01-01')", (a["id"], json.dumps(daten), json.dumps(protokoll)))
    k.db.con.commit()
    html = anna("GET", f"/auskunft?suche={a['referenz']}")[1]
    for drin in ("WF0XXX", "Weg 5", "zwei Schlüssel", "boden weich (mittel)", "20000", "Unterschrift des Verkäufers"):
        assert drin in html, drin
    for nie in ("GEHEIM", "Geheimname", "1234<", "777", "base64"):
        assert nie not in html, nie


def test_auskunft_nach_widerruf_verbindet_keine_fremden(app):
    """Leere Kontaktdaten (Widerruf) dürfen nicht als „gleich“ gelten."""
    port, k = app.server_address[1], app.mandanten["firma-a"][0]
    anna = Client(port, host="a.test").anmelden("Geheimname Anna")
    ids = [anna("POST", "/api/verkaufsanfrage", {**VA, "email": f"p{i}@example.de", "telefon": f"0170 111111{i}"})[1]["id"] for i in range(2)]
    for i in ids:
        assert anna("POST", f"/api/verkaufsanfrage/{i}/widerruf", {"bestaetigt": True})[0] == 200
    assert auskunft.zu_anfrage(k.db.con, ids[0])["mehrere"] is False


def test_auskunft_zu_inserat(app):
    k = app.mandanten["firma-a"][0]
    con = k.db.con
    con.execute("INSERT INTO anzeigen (id, titel, url, preis, status, details_json, erstmals_gesehen, zuletzt_gesehen, notiz) VALUES "
                "('ka-1', 'Knaus Sky', 'https://example.de/1', 30000, 'kontaktiert', ?, '2027-01-01T10:00:00', '2027-01-02T10:00:00', 'nett')",
                (json.dumps({"verkaeufer_name": "Otto"}),))
    con.commit()
    assert auskunft.finde(con, " https://example.de/1 ") == ("anzeige", "ka-1")
    a = auskunft.erstelle(con, "anzeige", "ka-1")
    zeilen = dict(a["abschnitte"][0]["zeilen"])
    assert a["titel"] == "Otto" and zeilen["Name laut Inserat"] == "Otto" and zeilen["Gespeichert seit"] == "01.01.2027 10:00" and zeilen["Notiz"] == "nett"


# ---------------------------------------------------------------- Tarife
def mit_tarif(grund, hart=False, **grenzen):
    grund["tarife"] = {"hart": hart, "standard": "klein", "liste": {"klein": {"name": "Klein", **grenzen}}}


@pytest.mark.parametrize("roh", [{"fremd": 1}, {"hart": "ja"}, {"standard": "x"}, {"liste": {"a": {"nutzer": -1}}}, {"liste": {"a": {"nutzer": True}}},
                                 {"liste": {"a": {"autos": 1}}}, {"liste": [1]}, [1]])
def test_falsche_tarife(roh):
    with pytest.raises(tarife.TarifFehler):
        tarife.einstellungen({"tarife": roh})


def test_ausgelieferte_konfiguration():
    import yaml

    from tests.daten import BASIS
    cfg = yaml.safe_load((BASIS / "config.yaml").read_text(encoding="utf-8"))
    e = tarife.einstellungen(cfg)
    assert e["hart"] is False and e["standard"] is None and all("Platzhalter" in t["name"] for t in e["liste"].values())
    assert fristen(cfg)["test_tage"] == 0


def test_stufen():
    werte = {"nutzer": 8, "standorte": 7, "verkaufsanfragen": 12, "speicher_mb": 999}
    erg = {v["schluessel"]: v for v in tarife.verbrauch(werte, {"nutzer": 10, "standorte": 10, "verkaufsanfragen": 10, "speicher_mb": None})}
    assert [erg[g]["stufe"] for g in tarife.GRENZEN] == ["hinweis", None, "voll", None] and erg["verkaufsanfragen"]["prozent"] == 100
    assert all(v["stufe"] is None for v in tarife.verbrauch(werte, None))


@pytest.fixture(params=[False, True], ids=["hinweis", "hart"])
def tarif_app(grund, tmp_path, request):
    from wmscout.app import erstelle_server_mandanten
    mit_tarif(grund, hart=request.param, nutzer=2, verkaufsanfragen=1, standorte=1)
    s = starte(erstelle_server_mandanten(grund, tmp_path, port=0))
    s.hart = request.param
    k = s.mandanten["firma-a"][0]
    k.team.nutzer_anlegen("Anna", "sicher1234", "inhaber")
    k.team.nutzer_anlegen("Mia", "sicher1234", "mitarbeiter")
    Lebenszyklus(s.wahl.plattform).tarif_setzen("firma-a", "klein", "Test")
    yield s
    s.shutdown()
    s.server_close()


def test_grenze_hinweis_oder_hart(tarif_app):
    port, hart = tarif_app.server_address[1], tarif_app.hart
    anna, mia = Client(port, host="a.test").anmelden("Anna"), Client(port, host="a.test").anmelden("Mia")
    s, erste, _ = anna("POST", "/api/verkaufsanfrage", VA)
    assert s == 200                                                                                     # Kontingent genau ausgeschöpft
    s, d, _ = anna("POST", "/api/verkaufsanfrage", VA)
    assert (s, d.get("grund")) == ((409, "kontingent") if hart else (200, None))
    s, d, _ = anna("POST", "/api/nutzer/einladen", {"name": "Neu", "rolle": "mitarbeiter"})
    assert s == (409 if hart else 200)
    assert anna("POST", "/api/nutzer/einladen", {"name": "mia", "rolle": "mitarbeiter", "erneut": True})[1].get("grund") != "kontingent"
    assert anna("POST", "/api/standorte", {"name": "Bonn", "plz": "53111", "ort": "Bonn"})[0] == 200
    assert anna("POST", "/api/standorte", {"name": "Köln", "plz": "50667", "ort": "Köln"})[0] == (409 if hart else 200)
    assert anna("GET", f"/api/verkaufsanfrage/{erste['id']}")[0] == 200 and lade(port, anna)[0] == 200                       # Lesen, Export, Laufendes gehen
    assert anna("POST", f"/api/verkaufsanfrage/{erste['id']}/notiz", {"notiz": "weiter"})[0] == 200
    seite, konto = anna("GET", "/")[1], anna("GET", "/konto")[1]
    assert 'id="konto-hinweis"' in seite and "Verkaufsanfragen in diesem Monat" in seite and "Klein" in konto and "Kontingent erreicht" in konto
    assert ("erst mit einem größeren Tarif" in konto) is hart and 'id="konto-hinweis"' not in mia("GET", "/")[1]
    bert = tarif_app.mandanten["firma-b"][0]
    bert.konto.pruefe_neu(bert.db.con, "nutzer", "verkaufsanfragen")                                      # anderer Kunde ohne Tarif: nie gesperrt


def test_portal_bei_ausgeschoepftem_tarif(grund, tmp_path, uhr):
    mit_tarif(grund, hart=True, verkaufsanfragen=1)
    p = Plattform(grund, tmp_path)
    p.abgleich()
    Lebenszyklus(p).tarif_setzen("firma-a", "klein", "Test")
    m = mandanten.mandant_cfg(grund, tmp_path, "firma-a")
    db = Datenbank(str(tmp_path / m["ausgabe"]["datenbank"]))
    portal = starte(erstelle_portal(m, db, tmp_path, port=0, schluessel="s" * 40, uhr=uhr))
    try:
        token = formular(portal, uhr)
        s, d, _ = anfrage(portal, uhr)
        assert s == 200 and foto(portal, d["upload"])[0] == 200                                          # Fotos zur angenommenen Anfrage
        assert "<form" not in rufe(portal, "GET", "/verkaufen")[1]
        assert rufe(portal, "POST", "/api/portal/anfrage", {**GUELTIG, "formular": token, "feld_leer": ""})[0] == 503
    finally:
        portal.shutdown()
        portal.server_close()
        db.con.close()


def test_gestoertes_verzeichnis_sperrt_nichts(tarif_app, monkeypatch):
    k = tarif_app.mandanten["firma-b"][0]
    monkeypatch.setattr(Plattform, "kunde", lambda *a: (_ for _ in ()).throw(MandantenFehler("belegt")))
    k.konto.pruefe_neu(k.db.con, *tarife.GRENZEN)
    assert k.konto.hinweis() is None
    a = tarif_app.mandanten["firma-a"][0]
    a.konto._stand = {"status": AKTIV, "tarif": "klein", "frist": None, "ende_am": None, "ende_von": None, "export_am": None}
    if tarif_app.hart:
        with pytest.raises(Kontingent):
            a.konto.pruefe_neu(a.db.con, "nutzer")                                                      # letzter bekannter Stand


def test_neuer_kunde_beginnt_mit_test_und_standardtarif(grund, srv, app):
    grund["kunden"] = {"test_tage": 30}
    mit_tarif(grund, nutzer=3)
    srv.kontext.registrierungen.plattform.cfg.update(kunden=grund["kunden"], tarife=grund["tarife"])
    nr, k = antrag(srv, "eins@example.de", "Eins GmbH"), anmelden(srv)
    assert rufe(srv, "POST", f"/api/registrierungen/{nr}/freigeben", {"kennung": "eins"}, kopf=k)[0] == 200
    e = srv.kontext.plattform.kunde("eins")
    assert e["status"] == TEST and e["tarif"] == "klein" and e["frist"] > date.today().isoformat()
    c = Client(app.server_address[1], host="eins.scout.example.de").anmelden(GUT["name"], GUT["passwort"])
    assert c("POST", "/api/verkaufsanfrage", VA)[0] == 200                                               # Testkunde arbeitet ganz normal
    assert "Testzeit läuft bis" in c("GET", "/konto")[1]                                                  # „/“ verlangt hier die Zustimmung: Testfassung „1“


# ---------------------------------------------------------------- Betreiber-Seite und Kommandozeile
def test_betreiber_seite(srv, monkeypatch):
    p, k = srv.kontext.plattform, anmelden(srv)
    leben = srv.kontext.leben
    leben.tarife = tarife.einstellungen({"tarife": {"liste": {"klein": {"name": "Klein"}}}})

    def post(was, daten=None):
        return rufe(srv, "POST", f"/api/kunden/firma-a/{was}", daten or {}, kopf=k)[:2]
    assert rufe(srv, "POST", "/api/kunden/firma-a/loeschen", {"bestaetigt": "firma-a"})[0] == 401 and rufe(srv, "POST", "/api/wartung", {})[0] == 401
    assert post("tarif", {"tarif": "klein"})[0] == 200 and post("tarif", {"tarif": "gibts-nicht"})[0] == 400 and post("tarif")[0] == 400
    assert post("ueberfaellig")[0] == 200 and post("ueberfaellig")[0] == 409 and post("aktivieren")[0] == 200 and post("quatsch")[0] == 404
    gestern = (date.today() - timedelta(days=1)).isoformat()
    assert post("kuendigen")[0] == 400 and post("kuendigen", {"ende": gestern})[0] == 400
    assert post("kuendigen", {"ende": date.today().isoformat()})[0] == 200 and post("kuendigung-zurueck")[0] == 200
    assert post("loeschen", {"bestaetigt": "firma-a"})[0] == 400                                          # nicht fällig
    leben.heute = Kalender(date.today())
    leben.kuendigen("firma-a", "Chef", date.today().isoformat(), sofort=True)
    leben.heute.weiter(1)
    assert "Fällige Wechsel ausführen" in rufe(srv, "GET", "/betrieb", kopf=k)[1]
    assert rufe(srv, "POST", "/api/wartung", {}, kopf=k)[1]["gewechselt"] == 1
    leben.heute.weiter(60)
    html = rufe(srv, "GET", "/betrieb", kopf=k)[1]
    assert "Die Löschung ist fällig" in html and "data-loeschen" in html
    assert post("loeschen")[0] == 400 and post("loeschen", {"bestaetigt": "firma-b"})[0] == 400 and p.kunde("firma-a")["status"] == GEKUENDIGT
    s, d = post("loeschen", {"bestaetigt": "firma-a"})
    assert s == 200 and d["mail"] is False and not (p.wurzel / "firma-a").exists()
    html = rufe(srv, "GET", "/betrieb", kopf=k)[1]
    assert "Gelöschte Kunden" in html and "Alle Daten gelöscht" in html and re.search(r"<h2>Kunden \(1\)</h2>", html)


def test_kommandozeile(cfg, tmp_path):
    cfg["mandanten"] = {"ordner": str(tmp_path / "mandanten")}
    mandanten.anlegen(cfg, tmp_path, "firma-a", "Firma A", "https://a.test")
    p = Plattform(cfg, tmp_path)
    p.abgleich()
    m = mandanten.mandant_cfg(cfg, tmp_path, "firma-a")
    Datenbank(str(tmp_path / m["ausgabe"]["datenbank"])).con.close()
    for args, text in ((("tarif", "firma-a", "--tarif", "start"), "Tarif start"), (("ueberfaellig", "firma-a"), "ueberfaellig"),
                       (("aktivieren", "firma-a"), "aktiv"), (("kuendigen", "firma-a"), "letzter Vertragstag"), (("wartung",), "0 gewechselt")):
        r = _scout(cfg, tmp_path, "betrieb", *args)
        assert r.returncode == 0 and text in r.stdout, r.stdout + r.stderr
    r = _scout(cfg, tmp_path, "betrieb", "loeschen", "firma-a")
    assert r.returncode == 1 and "--bestaetigt" in r.stderr
    r = _scout(cfg, tmp_path, "betrieb", "loeschen", "firma-a", "--bestaetigt")
    assert r.returncode == 1 and "Vertragsende" in r.stderr and (p.wurzel / "firma-a").exists()
    ziel = tmp_path / "export.zip"
    r = _scout(cfg, tmp_path, "--mandant", "firma-a", "export", str(ziel))
    assert r.returncode == 0 and zipfile.ZipFile(ziel).testzip() is None, r.stderr
    assert _scout(cfg, tmp_path, "--mandant", "firma-a", "export", str(ziel)).returncode == 1              # nie überschreiben
