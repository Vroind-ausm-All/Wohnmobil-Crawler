"""P8b-05 (ADR-077): Einstellungen in der Oberfläche – feste Grenzen, sofortige Wirkung, eigene Texte ohne Codeausführung, Migration v26."""
# ruff: noqa: F811 – Fixtures aus anderen Testmodulen werden importiert und als Parameter genutzt
from __future__ import annotations

import copy
import json
import shutil
import threading
import time

import pytest

from tests.daten import BASIS
from tests.test_cli import _scout
from tests.test_handy import Client
from tests.test_kontomail import mserver, w  # noqa: F401 – Fixtures
from wmscout import benachrichtigung, mandanten, migrationen
from wmscout import firmeneinstellungen as fe
from wmscout.bewertung import anschreiben as an
from wmscout.bewertung.rechner import Rechner
from wmscout.datenbank import Datenbank
from wmscout.normalisierung.fahrzeug import ergaenze_fahrzeug
from wmscout.team import TeamSpeicher
from wmscout.web.portal import erstelle_portal

URL = "/api/einstellungen"
BRIEF = "{{ anrede }}\n\n{% if mit_angebot %}Ich biete {{ erstangebot | euro }}.{% else %}Bitte Angaben ergänzen.{% endif %}\n{{ firma }}"


@pytest.fixture
def k(mserver):
    return mserver.mandanten["firma-a"][0]


@pytest.fixture
def anna(mserver):
    return Client(mserver.server_address[1], host="a.test").anmelden("Anna")


@pytest.fixture
def e(cfg, db):
    return fe.Firmeneinstellungen(cfg, db, BASIS)


def auto(**mehr):
    return ergaenze_fahrzeug({"id": "1", "preis": 42900, "ez_jahr": 2017, "km": 85000, "titel": "Knaus Sky TI 650 MEG", "beschreibung": "Markise",
                              "suche": "Teilintegrierter", "ort": "70173 Stuttgart", "vb": True, **mehr})


def felder(gruppen):
    return {f["schluessel"]: f for g in gruppen for f in g["felder"]}


# ---------------------------------------------------------------- Oberfläche und Rechte
def test_speichern_wirkt_sofort_mit_audit(k, anna, caplog):
    caplog.set_level("INFO")
    vorher = Rechner(k.cfg).bewerte(auto(), []).max_ek
    s, d, _ = anna("POST", URL, {"werte": {"anschreiben.firma": " Neue  Firma GmbH ", "rechner.ziel_marge_prozent": 25, "team.reservierung_tage": 5,
                                           "whatsapp.empfaenger_treffer": ["0170 1234567", "", "+49 170 1234567"]}})
    assert s == 200 and sorted(d["geaendert"]) == ["anschreiben.firma", "rechner.ziel_marge_prozent", "team.reservierung_tage", "whatsapp.empfaenger_treffer"]
    assert anna("GET", "/api/ich")[1]["firma"]["firma"] == "Neue Firma GmbH" and "Neue Firma GmbH" in anna("GET", "/einstellungen")[1]
    assert k.cfg["rechner"]["ziel_marge_prozent"] == 0.25 and Rechner(k.cfg).bewerte(auto(), []).max_ek < vorher
    assert k.deal.cfg is k.cfg is k.ankauf.cfg and k.reservierung_tage == 5 and k.whatsapp.cfg["empfaenger_treffer"] == ["+491701234567"]
    f = felder(anna("GET", URL)[1]["gruppen"])["rechner.ziel_marge_prozent"]
    assert (f["wert"], f["grundwert"], f["geaendert"], f["geaendert_von"]) == (25, 12, True, "Anna")
    audit = [(a["nutzer"], a["objekt"]) for a in k.audit.liste() if a["aktion"] == "einstellung"]
    assert sorted(audit) == [("Anna", x) for x in sorted(d["geaendert"])]
    assert "1701234567" not in caplog.text and "1701234567" not in str(k.audit.liste())
    # zurück auf den Grundwert: Eintrag verschwindet, die Datei gilt wieder
    assert anna("POST", URL, {"werte": {"rechner.ziel_marge_prozent": None, "team.reservierung_tage": 2}})[0] == 200
    assert k.cfg["rechner"]["ziel_marge_prozent"] == 0.12 and k.reservierung_tage == 2
    assert {r[0] for r in k.db.con.execute("SELECT schluessel FROM einstellungen")} == {"anschreiben.firma", "whatsapp.empfaenger_treffer"}
    assert anna("POST", URL, {"werte": {"team.reservierung_tage": 2}})[1]["geaendert"] == []


def test_nur_inhaber(k, mserver):
    port = mserver.server_address[1]
    k.team.nutzer_anlegen("Stand", "sicher1234", "haendler", standort_id=k.haendler.standort_anlegen("S", "70173", "Stuttgart"))
    for name in ("Mia", "Stand"):
        c = Client(port, host="a.test").anmelden(name)
        assert c("GET", "/einstellungen")[0] == c("GET", URL)[0] == 403
        assert c("POST", URL, {"werte": {"anschreiben.firma": "X"}})[0] == c("POST", URL + "/vorschau", {"schluessel": "anschreiben.vorlage_text",
                                                                                                       "text": "x"})[0] == 403
    assert Client(port, host="a.test")("GET", URL)[0] == 401
    assert k.db.con.execute("SELECT COUNT(*) FROM einstellungen").fetchone()[0] == 0


def test_andere_mandanten_und_versand_unberuehrt(k, anna):
    """Konten, Adressen, Pfade und Fristen bleiben beim Betreiber."""
    vorher = copy.deepcopy(k.cfg)
    for s in ("email.aktiv", "email.smtp_server", "whatsapp.aktiv", "app.oeffentliche_url", "ausgabe.datenbank", "suchen", "anschreiben.vorlage",
              "datenschutz.automatisch", "__class__", "rechner", "\ud800"):
        st, d, _ = anna("POST", URL, {"werte": {s: "x", "anschreiben.ort": "Ulm"}})
        assert st == 400 and "gibt es nicht" in str(d["felder"])
    for quatsch in (None, [], "x", {}):
        assert anna("POST", URL, {"werte": quatsch})[0] == 400
    assert k.cfg == vorher


# ---------------------------------------------------------------- Grenzen
@pytest.mark.parametrize("schluessel, wert", [
    ("anschreiben.firma", ""), ("anschreiben.firma", "x" * 101), ("anschreiben.firma", "a\ud800"), ("anschreiben.firma", 5), ("anschreiben.firma", "a\x00b"),
    ("anschreiben.plz", "00000"), ("anschreiben.plz", "7437"), ("anschreiben.plz", "٧٤٣٥٤"),
    ("rechner.ziel_marge_prozent", 41), ("rechner.ziel_marge_prozent", "12"),
    ("rechner.ziel_marge_prozent", True), ("rechner.ziel_marge_prozent", float("nan")), ("rechner.ziel_marge_prozent", float("inf")),
    ("rechner.ziel_marge_min", 1.5), ("rechner.ziel_marge_min", -1), ("rechner.ziel_marge_min", 10**400), ("rechner.ziel_marge_prozent", 10**400),
    ("rechner.differenzbesteuerung", 1),
    ("anschreiben.ab_ampel", "grau"), ("anschreiben.ab_ampel", []), ("filter.sperrbegriffe", "nur privat"), ("filter.sperrbegriffe", ["ab"]),
    ("filter.sperrbegriffe", [f"Begriff {i}" for i in range(101)]), ("filter.preis_min", 200_000), ("filter.ez_ab_jahr", 2099),
    ("rechner.ampel.gruen_bis", 130), ("email.empfaenger", "a@b.de\nBcc: x@y.de"), ("email.empfaenger", "quatsch"),
    ("whatsapp.empfaenger_treffer", ["abc"]), ("whatsapp.empfaenger_treffer", ["12"]), ("anschreiben.vorlage_text", " ")], ids=lambda x: ascii(x)[:30])
def test_ungueltige_werte(e, cfg, schluessel, wert):
    vorher = copy.deepcopy(cfg)
    with pytest.raises(fe.EinstellungsFehler) as f:
        e.speichere({schluessel: wert, "anschreiben.ort": "Ulm"}, None)
    assert f.value.felder[schluessel] and cfg == vorher                                                  # alles oder nichts
    assert e.con.execute("SELECT COUNT(*) FROM einstellungen").fetchone()[0] == 0


def test_felder_passen_zur_konfiguration(e, cfg):
    """Jeder ausgelieferte Grundwert liegt in seinen Grenzen, jede Grenze hält die Prüfungen vom Start ein."""
    for f in fe.FELDER.values():
        wert = e._grundwert(f.schluessel)
        if f.typ == "vorlage":
            assert "Verfügbare Felder" not in wert and an.pruefe_vorlage(cfg, BASIS, wert, fe.VORLAGEN[f.schluessel])
            assert e.speichere({f.schluessel: wert.replace("\n", "\r\n")}, None) == []                   # unverändert = Grundwert
        else:
            assert f.aus_eingabe(f.anzeige(wert)) == wert, f.schluessel
        if f.typ in ("ganz", "prozent") and "ampel" not in f.schluessel and f.schluessel != "filter.ez_ab_jahr":
            for grenze in (f.von, f.bis):
                probe = copy.deepcopy(cfg)
                fe._setze(probe, f.pfad, grenze)
                fe.pruefe_gesamt(probe, BASIS)
                assert Rechner(probe).bewerte(auto(), []).max_ek >= 0


def test_pruefung_wie_beim_start(e, cfg, monkeypatch):
    def kaputt(c, basis):
        raise ValueError("passt nicht")
    monkeypatch.setattr(fe, "pruefe_gesamt", kaputt)
    with pytest.raises(fe.EinstellungsFehler) as f:
        e.speichere({"anschreiben.ort": "Ulm"}, None)
    assert f.value.felder == {"": "passt nicht"} and cfg["anschreiben"]["ort"] != "Ulm"


# ---------------------------------------------------------------- eigene Texte
def test_eigener_text(cfg, e):
    e.speichere({"anschreiben.vorlage_text": BRIEF, "nachfassen.vorlage_text": "Noch da? {{ fall }}"}, None)
    s, a = an.Anschreiber(cfg, BASIS), auto()
    b = Rechner(cfg).bewerte(a, [])
    # nach einer Bedingung am Zeilenende entfällt der Umbruch – wie in den mitgelieferten Texten
    assert s.text(a, b) == f"Hallo,\n\nIch biete {an.euro(b.erstangebot)}.Muster Reisemobile GmbH"
    assert s.nachfass({**a, "kontaktiert_am": "2026-10-01T10:00:00"}, b)[0] == "Noch da? steht"
    e.speichere({"anschreiben.vorlage_text": None}, None)
    assert "gewerblicher Ankäufer" in an.Anschreiber(cfg, BASIS).text(a, b)


@pytest.mark.parametrize("text", [
    "{{ firma.__class__ }}", "{{ firma['x'] }}", "{{ ''.join(firma) }}", "{% for x in firma %}a{% endfor %}", "{% set x = 1 %}a", "{{ 'a' * 999999999 }}",
    "{{ 9 ** 9999999 }}", "{% include 'login.html' %}", "{% macro x() %}{% endmacro %}a", "{{ range(9) }}", "{{ cycler }}", "{{ max_ek | euro }}",
    "{{ firma | upper }}", "{{ firma | euro(1) }}", "{{ firma ~ firma }}", "{{ [firma] }}", "{{ firma is defined }}", "{{ self }}", "{{ unbekannt }}",
    "{% if ez_jahr %}offen", "{{ firma", "{% filter upper %}a{% endfilter %}", "{{ " + "(" * 2000 + "firma" + ")" * 2000 + " }}",
    "{% if vb %}" * 150 + "a" + "{% endif %}" * 150, "{{ " + "not " * 1200 + "vb }}", "{{ " + "9" * 5000 + " }}",
    "{% if ez_jahr > 2000 %}a{% endif %}b", "{{ km | tsd }}",
    "Ihr {{ marke }}", "{{ vb }}", "{{ name }}", "{{ '\\ud800' }}a", "{{ '\\x00' }}a", "{{ 1e308 | tsd }}", "{{titel}}" * 600,
    "{% autoescape true %}a{% endautoescape %}", "{% if vb %}a{% endif %}", "{{ alter + 1 }}", "a" * 6001,
    "{% extends 'login.html' %}", "{% raw %}"], ids=lambda x: x[:25])
def test_nicht_erlaubte_texte(cfg, e, text):
    beginn = time.monotonic()
    with pytest.raises(fe.EinstellungsFehler) as f:
        e.speichere({"anschreiben.vorlage_text": text}, None)
    meldung = f.value.felder["anschreiben.vorlage_text"]
    assert meldung and "None" not in meldung and "digits" not in meldung and time.monotonic() - beginn < 3 and "vorlage_text" not in cfg["anschreiben"]


def test_felder_entsprechen_dem_kontext(cfg):
    a = auto()
    b = Rechner(cfg).bewerte(a, [])
    assert set(an.kontext(a, b, cfg)) - {"max_ek"} == an.FELDER_BRIEF
    assert set(an.nachfass_kontext(a, b, cfg, None)) - {"max_ek"} == an.FELDER_NACHFASS


def test_unpassender_text_verhindert_die_liste_nicht(cfg, caplog):
    cfg["anschreiben"]["vorlage_text"] = "{% if ez_jahr > 2000 %}a{% endif %}b"
    a = auto(ez_jahr=None)
    assert "gewerblicher Ankäufer" in an.Anschreiber(cfg, BASIS).text(a, Rechner(cfg).bewerte(a, [])) and "nicht verwendbar" in caplog.text


def test_vorschau(k, anna):
    s, d, _ = anna("POST", URL + "/vorschau", {"schluessel": "anschreiben.vorlage_text", "text": BRIEF})
    assert s == 200 and d["vorschau"].startswith("Hallo") and "€" in d["vorschau"]
    s, d, _ = anna("POST", URL + "/vorschau", {"schluessel": "anschreiben.vorlage_text", "text": "a\n{{ quatsch }}"})
    assert s == 400 and d["fehler"] == "Zeile 2: Das Feld „quatsch“ gibt es nicht"
    assert anna("POST", URL + "/vorschau", {"schluessel": "ausgabe.ordner", "text": "a"})[0] == 400
    assert k.db.con.execute("SELECT COUNT(*) FROM einstellungen").fetchone()[0] == 0
    assert not [a for a in k.audit.liste() if "vorschau" in a["pfad"]]


def test_eigener_text_nennt_nur_erlaubte_betraege(cfg, e):
    """F14/ADR-022 gelten auch für eigene Texte; „steht weiterhin“ nur, wenn ein Betrag genannt wurde."""
    kontakt = {"kontaktiert_am": "2026-10-01T10:00:00"}
    e.speichere({"anschreiben.vorlage_text": "Hallo{% if erstangebot %}, ich biete {{ erstangebot | euro }}{% endif %}"}, None)
    a, s = auto(), an.Anschreiber(cfg, BASIS)
    b = Rechner(cfg).bewerte(a, [])
    assert s.text(a, b) == f"Hallo, ich biete {an.euro(b.erstangebot)}" and s.betrag(a, b) == b.erstangebot
    fremd = {**a, "ausland": "FR"}
    assert s.text(fremd, b) == "Hallo" and s.betrag(fremd, b) is None
    e.speichere({"anschreiben.vorlage_text": "Hallo, ist das Fahrzeug noch da?"}, None)
    s = an.Anschreiber(cfg, BASIS)
    text, betrag = s.nachfass({**a, **kontakt}, b)
    assert s.betrag(a, b) is None and betrag is None and "€" not in text and "noch zu haben" in text
    text, betrag = s.nachfass({**a, **kontakt, "angebot_betrag": 30000}, b)                               # selbst vermerktes Angebot zählt weiter
    assert betrag == 30000 and "30.000 €" in text
    e.speichere({"nachfassen.vorlage_text": "Noch da?"}, None)
    assert an.Anschreiber(cfg, BASIS).nachfass({**a, **kontakt, "angebot_betrag": 30000}, b) == ("Noch da?", None)


def test_mandant_sieht_keine_kontaktdaten_der_hauptfirma(cfg, tmp_path):
    cfg["mandanten"] = {"ordner": str(tmp_path / "mandanten")}
    cfg["email"].update(aktiv=True, empfaenger="chef@hauptfirma.example")
    cfg["whatsapp"]["empfaenger_treffer"] = ["+491719999999"]
    cfg["anschreiben"].update(ansprechpartner="Haupt Chef", telefon="0711 999999", ort="Hauptort", plz="70173")
    mandanten.anlegen(cfg, tmp_path, "firma-n", "Firma N", "https://n.test")
    m = mandanten.mandant_cfg(cfg, tmp_path, "firma-n")
    db = Datenbank(str(tmp_path / "n.sqlite"))
    text = json.dumps(fe.Firmeneinstellungen(m, db, BASIS).uebersicht(), ensure_ascii=False)
    for x in ("hauptfirma", "9999999", "Haupt Chef", "0711 999999", "Hauptort", "70173"):
        assert x not in text
    a = auto()
    brief = an.Anschreiber(m, BASIS).text(a, Rechner(m).bewerte(a, []))
    assert "Ankäufer (Firma N)." in brief and brief.endswith("Viele Grüße\nFirma N") and cfg["email"]["empfaenger"] == "chef@hauptfirma.example"
    db.con.close()


def test_postfach_import_rechnet_mit_den_einstellungen(cfg, tmp_path, monkeypatch):
    import scout
    cfg["mandanten"] = {"ordner": str(tmp_path / "mandanten")}
    mandanten.anlegen(cfg, tmp_path, "firma-n", "Firma N", "https://n.test")
    m = mandanten.mandant_cfg(cfg, tmp_path, "firma-n")
    db = Datenbank(m["ausgabe"]["datenbank"])
    fe.Firmeneinstellungen(m, db, BASIS).speichere({"rechner.ziel_marge_prozent": 30}, None)
    db.con.close()
    benutzt = []
    monkeypatch.setattr(scout, "eingang_pruefen", lambda *a: None)
    monkeypatch.setattr(scout.Importer, "importiere_mails", lambda *a: {"dateien": 1, "neu": 0, "preis": 0, "bekannt": 0})
    monkeypatch.setattr(scout, "bewerte_alle", lambda c, *a, **k: benutzt.append(c["rechner"]["ziel_marge_prozent"]) or [])
    fehler = []
    scout._postfach_einlesen(cfg, ["firma-n"], fehler)
    assert fehler == [] and benutzt == [0.3]


def test_csrf(k, anna):
    anna.csrf = "falsch"
    for pfad, d in ((URL, {"werte": {"anschreiben.ort": "Ulm"}}), (URL + "/vorschau", {"schluessel": "anschreiben.vorlage_text", "text": "a"})):
        assert anna("POST", pfad, d)[0] == 403
    assert k.cfg["anschreiben"]["ort"] != "Ulm"


# ---------------------------------------------------------------- Start, andere Prozesse, Suchlauf
def test_neustart_und_unbrauchbare_eintraege(cfg, db, caplog):
    roh = copy.deepcopy(cfg)
    fe.Firmeneinstellungen(cfg, db, BASIS).speichere({"anschreiben.ort": "Ulm", "nachfassen.nach_tagen": 7}, None)
    zeilen = [("rechner.ziel_marge_prozent", "9.5"), ("app.oeffentliche_url", '"https://boese.test"'), ("filter.km_max", "{kaputt"),
              ("anschreiben.vorlage_text", json.dumps("{{ firma.__class__ }}"))]
    db.con.executemany("INSERT INTO einstellungen (schluessel, wert, geaendert_am) VALUES (?,?,'2026-12-27')", zeilen)
    db.con.commit()
    neu = copy.deepcopy(roh)
    fe.Firmeneinstellungen(neu, db, BASIS)
    assert neu["anschreiben"].pop("ort") == "Ulm" and neu["nachfassen"].pop("nach_tagen") == 7
    roh["anschreiben"].pop("ort"), roh["nachfassen"].pop("nach_tagen")
    assert neu == roh and caplog.text.count("passt nicht") == 4                                           # Grundwerte, Start gelingt


def test_nach_aenderung_der_datei_kein_widerspruch(cfg, db, caplog):
    roh = copy.deepcopy(cfg)
    fe.Firmeneinstellungen(cfg, db, BASIS).speichere({"filter.preis_min": 100_000}, None)
    db.con.execute("INSERT INTO einstellungen (schluessel, wert, geaendert_am) VALUES ('whatsapp.empfaenger_treffer', '[\"0170 12a4567\"]', '2026-12-27')")
    roh["filter"]["preis_max"] = 50_000
    e = fe.Firmeneinstellungen(roh, db, BASIS)
    assert roh["filter"]["preis_min"] == 5000 and "filter.preis_min" in caplog.text and "12a4567" not in caplog.text
    assert e.speichere({"filter.preis_min": None}, None) == ["filter.preis_min"]                         # übergangene Einträge lassen sich entfernen


def test_portal_uebernimmt_aenderungen_ohne_neustart(cfg, db, tmp_path):
    shutil.copytree(BASIS / "vorlagen", tmp_path / "vorlagen")
    cfg["portal"].update(aktiv=True, vertrauter_proxy=False)
    zweite = Datenbank(cfg["ausgabe"]["datenbank"])                                                      # wie die Team-App: eigener Prozess
    app = fe.Firmeneinstellungen(copy.deepcopy(cfg), zweite, BASIS)
    srv = erstelle_portal(cfg, db, tmp_path, "s" * 40, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = Client(srv.server_address[1])
        assert "Neue Portalfirma" not in str(c("GET", "/verkaufen")[1])
        app.speichere({"anschreiben.firma": "Neue Portalfirma"}, None)
        assert "Neue Portalfirma" in str(c("GET", "/verkaufen")[1])
    finally:
        srv.shutdown()
        srv.server_close()
        zweite.con.close()


def test_suchlauf_nutzt_eine_momentaufnahme(k, mserver):
    lauf = mserver.mandanten["firma-a"][1]
    kopie = lauf.cfg_kopie()
    k.firma.speichere({"anschreiben.ort": "Ulm"}, None)
    assert kopie["anschreiben"]["ort"] != "Ulm" and lauf.cfg_kopie()["anschreiben"]["ort"] == "Ulm"


def test_treffer_mail_ohne_empfaenger_aus(cfg, monkeypatch):
    monkeypatch.setattr(benachrichtigung.smtplib, "SMTP", lambda *a, **kw: pytest.fail("keine Mail erwartet"))
    monkeypatch.setenv(cfg["email"]["passwort_env"], "x")
    cfg["email"].update(aktiv=True, empfaenger="", nur_bei_neuen_treffern=False)
    benachrichtigung.sende_mail(cfg, [], {})


def test_cli_rechnet_mit_den_einstellungen(cfg, tmp_path):
    db = Datenbank(cfg["ausgabe"]["datenbank"])
    fe.Firmeneinstellungen(copy.deepcopy(cfg), db, BASIS).speichere({"anschreiben.firma": "Aus der Oberfläche"}, None)
    db.con.close()
    s = _scout(cfg, tmp_path, "rechne", "--preis", "42900", "--ez", "2017", "--km", "85000", "--titel", "Knaus Sky TI 650 MEG", "--anschreiben")
    assert s.returncode == 0 and "Aus der Oberfläche" in s.stdout, s.stderr


def test_gleichzeitig_speichern_und_bewerten(k, mserver):
    port, fehler = mserver.server_address[1], []

    def los(i):
        c = Client(port, host="a.test").anmelden("Anna")
        for n in range(4):
            fehler.extend(s for s in (c("POST", URL, {"werte": {"rechner.ziel_marge_min": 1000 + i * 10 + n}})[0], c("GET", "/")[0]) if s != 200)
    th = [threading.Thread(target=los, args=(i,)) for i in range(3)]
    [t.start() for t in th]
    [t.join(60) for t in th]
    assert fehler == [] and k.cfg["rechner"]["ziel_marge_min"] == json.loads(k.db.con.execute("SELECT wert FROM einstellungen").fetchone()[0])


# ---------------------------------------------------------------- Migration
def test_migration_v25_mit_altbestand(tmp_path):
    pfad = tmp_path / "alt.sqlite"
    with pytest.MonkeyPatch.context() as m:
        m.setattr(migrationen, "SCHRITTE", {n: f for n, f in migrationen.SCHRITTE.items() if n <= 25})
        m.setattr(migrationen, "AKTUELLE_VERSION", 25)
        db = Datenbank(str(pfad), str(tmp_path / "s"))
        TeamSpeicher(db, tmp_path).nutzer_anlegen("Alt", "sicher1234", "inhaber")
        db.con.close()
    assert migrationen.migriere(pfad, tmp_path / "s") == list(range(26, migrationen.AKTUELLE_VERSION + 1))
    assert migrationen.migriere(pfad, tmp_path / "s") == []
    kopie, = [p for p in (tmp_path / "s").iterdir() if "vor-v" in p.name]
    assert migrationen.lese_version(kopie) == 25
    db = Datenbank(str(pfad), str(tmp_path / "s"))
    assert db.con.execute("SELECT name FROM nutzer").fetchone()[0] == "Alt" and db.con.execute("SELECT COUNT(*) FROM einstellungen").fetchone()[0] == 0
    migrationen._schritt_26(db.con)                                                                      # erneut ausführbar
    db.con.close()
