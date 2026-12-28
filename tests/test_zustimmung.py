"""P8c-05 und P8c-06 (ADR-081): erneute Zustimmung bei neuer Fassung, Hinweise zu Schätzung, Steuer und Quellen."""
# ruff: noqa: F811 – Fixtures aus anderen Testmodulen werden importiert und als Parameter genutzt
from __future__ import annotations

import http.client
from datetime import date, timedelta

import pytest

from tests.test_betrieb import anmelden, app, grund, srv, uhr  # noqa: F401 – Fixtures
from tests.test_handy import Client, server  # noqa: F401 – Fixture
from tests.test_portal import rufe
from tests.test_registrierung import GUT, pcfg  # noqa: F401 – Fixture
from wmscout import registrierung as reg
from wmscout.plattform import GEKUENDIGT, GESPERRT
from wmscout.zustimmung import Zustimmung, geltende_texte

ANNA = "Geheimname Anna"


@pytest.fixture
def neu(grund, app, tmp_path):
    """Kunde A hat Version 1.0 zugestimmt; danach gilt AGB 2.0 (Neustart der App nachgestellt)."""
    k = app.mandanten["firma-a"][0]
    p = k.zustimmung.plattform
    p.zustimmen("firma-a", {a: t["fassung"] for a, t in geltende_texte(p).items()}, ANNA)
    assert Zustimmung(p, "firma-a").stand() is None

    def fassung(ab=None, version="2.0", text="# AGB\n\nNeuer <i>Satz</i>.\n"):
        (tmp_path / "recht" / "agb.md").write_text(text, encoding="utf-8")
        p.cfg["plattform"]["texte"]["agb"] = {"datei": "recht/agb.md", "version": version, **({"ab": ab} if ab else {})}
        for x in ("firma-a", "firma-b"):
            app.mandanten[x][0].zustimmung = Zustimmung(p, x)
        return k
    return fassung


def seite(c, pfad, **kopf):
    """Seitenaufruf wie im Browser: (Status, Ziel der Umleitung)."""
    v = http.client.HTTPConnection("127.0.0.1", c.port, timeout=30)
    v.request("GET", pfad, headers={"Host": c.host, "Cookie": c.cookie, "Accept": "text/html", **kopf})
    r = v.getresponse()
    r.read()
    return r.status, r.getheader("Location")


def inhaber(app):
    return Client(app.server_address[1], host="a.test").anmelden(ANNA)


def test_neue_fassung_verlangt_zustimmung_und_alte_bleibt_nachweisbar(app, neu):
    k = neu()
    c = Client(app.server_address[1], host="a.test")
    assert c("POST", "/api/login", {"name": ANNA, "passwort": "sicher1234"})[1] == {"ok": True, "zustimmung": True}
    c.csrf = c("GET", "/api/ich")[1]["csrf"]
    assert seite(c, "/anfragen?x=1") == (303, "/zustimmung?weiter=/anfragen%3Fx%3D1")
    html = c("GET", "/zustimmung?weiter=/anfragen")[1]
    assert "Neuer &lt;i&gt;Satz" in html and "Später" not in html and 'data-art="av"' not in html                # nur der geänderte Text
    fassung = k.zustimmung.texte["agb"]["fassung"]
    for falsch in ({}, {"agb": "2.0"}, {"agb": fassung, "av": "x"}, {"unternehmer": fassung}, ["agb"], None):
        assert c("POST", "/api/zustimmung", {"fassungen": falsch})[0] in (400, 409)
    assert c("POST", "/api/zustimmung", {"fassungen": {"agb": fassung}})[0] == 200
    assert seite(c, "/anfragen")[0] == 200 and c("GET", "/zustimmung")[0] == 303
    z = k.zustimmung.plattform.zustimmungen("firma-a")
    assert [x["version"][:3] for x in z if x["dokument"] == "agb"] == ["1.0", "2.0"] and z[-1]["nutzer"] == ANNA
    assert "Version 1.0" in c("GET", "/konto")[1] and "Version 2.0" in c("GET", "/konto")[1]
    assert k.zustimmung.plattform.protokoll()[0]["aktion"] == "zustimmung"


def test_ohne_zustimmung_bleiben_vertrag_und_export_offen(app, neu):
    k = neu()
    c = inhaber(app)
    assert seite(c, "/")[0] == 303 and seite(c, "/m")[0] == 303 and c("GET", "/api/ich")[1]["zustimmung"] is True
    assert "neue Fassungen" in c("GET", "/konto")[1] and c("GET", "/api/konto/export")[0] == 200
    mia = Client(app.server_address[1], host="a.test").anmelden("Mia")
    assert seite(mia, "/anfragen")[0] == 200 and mia("GET", "/zustimmung")[0] == 403
    assert mia("POST", "/api/zustimmung", {"fassungen": {"agb": k.zustimmung.texte["agb"]["fassung"]}})[0] == 403
    ende = k.konto.leben.fruehestes_ende()
    assert c("POST", "/api/konto/kuendigen", {"ende": str(ende), "bestaetigt": True})[0] == 200
    assert seite(c, "/anfragen")[0] == 200                                    # gekündigt: die alte Fassung gilt bis zum Ende


def test_bis_zum_stichtag_verschiebbar(app, neu):
    k = neu(ab=date.today() + timedelta(days=5))
    c = inhaber(app)
    assert seite(c, "/anfragen")[0] == 200 and "Später" in c("GET", "/zustimmung?weiter=/anfragen")[1]
    k.zustimmung.heute = lambda: date.today() + timedelta(days=5)
    assert seite(c, "/anfragen")[0] == 303 and "Später" not in c("GET", "/zustimmung")[1]


def test_erst_der_faellige_text_dann_der_spaetere(app, neu, tmp_path):
    """QA M2"""
    k, spaeter = neu(), date.today() + timedelta(days=60)
    p = k.zustimmung.plattform
    p.cfg["plattform"]["texte"]["av"] = {"datei": "recht/av.md", "version": "2.0", "ab": spaeter}
    z = k.zustimmung = Zustimmung(p, "firma-a")
    c = inhaber(app)
    assert [t["art"] for t in z.stand()["texte"]] == ["agb"] and z.stand()["pflicht"]
    assert c("POST", "/api/zustimmung", {"fassungen": {"agb": z.texte["agb"]["fassung"]}})[0] == 200
    assert [t["art"] for t in z.stand()["texte"]] == ["av"] and not z.stand()["pflicht"] and seite(c, "/anfragen")[0] == 200
    assert f"gilt ab {spaeter:%d.%m.%Y}" in c("GET", "/zustimmung")[1]


@pytest.mark.parametrize("status", [GESPERRT, GEKUENDIGT])
def test_gesperrte_und_beendete_kunden_koennen_weiter_lesen(app, neu, status):
    """QA H1"""
    k = neu()
    p = k.zustimmung.plattform
    with p.db(schreiben=True) as con:
        p.aendern(con, "firma-a", status=status)
    assert k.zustimmung.stand() is None and seite(inhaber(app), "/anfragen")[0] == 200


def test_app_geruest_wird_nicht_durch_die_zustimmung_ersetzt(app, neu):
    """QA M1, H2: Der Service Worker holt /m selbst; die Handy-App leitet nur beim Start um."""
    neu()
    c = inhaber(app)
    assert seite(c, "/m", **{"Accept": "*/*", "Sec-Fetch-Mode": "cors"})[0] == 200 and seite(c, "/m", **{"Sec-Fetch-Mode": "navigate"})[0] == 303
    js = c("GET", "/static/mobil.js")[1]
    assert js.count("S.ich.zustimmung") == 1 and js.index("S.ich.zustimmung") > js.index("serviceWorker.register")


def test_geaenderter_inhalt_ohne_neue_version_faellt_auf(app, neu):
    k = neu(version="1.0", text="# AGB\n\nHeimlich geändert.\n")
    assert [t["art"] for t in k.zustimmung.stand()["texte"]] == ["agb"]


def test_wer_nie_online_zustimmte_wird_nicht_gefragt(app, neu):
    neu()
    assert app.mandanten["firma-b"][0].zustimmung.stand() is None


def test_fehlerhafte_oder_ungepruefte_texte_sperren_niemanden_aus(app, neu, tmp_path):
    k = neu()
    p = k.zustimmung.plattform
    p.cfg["plattform"]["texte_geprueft"] = False
    assert geltende_texte(p) == {}
    p.cfg["plattform"]["texte_geprueft"] = True
    (tmp_path / "recht" / "agb.md").unlink()
    assert geltende_texte(p) == {} and Zustimmung(p, "firma-a").stand() is None
    p.cfg["plattform"]["texte"]["av"]["ab"] = "bald"
    with pytest.raises(reg.RegistrierungsFehler):
        reg.lade_texte(reg.einstellungen(p.cfg), tmp_path)


def test_frisch_registrierter_kunde_wird_nicht_gefragt(app, srv, tmp_path, monkeypatch):
    r, tokens = srv.kontext.registrierungen, []
    texte = reg.lade_texte(reg.einstellungen(r.cfg), tmp_path)
    monkeypatch.setattr(r, "_mail", lambda art, an, **w: tokens.append(w.get("link", "").split("#")[-1]))
    r.beantragen({**GUT, "firma": "Eins GmbH"}, {a: texte[a]["fassung"] for a in ("agb", "av")})             # wie web/registrierung.py
    r.bestaetigen(tokens[0], GUT["passwort"])
    r.freigeben(1, "eins")
    c = Client(app.server_address[1], host="eins.scout.example.de")
    assert c("POST", "/api/login", {"name": GUT["name"], "passwort": GUT["passwort"]})[1] == {"ok": True}
    assert seite(c, "/anfragen")[0] == 200 and "zugestimmt am" in c("GET", "/konto")[1]


def test_betreiber_sieht_offene_zustimmung(app, neu, srv):
    neu()
    srv.kontext.plattform.cfg["plattform"]["texte"]["agb"] = {"datei": "recht/agb.md", "version": "2.0"}
    assert "Zustimmung offen: AGB 2.0." in rufe(srv, "GET", "/betrieb", kopf=anmelden(srv))[1]


def test_hinweise_an_bewertung_kalkulation_und_eingang(server):
    port = server.server_address[1] if hasattr(server, "server_address") else server
    c = Client(port)
    liste = c("GET", "/")[1]
    assert "Schätzungen aus Vergleichsangeboten" in liste and "nach § 25a UStG" in liste and "keine Steuerberatung" in liste
    for seite in ("/anfragen", "/haendler"):
        assert "data-hinweis-bewertung" in c("GET", seite)[1], seite
    assert "dafür sind Sie selbst verantwortlich" in c("GET", "/eingang")[1]
    assert "keine Steuerberatung" in c("GET", "/static/mobil.js")[1]
