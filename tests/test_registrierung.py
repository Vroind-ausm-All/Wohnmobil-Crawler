"""P8b-03 (ADR-075): Registrierung – Antrag, Bestätigung mit Link und Passwort, Freischaltung, Spamschutz, keine Kontoaufzählung.

GRENZE: Mailversand bis zur Warteschlange geprüft, kein echter Mailanbieter; Caddy (``/tls-pruefung``) nur die Antworten des Dienstes.
"""
from __future__ import annotations

import copy
import json
import re
import shutil
import sqlite3
import threading
from datetime import datetime

import pytest

from tests.daten import BASIS
from tests.test_cli import _scout
from tests.test_handy import Client
from tests.test_portal import Uhr, rufe
from wmscout import kontomail, mandanten
from wmscout import registrierung as reg
from wmscout.app import erstelle_server_mandanten
from wmscout.plattform import AKTIV, WARTET, Plattform
from wmscout.web.registrierung import NEUTRAL, absaetze, erstelle_plattform

GUT = {"firma": "Müller & Söhne GmbH", "name": "Anna Müller", "email": "anna@example.de", "passwort": "sicher1234",
       "agb": True, "av": True, "unternehmer": True, "feld_leer": ""}


@pytest.fixture
def pcfg(cfg, tmp_path):
    shutil.copytree(BASIS / "vorlagen", tmp_path / "vorlagen")
    (tmp_path / "recht").mkdir()
    for art in reg.TEXTE:
        (tmp_path / "recht" / f"{art}.md").write_text(f"# Text {art}\n\n## § 1 Geltung\n\n1. Satz <b>eins</b> von **{art}**.\n", encoding="utf-8")
    c = copy.deepcopy(cfg)
    c["mandanten"] = {"ordner": str(tmp_path / "mandanten")}
    c["konto_mails"] = {"aktiv": True, "server": "smtp.example.de", "absender": "konto@scout.example.de"}
    c["plattform"] = {"aktiv": True, "oeffentliche_url": "https://scout.example.de", "kunden_domain": "scout.example.de", "vertrauter_proxy": True,
                      "texte_geprueft": True, "texte": {a: {"datei": f"recht/{a}.md", "version": "1.0"} for a in reg.TEXTE},
                      "impressum": {"name": "Betreiber GmbH", "anschrift": "Weg 1\n12345 Ort", "email": "info@example.de"}}
    return c


@pytest.fixture
def uhr():
    return Uhr()


def starte(c, tmp_path, uhr):
    srv = erstelle_plattform(c, tmp_path, port=0, uhr=uhr)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture
def srv(pcfg, tmp_path, uhr):
    s = starte(pcfg, tmp_path, uhr)
    yield s
    s.shutdown()
    s.server_close()


def formular(srv, uhr):
    html = rufe(srv, "GET", "/registrieren")[1]
    uhr.t += 5
    return json.loads(re.search(r'formular: ("[^"]*")', html).group(1))


def antrag(srv, uhr, kopf=None, **extra):
    return rufe(srv, "POST", "/api/registrierung", {**GUT, "formular": formular(srv, uhr), **extra}, kopf=kopf)


def mails(tmp_path, art=None):
    pfad = tmp_path / "daten" / kontomail.DATEI
    if not pfad.exists():
        return []
    con = sqlite3.connect(pfad)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute("SELECT * FROM konto_mails ORDER BY id") if art in (None, r["art"])]
    finally:
        con.close()


def token(tmp_path, nr=-1):
    return re.search(r"/bestaetigen#(\S+)", mails(tmp_path, "bestaetigung")[nr]["text"]).group(1)


def bestaetige(srv, tmp_path, passwort="sicher1234", nr=-1, tok=None):
    return rufe(srv, "POST", "/api/registrierung/bestaetigen", {"token": tok or token(tmp_path, nr), "passwort": passwort})


def antraege(srv):
    return srv.kontext.registrierungen.liste()


# ---------------------------------------------------------------- Start nur vollständig
def test_startbereit(cfg, pcfg, tmp_path):
    assert reg.startbereit(pcfg, tmp_path) == []
    gruende = " ".join(reg.startbereit(cfg, BASIS))
    for wort in ("aktiv", "oeffentliche_url", "kunden_domain", "vertrauter_proxy", "impressum", "texte_geprueft", "texte → agb", "konto_mails"):
        assert wort in gruende
    (tmp_path / "recht" / "agb.md").write_text("Vertrag mit [ANBIETER]", encoding="utf-8")
    assert "[ANBIETER]" in " ".join(reg.startbereit(pcfg, tmp_path))
    for entwurf in ("AGB-ENTWURF", "AV-VERTRAG-ENTWURF", "DATENSCHUTZ-PLATTFORM-ENTWURF"):                # die Entwürfe selbst nie öffentlich
        assert reg._PLATZHALTER.search((BASIS / "docs" / "recht" / f"{entwurf}.md").read_text(encoding="utf-8"))


@pytest.mark.parametrize("falsch", [{"port": "x"}, {"oeffentliche_url": "http://x.de"}, {"oeffentliche_url": "https://x.de/pfad"}, {"kunden_domain": "https://x.de"},
                                    {"freigabe_noetig": "nein"}, {"betreiber_email": "x"}, {"texte": {"agb": "datei.md"}}, {"impressum": "x"}])
def test_falsche_einstellungen(falsch):
    with pytest.raises(reg.RegistrierungsFehler, match="plattform"):
        reg.einstellungen({"plattform": falsch})


# ---------------------------------------------------------------- Seiten
def test_seiten_und_keine_anderen_wege(srv):
    for pfad, wort in (("/registrieren", "Registrieren"), ("/bestaetigen", "bestätigen"), ("/impressum", "Betreiber GmbH"), ("/agb", "Text agb"),
                       ("/av-vertrag", "Version 1.0"), ("/datenschutz", "§ 1 Geltung")):
        s, html, kopf = rufe(srv, "GET", pfad)
        assert s == 200 and wort in html and kopf["X-Frame-Options"] == "DENY" and kopf["Cache-Control"] == "no-store"
    assert "&lt;b&gt;eins" in rufe(srv, "GET", "/agb")[1] and "**" not in rufe(srv, "GET", "/agb")[1]
    assert rufe(srv, "GET", "/")[2]["Location"] == "/registrieren" and rufe(srv, "GET", "/gesund")[0] == 200
    for pfad in ("/betrieb", "/api/nutzer", "/static/mobil.js", "/static/../portal.py", "/m"):
        assert rufe(srv, "GET", pfad)[0] == 404
    assert rufe(srv, "GET", "/registrieren", host="fremd.test")[0] == 403
    assert rufe(srv, "POST", "/api/registrierung", GUT, kopf={"Origin": "https://fremd.test"})[0] == 403


def test_absaetze_behalten_den_wortlaut():
    assert absaetze("# T\n\nEins\nzwei\n## U\ndrei") == [("h", "T"), ("p", "Eins\nzwei"), ("h", "U"), ("p", "drei")]


# ---------------------------------------------------------------- Der ganze Weg
def test_vom_antrag_bis_zur_anmeldung(srv, pcfg, tmp_path, uhr):
    # die App läuft schon mit einem anderen Kunden
    Plattform(pcfg, tmp_path).anlegen("bestand", "Bestand", "https://bestand.test")
    app = erstelle_server_mandanten(pcfg, tmp_path, port=0)
    threading.Thread(target=app.serve_forever, daemon=True).start()
    try:
        s, d, _ = antrag(srv, uhr)
        assert s == 200 and d == {"meldung": NEUTRAL}
        assert mandanten.kennungen(pcfg, tmp_path) == ["bestand"] and antraege(srv)[0]["status"] == reg.UNBESTAETIGT
        with pytest.raises(reg.RegistrierungsFehler, match="noch nicht bestätigt"):                       # ohne Bestätigung kein Mandant
            srv.kontext.registrierungen.freigeben(1)
        s, d, _ = bestaetige(srv, tmp_path)
        assert s == 200 and "prüfen Ihre Registrierung" in d["meldung"] and mandanten.kennungen(pcfg, tmp_path) == ["bestand"]
        assert bestaetige(srv, tmp_path)[0] == 403                                                       # einmalig
        e = srv.kontext.registrierungen.freigeben(1)
        assert e == {"kennung": "mueller-und-soehne-gmbh", "adresse": "https://mueller-und-soehne-gmbh.scout.example.de", "mail": True}
        m = mails(tmp_path, "freigeschaltet")[0]
        assert m["an"] == "anna@example.de" and e["adresse"] in m["text"] and "Anmeldename: Anna Müller" in m["text"] and "sicher1234" not in m["text"]
        kunde = Client(app.server_address[1], host="mueller-und-soehne-gmbh.scout.example.de").anmelden("Anna Müller")        # ohne Neustart
        assert kunde("GET", "/api/ich")[1]["nutzer"]["rolle"] == "inhaber"
        assert [n["email"] for n in kunde("GET", "/api/zugaenge")[1]["nutzer"]] == ["anna@example.de"]    # für „Passwort vergessen“ (P8b-04)
        gast = Client(app.server_address[1], host="mueller-und-soehne-gmbh.scout.example.de")
        assert gast("POST", "/api/passwort/vergessen", {"email": "anna@example.de"})[0] == 200
        code = re.search(re.escape(e["adresse"]) + r"/passwort#(\S+)", mails(tmp_path, "passwort")[0]["text"]).group(1)
        assert gast("POST", "/api/passwort/neu", {"token": code, "passwort": "ganz-neu-123"})[0] == 200
        assert kunde("GET", "/api/ich")[0] == 401
        gast.anmelden("Anna Müller", "ganz-neu-123")
        z = srv.kontext.registrierungen.plattform.zustimmungen(e["kennung"])
        assert [x["dokument"] for x in z] == ["agb", "av", "unternehmer"] and re.fullmatch(r"1\.0 \(sha256 [0-9a-f]{16}\)", z[0]["version"])
        assert z[0]["zeit"] == antraege(srv)[0]["erstellt"] and z[0]["nutzer"] == "Anna Müller"
        assert b"scrypt$" not in srv.kontext.registrierungen.plattform.pfad.read_bytes()                 # auch nicht in freien Seiten
        with pytest.raises(reg.RegistrierungsFehler, match="schon freigeschaltet"):
            srv.kontext.registrierungen.freigeben(1)
    finally:
        app.shutdown()
        app.server_close()


def test_ohne_freigabe_modus_sofort_freigeschaltet(pcfg, tmp_path, uhr):
    pcfg["plattform"]["freigabe_noetig"] = False
    srv = starte(pcfg, tmp_path, uhr)
    try:
        antrag(srv, uhr)
        assert "freigeschaltet" in bestaetige(srv, tmp_path)[1]["meldung"]
        assert srv.kontext.registrierungen.plattform.kunden()["mueller-und-soehne-gmbh"]["status"] == AKTIV
    finally:
        srv.shutdown()
        srv.server_close()


# ---------------------------------------------------------------- Bestätigung
def test_bestaetigung_braucht_passwort_und_laeuft_ab(srv, tmp_path, uhr):
    antrag(srv, uhr)
    assert bestaetige(srv, tmp_path, passwort="falsch12345")[0] == 403 and bestaetige(srv, tmp_path, tok="x" * 43)[0] == 403
    assert bestaetige(srv, tmp_path, passwort="x" * 201)[0] == 400
    assert token(tmp_path) not in srv.kontext.registrierungen.plattform.pfad.read_bytes().decode("latin-1")             # nur der Hash
    uhr.t += 24 * 3600
    assert bestaetige(srv, tmp_path)[0] == 403
    rufe(srv, "GET", "/gesund")                                                                          # Überwachung stößt das Aufräumen an
    with srv.kontext.registrierungen.plattform.db() as con:
        assert con.execute("SELECT COUNT(*) FROM registrierungen").fetchone()[0] == 0


def test_antrag_auf_fremde_adresse_uebernimmt_kein_konto(srv, tmp_path, uhr):
    """Angreifer beantragt zuerst mit der Adresse des Opfers; dessen eigener Antrag bleibt gültig und gewinnt."""
    antrag(srv, uhr, passwort="angreifer99", firma="Boese")
    antrag(srv, uhr)
    assert bestaetige(srv, tmp_path, nr=0)[0] == 403                                                     # Opfer klickt die Mail des Angreifers
    assert bestaetige(srv, tmp_path, nr=1)[0] == 200
    assert [a["firma"] for a in antraege(srv)] == [GUT["firma"]]                                         # der andere Antrag ist weg
    assert bestaetige(srv, tmp_path, passwort="angreifer99", nr=0)[0] == 403


def test_vorhandene_adresse_wird_nicht_verraten(srv, tmp_path, uhr, caplog):
    caplog.set_level("DEBUG")
    neu = antrag(srv, uhr)
    bestaetige(srv, tmp_path)
    nochmal = antrag(srv, uhr, email="ANNA@example.de", firma="Andere")
    assert nochmal[:2] == neu[:2] and len(antraege(srv)) == 1
    m = mails(tmp_path)[-1]
    assert m["art"] == "konto_vorhanden" and "Andere" not in m["text"]
    for _ in range(4):
        assert antrag(srv, uhr, email="anna@example.de", kopf={"X-Forwarded-For": f"10.0.0.{_}"})[:2] == neu[:2]
    vorher = len(mails(tmp_path))
    assert antrag(srv, uhr, kopf={"X-Forwarded-For": "10.0.0.9"})[:2] == neu[:2] and len(mails(tmp_path)) == vorher      # Grenze je Adresse
    assert "anna@example.de" not in caplog.text.lower() and "Müller" not in caplog.text


# ---------------------------------------------------------------- Eingaben, Spamschutz
def test_eingaben(srv, tmp_path, uhr):
    for falsch in ({"firma": ""}, {"firma": "x" * 61}, {"name": "!!"}, {"email": "a@b"}, {"email": ["a@b.de"]}, {"passwort": "kurz"}, {"passwort": 12345678},
                   {"agb": False}, {"av": "true"}, {"unternehmer": None}):
        s, d, _ = antrag(srv, uhr, **falsch)
        assert s == 400 and len(d["felder"]) == 1, falsch
        srv.kontext.ip_sendungen._d.clear()
        srv.kontext.ip_abrufe._d.clear()
    assert antraege(srv) == [] and mails(tmp_path) == []


def test_boeser_firmenname_erzeugt_keine_einstellungen(srv, pcfg, tmp_path, uhr):
    antrag(srv, uhr, firma="Boese\nportal: {aktiv: true}\n# https://boese.example")
    bestaetige(srv, tmp_path)
    k = srv.kontext.registrierungen.freigeben(1)["kennung"]
    assert "boese.example" not in mails(tmp_path, "bestaetigung")[0]["text"]
    m = mandanten.mandant_cfg(pcfg, tmp_path, k)
    assert (m.get("portal") or {}).get("aktiv") is not True
    mandanten.anlegen(pcfg, tmp_path, "direkt", "Boese\nportal: {aktiv: true}", "https://direkt.test")
    assert (mandanten.mandant_cfg(pcfg, tmp_path, "direkt").get("portal") or {}).get("aktiv") is not True


def test_spamschutz(srv, tmp_path, uhr):
    f = formular(srv, uhr)
    uhr.t -= 4
    assert rufe(srv, "POST", "/api/registrierung", {**GUT, "formular": f})[0] == 400                     # zu schnell
    assert rufe(srv, "POST", "/api/registrierung", {**GUT, "formular": "1.2.x"})[0] == 400
    uhr.t += 10
    assert antrag(srv, uhr, feld_leer="x")[1] == {"meldung": NEUTRAL} and mails(tmp_path) == []
    assert rufe(srv, "POST", "/api/registrierung", roh=b"x" * 6000)[0] == 413
    for i in range(5):
        assert antrag(srv, uhr, email=f"n{i}@example.de", kopf={"X-Forwarded-For": "10.1.1.1"})[0] == 200
    assert antrag(srv, uhr, email="n9@example.de", kopf={"X-Forwarded-For": "10.1.1.1"})[0] == 429
    assert antrag(srv, uhr, email="n9@example.de", kopf={"X-Forwarded-For": "10.1.1.2"})[0] == 200


def test_mengengrenze_der_plattform_hinterlaesst_keinen_antrag(srv, tmp_path, uhr):
    srv.kontext.registrierungen.p["mails_je_tag"] = 1
    assert antrag(srv, uhr)[0] == 200
    assert antrag(srv, uhr, email="b@example.de")[0] == 503 and len(antraege(srv)) == 1


# ---------------------------------------------------------------- Kennung
@pytest.mark.parametrize("firma, kennung", [("Müller & Söhne GmbH", "mueller-und-soehne-gmbh"), ("  --Ça va!-- ", "ca-va"), ("日本", "firma"), ("X", "firma"),
                                            ("Wohnmobile Hintertupfingen am See KG", "wohnmobile-hintertupfinge")])
def test_kennung_aus(firma, kennung):
    assert reg.kennung_aus(firma) == kennung and mandanten.KENNUNG.fullmatch(kennung)


def _bestaetigt(srv, tmp_path, uhr, **extra):
    antrag(srv, uhr, kopf={"X-Forwarded-For": f"10.9.{len(mails(tmp_path))}.1"}, **extra)
    assert bestaetige(srv, tmp_path)[0] == 200
    return max(a["id"] for a in antraege(srv))


def test_kennung_doppelt_und_reserviert(srv, tmp_path, uhr):
    r = srv.kontext.registrierungen
    a = _bestaetigt(srv, tmp_path, uhr, firma="Betrieb")
    b = _bestaetigt(srv, tmp_path, uhr, firma="Betrieb", email="b@example.de")
    for wunsch in ("www", "verkaufen", "betrieb", "../x", "xn--bse", "ende-"):
        with pytest.raises(ValueError):
            r.freigeben(a, wunsch)
    assert r.freigeben(a)["kennung"] == "betrieb-2" and r.freigeben(b)["kennung"] == "betrieb-3"
    c = _bestaetigt(srv, tmp_path, uhr, firma="Betrieb", email="c@example.de")
    with pytest.raises(reg.RegistrierungsFehler, match="vergeben"):
        r.freigeben(c, "betrieb-2")
    assert r.freigeben(c, "meine-wahl")["adresse"] == "https://meine-wahl.scout.example.de"
    with pytest.raises(mandanten.MandantenFehler, match="reserviert"):
        r.plattform.anlegen("www", "W", "https://www.test")


# ---------------------------------------------------------------- Abbruch, Gleichzeitigkeit, Ablehnen
@pytest.mark.parametrize("stelle", ["mandanten.anlegen", "TeamSpeicher.inhaber_mit_hash", "Datenbank"])
def test_abgebrochene_freischaltung_laesst_sich_wiederholen(srv, pcfg, tmp_path, uhr, monkeypatch, stelle):
    nr, r = _bestaetigt(srv, tmp_path, uhr), srv.kontext.registrierungen

    def kaputt(*a, **k):
        raise OSError("Platte voll")
    with monkeypatch.context() as m:
        m.setattr(f"wmscout.registrierung.{stelle}", kaputt)
        with pytest.raises((OSError, mandanten.MandantenFehler)):
            r.freigeben(nr)
    k = r.plattform.kunden().get("mueller-und-soehne-gmbh")
    assert k is None or k["status"] == WARTET                                                            # nie bedient
    if k:
        with pytest.raises(mandanten.MandantenFehler, match="begonnen"):
            r.ablehnen(nr)
    assert r.freigeben(nr)["kennung"] == "mueller-und-soehne-gmbh"
    assert len(r.plattform.zustimmungen("mueller-und-soehne-gmbh")) == 3


def test_begonnene_freischaltung_uebernimmt_keinen_fremden_mandanten(srv, tmp_path, uhr, monkeypatch):
    nr, r = _bestaetigt(srv, tmp_path, uhr), srv.kontext.registrierungen
    with r.plattform.db(schreiben=True) as con:                                                          # Kennung gemerkt, dann Abbruch …
        con.execute("UPDATE registrierungen SET kennung='mueller-und-soehne-gmbh' WHERE id=?", (nr,))
    r.plattform.anlegen("mueller-und-soehne-gmbh", GUT["firma"], "https://anders.test")                  # … und der Betreiber legt sie selbst an
    assert r.freigeben(nr)["kennung"] == "mueller-und-soehne-gmbh-2"


def test_gleichzeitig_freigeben_genau_ein_mandant(srv, pcfg, tmp_path, uhr):
    nr, erg = _bestaetigt(srv, tmp_path, uhr), []

    def los():
        try:
            erg.append(reg.Registrierungen(pcfg, tmp_path).freigeben(nr)["kennung"])
        except (ValueError, sqlite3.Error):
            pass
    t = [threading.Thread(target=los) for _ in range(4)]
    [x.start() for x in t]
    [x.join(60) for x in t]
    if not erg:                                                                                          # alle kamen sich in die Quere: erneut
        los()
    assert len(erg) == 1 and mandanten.kennungen(pcfg, tmp_path) == erg
    assert len(srv.kontext.registrierungen.plattform.zustimmungen(erg[0])) == 3


def test_ablehnen_loescht_und_gibt_adresse_frei(srv, tmp_path, uhr):
    nr, r = _bestaetigt(srv, tmp_path, uhr), srv.kontext.registrierungen
    assert b"anna@example.de" in r.plattform.pfad.read_bytes()
    r.ablehnen(nr)
    roh = r.plattform.pfad.read_bytes()
    assert antraege(srv) == [] and not any(x in roh for x in (b"anna@example.de", b"scrypt$", "Müller".encode()))
    neu = _bestaetigt(srv, tmp_path, uhr)
    assert neu > nr                                                                                      # Nummern werden nicht wiederverwendet
    r.freigeben(neu)
    with pytest.raises(reg.RegistrierungsFehler, match="schon freigeschaltet"):
        r.ablehnen(neu)


def test_betreiber_erfaehrt_von_jedem_antrag_und_kunde_von_der_freischaltung(srv, tmp_path, uhr):
    r = srv.kontext.registrierungen
    r.p.update(betreiber_email="chef@example.de", mails_je_tag=7)
    nrn = [_bestaetigt(srv, tmp_path, uhr, email=f"n{i}@example.de") for i in range(7)]
    assert len(mails(tmp_path, "registrierung_neu")) == 7
    assert antrag(srv, uhr, email="n8@example.de")[0] == 503                                             # Kontingent der Anträge erschöpft …
    assert r.freigeben(nrn[0])["mail"] is True                                                           # … die Freischaltung kommt trotzdem an


def test_ein_absender_sperrt_keine_fremde_adresse(srv, tmp_path, uhr):
    boese = {"X-Forwarded-For": "2001:db8:1:2::1"}
    assert [antrag(srv, uhr, passwort="angreifer99", kopf=boese)[0] for _ in range(3)] == [200, 200, 429]
    assert antrag(srv, uhr, kopf={"X-Forwarded-For": "10.0.0.7"})[0] == 200 and bestaetige(srv, tmp_path)[0] == 200
    assert "2001" not in repr(srv.kontext.ip_und_adresse._d) and "anna" not in repr(srv.kontext.ip_und_adresse._d)


def test_ipv6_zaehlt_je_anschluss(srv, uhr):
    s = [antrag(srv, uhr, email=f"n{i}@example.de", kopf={"X-Forwarded-For": f"2001:db8:1:2::{i}"})[0] for i in range(6)]
    assert s == [200] * 5 + [429]
    assert antrag(srv, uhr, email="x@example.de", kopf={"X-Forwarded-For": "2001:db8:1:3::1"})[0] == 200


def test_surrogate_ergeben_400(srv, uhr):
    f = formular(srv, uhr)
    for pfad, d in (("/api/registrierung", {**GUT, "formular": f, "passwort": "\ud800abcdefgh"}),
                    ("/api/registrierung", {**GUT, "formular": f, "firma": "ab\ud800"}),
                    ("/api/registrierung/bestaetigen", {"token": "\ud800", "passwort": "x"})):
        assert rufe(srv, "POST", pfad, d)[0] == 400


def test_vergebener_hostname_wird_uebersprungen(srv, tmp_path, uhr):
    r = srv.kontext.registrierungen
    r.plattform.anlegen("alt", "Alt", "https://neu-gmbh.scout.example.de")
    nr = _bestaetigt(srv, tmp_path, uhr, firma="Neu GmbH")
    with pytest.raises(mandanten.MandantenFehler):
        r.freigeben(nr, "xn--bse")
    assert antraege(srv)[0]["kennung"] is None                                                           # abgelehnter Wunsch bleibt nicht stehen
    assert r.freigeben(nr)["kennung"] == "neu-gmbh-2"


def test_hinweis_an_den_betreiber(srv, tmp_path, uhr):
    srv.kontext.registrierungen.p["betreiber_email"] = "chef@example.de"
    _bestaetigt(srv, tmp_path, uhr)
    m = mails(tmp_path, "registrierung_neu")[0]
    assert m["an"] == "chef@example.de" and "freigeben 1" in m["text"] and "anna@example.de" not in m["text"]


# ---------------------------------------------------------------- Zertifikatsprüfung, Altbestand, Kommandozeile
def test_tls_pruefung_nur_lokal_und_nur_fuer_aktive_kunden(srv, pcfg, tmp_path):
    p = Plattform(pcfg, tmp_path)
    p.anlegen("firma-a", "A", "https://firma-a.scout.example.de")
    p.anlegen("firma-b", "B", "https://firma-b.scout.example.de", status=WARTET)

    def frage(domain, **kw):
        return rufe(srv, "GET", f"/tls-pruefung?domain={domain}", **kw)[0]
    assert frage("firma-a.scout.example.de") == 200 and frage("scout.example.de") == 200
    assert frage("firma-b.scout.example.de") == frage("gibtsnicht.scout.example.de") == frage("") == 404
    assert frage("firma-a.scout.example.de", host="scout.example.de") == 404
    assert frage("firma-a.scout.example.de", kopf={"X-Forwarded-For": "1.2.3.4"}) == 404


def test_migration_eines_bestehenden_verzeichnisses(pcfg, tmp_path, monkeypatch):
    from wmscout import plattform
    with monkeypatch.context() as m:
        m.setattr(plattform, "SCHEMA", 1)
        p = Plattform(pcfg, tmp_path)
        mandanten.anlegen(pcfg, tmp_path, "firma-a", "A", "https://a.test")
        p.abgleich()
        p.zustimmung_merken("firma-a", "agb", "0.9", "Anna")
    p, fehler = Plattform(pcfg, tmp_path), []

    def oeffne():                                                                                        # App und Registrierung starten gleichzeitig
        try:
            Plattform(pcfg, tmp_path).kunden()
        except Exception as e:  # noqa: BLE001
            fehler.append(e)
    t = [threading.Thread(target=oeffne) for _ in range(4)]
    [x.start() for x in t]
    [x.join(30) for x in t]
    assert fehler == [] and reg.Registrierungen(pcfg, tmp_path).liste() == []
    assert p.kunden()["firma-a"]["status"] == AKTIV and p.zustimmungen("firma-a")[0]["version"] == "0.9"
    assert len(list((p.wurzel / plattform.SICHERUNGEN).glob(f"*vor-v{plattform.SCHEMA}*.sqlite"))) >= 1


def test_cli(pcfg, tmp_path):
    r = reg.Registrierungen(pcfg, tmp_path, lambda: datetime.now())
    for i in range(2):
        r.beantragen({**GUT, "email": f"n{i}@example.de"}, {"agb": "1.0", "av": "1.0"})
        r.bestaetigen(token(tmp_path), "sicher1234")
    pcfg["konto_mails"]["aktiv"] = False
    s = _scout(pcfg, tmp_path, "registrierung", "liste")
    assert s.returncode == 0 and "2 warten auf Freischaltung" in s.stdout and "scrypt" not in s.stdout, s.stderr
    s = _scout(pcfg, tmp_path, "registrierung", "freigeben", "1", "--kennung", "www")
    assert s.returncode != 0 and "reserviert" in s.stderr and "Traceback" not in s.stderr
    s = _scout(pcfg, tmp_path, "registrierung", "freigeben", "1")
    assert s.returncode == 0 and "https://mueller-und-soehne-gmbh.scout.example.de" in s.stdout and "KEINE Mail" in s.stdout, s.stderr
    assert _scout(pcfg, tmp_path, "registrierung", "ablehnen", "2").returncode != 0
    assert _scout(pcfg, tmp_path, "registrierung", "ablehnen", "2", "--bestaetigt").returncode == 0
    s = _scout(pcfg, tmp_path, "plattform", "--port", "0")
    assert s.returncode != 0 and "startet nicht" in s.stderr and "konto_mails" in s.stderr
