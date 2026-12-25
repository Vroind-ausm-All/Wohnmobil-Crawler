"""P8a-02 / P8a-04 (ADR-072): Einrichtungsseite „Eingang“ und Quellenstatus je Kunde – Adresse anzeigen, anlegen, neu erzeugen (nur
Inhaber, alte ungültig), Stand „letzte Mail am …“, Warnung, nicht erkannte Mails, Zahlen je Weg, Trennung der Mandanten.

GRENZE: Postfach und Mails sind nachgebildet (``FakeImap``, tests/nachgebildet_mails.py). Ein echtes Postfach ist **nicht geprüft**.
"""
# ruff: noqa: F811 – Fixtures werden importiert und als Parameter genutzt
from __future__ import annotations

import json
import os
import re
import shutil
import stat as statmod
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from tests.daten import BASIS
from tests.nachgebildet_mails import nachgebildet_mail, nachgebildet_md_mail
from tests.test_handy import Client
from tests.test_postfach import DOMAIN, FakeImap, adr, an, grund, lauf, suffix  # noqa: F401 – Fixture grund
from tests.test_team_bearbeitung import lokal, server  # noqa: F401 – Fixtures
from wmscout import laufprotokoll as lp
from wmscout import mandanten
from wmscout.app import erstelle_server_mandanten
from wmscout.audit import einordnen
from wmscout.eingang import einrichtung as ei
from wmscout.eingang import postfach
from wmscout.eingang.email import mail_ordner
from wmscout.web.api import _haendler_erlaubt

JETZT = datetime(2026, 12, 20, 12, 0)
ADRESSE = re.compile(r"eingang\+firma-a\.[a-z2-7]{16}@" + re.escape(DOMAIN))


def ordner(grund, tmp_path, k="firma-a") -> Path:
    return mandanten.ordner(grund, tmp_path, k)


# ---------------------------------------------------------------- 1. Fachlogik (ohne Netz, ohne Datenbank)
def test_warnung_tage_konfiguration():
    assert ei.warnung_tage({}) == ei.STANDARD_WARNUNG_TAGE and ei.warnung_tage({"postfach": {"warnung_tage": 7}}) == 7
    for falsch in (0, 61, "3", True, 2.5):
        with pytest.raises(ValueError, match="warnung_tage"):
            ei.warnung_tage({"postfach": {"warnung_tage": falsch}})


def test_warnung_ab_schwelle_und_ohne_adresse_keine():
    assert ei.warnung({"letzte_suchagent": None, "adresse_seit": None}, JETZT, 3) is None
    assert ei.warnung({"letzte_suchagent": JETZT - timedelta(days=2), "adresse_seit": JETZT - timedelta(days=30)}, JETZT, 3) is None
    assert ei.warnung({"letzte_suchagent": JETZT - timedelta(days=3), "adresse_seit": None}, JETZT, 3) == {"tage": 3, "nie": False}
    assert ei.warnung({"letzte_suchagent": None, "adresse_seit": JETZT - timedelta(days=5)}, JETZT, 3) == {"tage": 5, "nie": True}
    assert ei.warnung({"letzte_suchagent": None, "adresse_seit": JETZT - timedelta(days=1)}, JETZT, 3) is None


def test_stand_merken_und_lesen(tmp_path):
    assert ei.stand_lesen(tmp_path) == {"letzte_mail": None, "letzte_suchagent": None, "adresse_seit": None}
    ei.stand_merken(tmp_path, suchagent=True, jetzt=JETZT - timedelta(days=2))
    ei.stand_merken(tmp_path, suchagent=False, jetzt=JETZT)                        # z. B. Bestätigungsmail: nur „letzte Mail“
    s = ei.stand_lesen(tmp_path)
    assert s["letzte_mail"] == JETZT and s["letzte_suchagent"] == JETZT - timedelta(days=2)
    datei = tmp_path / "daten" / ei.STAND_DATEI
    if os.name == "posix":
        assert statmod.S_IMODE(datei.stat().st_mode) == 0o600
    datei.write_text("kaputt", encoding="utf-8")
    assert ei.stand_lesen(tmp_path)["letzte_mail"] is None                         # unbrauchbar → wie nie
    ei.stand_merken(tmp_path, suchagent=False, jetzt=JETZT)
    assert ei.stand_lesen(tmp_path)["letzte_mail"] == JETZT and ei.stand_lesen(tmp_path)["letzte_suchagent"] is None


def _lf(art, tage_her, neu=0, ende=True, ergebnis="ok"):
    start = (JETZT - timedelta(days=tage_her)).isoformat(timespec="seconds")
    return {"art": art, "start": start, "ende": start if ende else None, "neu": neu, "ergebnis": ergebnis}


def test_quellenstatus_zaehlt_je_weg_und_zeitraum():
    laeufe = [_lf("mails", 0, 3), _lf("mails", 6, 2), _lf("mails", 20, 5), _lf("seiten", 10, 4), _lf("dateiupload", 29, 1),
              _lf("suchlauf", 1, 7), _lf("mails", 0, 9, ende=False), _lf("mails", 31, 50), _lf("unbekannt", 0, 99)]
    q = ei.quellenstatus(laeufe, JETZT)
    assert q["mail"]["tage"] == {"7": {"vorgaenge": 2, "neu": 5, "fehlgeschlagen": 0},
                                 "30": {"vorgaenge": 3, "neu": 10, "fehlgeschlagen": 0}}                 # laufend und älter zählen nicht
    assert q["upload"]["tage"] == {"7": {"vorgaenge": 0, "neu": 0, "fehlgeschlagen": 0}, "30": {"vorgaenge": 2, "neu": 5, "fehlgeschlagen": 0}}
    assert q["api"]["tage"]["7"] == {"vorgaenge": 1, "neu": 7, "fehlgeschlagen": 0}
    assert q["mail"]["letzte"].startswith("2026-12-20") and q["mail"]["hinweis"] is None
    assert "letzten 7 Tagen kein Eingang" in q["upload"]["hinweis"]                                   # Lücke: vorher ja, jetzt nicht
    leer = ei.quellenstatus([], JETZT, mail_erwartet=True)
    assert "30 Tagen kein Mail-Eingang" in leer["mail"]["hinweis"] and leer["upload"]["hinweis"] is None
    assert ei.quellenstatus([], JETZT)["mail"]["hinweis"] is None                                     # ohne Adresse keine Erwartung


def test_quellenstatus_fehlgeschlagene_zaehlen_nicht_als_eingang():
    laeufe = [_lf("mails", d, 0, ergebnis=e) for d, e in ((0, "fehler"), (2, "abgebrochen"), (3, "gesperrt"))] + [_lf("mails", 10, 2)]
    m = ei.quellenstatus(laeufe, JETZT, mail_erwartet=True)["mail"]
    assert m["tage"]["7"] == {"vorgaenge": 0, "neu": 0, "fehlgeschlagen": 3} and m["tage"]["30"]["vorgaenge"] == 1
    assert "3 fehlgeschlagene Vorgänge" in m["hinweis"] and m["letzte"].startswith("2026-12-10")         # letzter ohne Fehler


def test_nicht_erkannte_mails_betreff_auszug_und_grenzen(tmp_path):
    o = tmp_path / "nicht_erkannt"
    o.mkdir()
    gmail = nachgebildet_mail("forwarding-noreply@google.com", "(#123456) Gmail-Weiterleitungsbestätigung – Mails empfangen", None,
                              "Bestätigungscode: 123456\n\nhttps://mail.google.com/bestaetigen?x=1").as_bytes()
    (o / "a.eml").write_bytes(gmail)
    html = nachgebildet_mail("info@anbieter.example", "=?utf-8?q?Gr=C3=BC=C3=9Fe?=", "<p>Hallo <b>Welt</b></p><script>boese()</script>",
                             None).as_bytes()
    (o / "b.eml").write_bytes(html)
    (o / "c.eml").write_bytes(b"\x00\x01binaer")
    (o / "notiz.txt").write_text("keine Mail", encoding="utf-8")
    for i, n in enumerate(("a.eml", "b.eml", "c.eml")):
        os.utime(o / n, (1_700_000_000 + i * 60,) * 2)
    liste = ei.nicht_erkannte_mails(tmp_path)
    assert [x["datei"] for x in liste] == ["c.eml", "b.eml", "a.eml"]                                 # neueste zuerst, nur .eml
    c, b, a = liste
    assert a["absender"] == "google.com" and "123456" in a["betreff"] and "Bestätigungscode: 123456" in a["auszug"]
    assert b["betreff"] == "Grüße" and b["auszug"] == "Hallo Welt"                                    # HTML ohne Tags und Skript
    assert c["hinweis"].startswith("nicht lesbar") and c["betreff"] is None
    assert len(ei.nicht_erkannte_mails(tmp_path, anzahl=1)) == 1
    assert ei.nicht_erkannte_mails(tmp_path / "fehlt") == []
    gross = o / "e.eml"                                                                               # größer als gelesen wird
    gross.write_bytes(nachgebildet_mail("x@y.example", "Groß", None, "G" * (ei.MAX_LESEN * 3)).as_bytes())
    e = ei.nicht_erkannte_mails(tmp_path)[0]
    assert e["datei"] == "e.eml" and e["betreff"] == "Groß" and len(e["auszug"]) == ei.MAX_AUSZUG
    gross.unlink()
    lang = nachgebildet_mail("x@y.example", "B" * 500, None, "T" * 5000).as_bytes()
    (o / "d.eml").write_bytes(lang)
    d = ei.nicht_erkannte_mails(tmp_path)[0]
    assert len(d["betreff"]) == ei.MAX_BETREFF and len(d["auszug"]) == ei.MAX_AUSZUG


def test_nicht_erkannte_mails_praeparierte_html_mails_schnell(tmp_path):
    """QA M1: viele offene <script> brachten den Regex-Filter auf ca. 1,5 s je Mail – jetzt linear und nur 64 kB je Mail."""
    o = tmp_path / "nicht_erkannt"
    o.mkdir()
    boese = "<p>Text</p>" + "<script>x" * 20_000 + "<style>y" * 20_000
    for i in range(ei.MAX_NICHT_ERKANNT):
        (o / f"{i}.eml").write_bytes(nachgebildet_mail("x@y.example", "Prüfung", boese, None).as_bytes())
    beginn = time.monotonic()
    liste = ei.nicht_erkannte_mails(tmp_path)
    assert time.monotonic() - beginn < 2 and len(liste) == ei.MAX_NICHT_ERKANNT
    assert ei._ohne_skript("a<SCRIPT>b</script >c<style>d</style>e<script>offen") == "a c e"


# ---------------------------------------------------------------- 2. Postfach vermerkt den Stand je Mandant
def test_postfach_vermerkt_letzte_mail_nur_beim_empfaenger(grund, tmp_path):
    sa, sb = suffix(grund, tmp_path, "firma-a"), suffix(grund, tmp_path, "firma-b")
    bestaetigung = nachgebildet_mail("forwarding-noreply@google.com", "Bestätigung", None, "Code 123").as_bytes()
    lauf(grund, tmp_path, FakeImap({1: an(adr(grund, "firma-b", sb), bestaetigung)}))
    b = ei.stand_lesen(ordner(grund, tmp_path, "firma-b"))
    assert b["letzte_mail"] is not None and b["letzte_suchagent"] is None                  # Bestätigungsmail: angekommen, aber kein Suchagent
    assert ei.stand_lesen(ordner(grund, tmp_path))["letzte_mail"] is None                  # A hat nichts bekommen
    lauf(grund, tmp_path, FakeImap({1: an(adr(grund, "firma-a", sa), nachgebildet_md_mail())}))
    a = ei.stand_lesen(ordner(grund, tmp_path))
    assert a["letzte_suchagent"] is not None and a["letzte_mail"] == a["letzte_suchagent"]
    vorher = a["letzte_suchagent"]
    lauf(grund, tmp_path, FakeImap({1: an("eingang+firma-a.aaaaaaaaaaaaaaaa@" + DOMAIN)}))   # erraten → Quarantäne, kein Vermerk
    assert ei.stand_lesen(ordner(grund, tmp_path))["letzte_suchagent"] == vorher


def test_abholen_ohne_mandantenordner_und_nach_abbruch(grund, tmp_path):
    sa = suffix(grund, tmp_path, "firma-a")
    e = postfach.einstellungen(grund)
    ziel = {"firma-a": postfach.Mandantenziel("firma-a", sa, mail_ordner(mandanten.mandant_cfg(grund, tmp_path, "firma-a"), tmp_path))}
    stat = postfach.abholen(FakeImap({1: an(adr(grund, "firma-a", sa))}), e, ziel, tmp_path / "q")      # altes Ziel ohne ordner
    assert stat["zugestellt"] == 1 and ei.stand_lesen(ordner(grund, tmp_path))["letzte_mail"] is None

    class Abbruch(FakeImap):
        def expunge(self):
            raise OSError("Verbindung weg")
    ziel = postfach.ziele(grund, tmp_path)
    with pytest.raises(OSError):
        postfach.abholen(Abbruch({1: an(adr(grund, "firma-a", sa), nachgebildet_md_mail())}), e, ziel, tmp_path / "q")
    assert ei.stand_lesen(ordner(grund, tmp_path))["letzte_suchagent"] is not None                     # trotzdem vermerkt (QA N2)


# ---------------------------------------------------------------- 3. App im Mandantenbetrieb
@pytest.fixture
def mserver(grund, tmp_path):
    grund.setdefault("app", {})["oeffentliche_url"] = "https://hauptfirma.test"
    shutil.copytree(BASIS / "vorlagen", tmp_path / "vorlagen")                        # die App liest die Vorlagen relativ zur Basis
    srv = erstelle_server_mandanten(grund, tmp_path, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    ka, kb = srv.mandanten["firma-a"][0], srv.mandanten["firma-b"][0]
    ka.team.nutzer_anlegen("Anna", "sicher1234", "inhaber")
    ka.team.nutzer_anlegen("Mia", "sicher1234", "mitarbeiter")
    kb.team.nutzer_anlegen("Bert", "sicher1234", "inhaber")
    yield srv
    srv.shutdown()
    srv.server_close()


def _clients(srv):
    port = srv.server_address[1]
    return (Client(port, host="a.test").anmelden("Anna"), Client(port, host="a.test").anmelden("Mia"),
            Client(port, host="b.test").anmelden("Bert"))


def test_adresse_anlegen_anzeigen_und_neu_erzeugen(mserver, grund, tmp_path):
    anna, mia, bert = _clients(mserver)
    s, m, _ = mia("GET", "/api/eingang")
    assert s == 200 and m["adresse"] is None and m["hinweis"] is None and m["darf_neu"] is False and m["postfach_aktiv"] is True
    s, a, _ = mia("POST", "/api/eingang/adresse", {"neu": False})                        # erstes Anlegen: auch Mitarbeiter
    assert s == 200 and ADRESSE.fullmatch(a["adresse"]) and a["neu"] is False
    assert mia("POST", "/api/eingang/adresse", {"neu": False})[0] == 409                  # schon da
    assert mia("POST", "/api/eingang/adresse", {"neu": True, "bestaetigt": True})[0] == 403     # neu erzeugen: nur Inhaber
    m = anna("GET", "/api/eingang")[1]
    assert m["adresse"] == a["adresse"] and m["darf_neu"] is True and m["stand"]["adresse_seit"]
    assert anna("POST", "/api/eingang/adresse", {"neu": True})[0] == 400                  # ohne Bestätigung
    s, n, _ = anna("POST", "/api/eingang/adresse", {"neu": True, "bestaetigt": True})
    assert s == 200 and ADRESSE.fullmatch(n["adresse"]) and n["adresse"] != a["adresse"]
    alt_suffix = a["adresse"].split(".", 1)[1].split("@")[0]
    assert alt_suffix != postfach.suffix_lesen(ordner(grund, tmp_path))
    stat = lauf(grund, tmp_path, FakeImap({1: an(a["adresse"]), 2: an(n["adresse"])}))       # alte Adresse sofort unwirksam
    assert stat["quarantaene"] == 1 and stat["gruende"] == {"falsches_suffix": 1} and stat["je_mandant"] == {"firma-a": 1}
    # Mandant B: eigene (noch keine) Adresse, A's Adresse taucht nirgends auf
    mb = bert("GET", "/api/eingang")[1]
    assert mb["adresse"] is None and n["adresse"] not in json.dumps(mb) and "firma-a" not in json.dumps(mb)
    s, b, _ = bert("POST", "/api/eingang/adresse", {"neu": False})
    assert s == 200 and b["adresse"].startswith("eingang+firma-b.") and b["adresse"].split("@")[0][-16:] != n["adresse"].split("@")[0][-16:]
    # Audit: Anlegen/Neu erzeugen als Änderung, Lesen der Seite als Lesezugriff
    ka = mserver.mandanten["firma-a"][0]
    zeilen = [tuple(r) for r in ka.db.con.execute("SELECT nutzer, aktion, objekt, status FROM audit WHERE pfad LIKE '/api/eingang%'")]
    assert ("Anna", "aendern", "eingang:adresse", 200) in zeilen and ("Mia", "aendern", None, 403) in zeilen
    assert ("Anna", "lesen", "eingang", 200) in zeilen
    assert not mserver.mandanten["firma-b"][0].db.con.execute("SELECT COUNT(*) FROM audit WHERE nutzer IN ('Anna', 'Mia')").fetchone()[0]


def test_seite_stand_warnung_nicht_erkannt_und_quellen_je_mandant(mserver, grund, tmp_path):
    anna, mia, bert = _clients(mserver)
    o = ordner(grund, tmp_path)
    postfach.suffix_erzeugen(o)
    datei = o / "daten" / "eingang.json"
    inhalt = json.loads(datei.read_text(encoding="utf-8"))
    datei.write_text(json.dumps({**inhalt, "erzeugt_am": (datetime.now() - timedelta(days=5)).isoformat(timespec="seconds")}), encoding="utf-8")
    m = anna("GET", "/api/eingang")[1]
    assert m["warnung"] == {"tage": 5, "nie": True} and m["warnung_tage"] == 3
    assert "30 Tagen kein Mail-Eingang" in m["quellen"]["mail"]["hinweis"]
    # nicht erkannte Bestätigungsmail bei A – B sieht sie nicht
    ablage = mail_ordner(mandanten.mandant_cfg(grund, tmp_path, "firma-a"), tmp_path) / "nicht_erkannt"
    ablage.mkdir(parents=True)
    (ablage / "postfach-1.eml").write_bytes(nachgebildet_mail("forwarding-noreply@google.com", "Bestätigungscode 987654", None,
                                                              "Bitte bestätigen <script>x</script>").as_bytes())
    # Laufprotokoll nur bei A
    ka, kb = mserver.mandanten["firma-a"][0], mserver.mandanten["firma-b"][0]
    with ka.sperre:
        lp.Laufprotokoll(ka.db).eintrag("mails", "postfach", datetime.now().isoformat(timespec="seconds"), lp.OK, {"neu": 4, "dateien": 2})
    ei.stand_merken(o, suchagent=True)
    m = mia("GET", "/api/eingang")[1]
    assert m["warnung"] is None and m["stand"]["letzte_suchagent"]
    assert m["quellen"]["mail"]["tage"]["7"] == {"vorgaenge": 1, "neu": 4, "fehlgeschlagen": 0} and m["quellen"]["mail"]["hinweis"] is None
    assert [x["betreff"] for x in m["nicht_erkannt"]] == ["Bestätigungscode 987654"]
    mb = bert("GET", "/api/eingang")[1]
    assert mb["nicht_erkannt"] == [] and mb["quellen"]["mail"]["tage"]["30"]["vorgaenge"] == 0 and mb["stand"] == {
        "letzte_mail": None, "letzte_suchagent": None, "adresse_seit": None}
    s, html, _ = anna("GET", "/eingang")
    assert s == 200 and "<h1>Eingang</h1>" in html and m["adresse"] in html and 'id="neu"' in html
    assert "Bestätigungscode 987654" in html and "<script>x</script>" not in html and "&lt;script&gt;x" in html     # escaped
    assert 'data-boerse="Kleinanzeigen"' in html and 'data-boerse="mobile.de"' in html and 'data-weg="mail"' in html
    s, html, _ = mia("GET", "/eingang")
    assert s == 200 and 'id="neu"' not in html                                           # Mitarbeiter: kein „neu erzeugen“
    assert kb.db.con.execute("SELECT COUNT(*) FROM suchlaeufe").fetchone()[0] == 0


def test_haendler_und_ohne_csrf_kein_zugriff(mserver):
    ka = mserver.mandanten["firma-a"][0]
    sid = ka.haendler.standort_anlegen("Händler Nord", "30159", "Hannover")
    ka.team.nutzer_anlegen("Hugo", "sicher1234", "haendler", standort_id=sid)
    port = mserver.server_address[1]
    hugo = Client(port, host="a.test").anmelden("Hugo")
    for methode, pfad, daten in (("GET", "/eingang", None), ("GET", "/api/eingang", None), ("POST", "/api/eingang/adresse", {"neu": False})):
        assert hugo(methode, pfad, daten)[0] == 403, pfad
    anna = Client(port, host="a.test").anmelden("Anna")
    assert anna("POST", "/api/eingang/adresse", {"neu": False}, token=False)[0] == 403                # CSRF
    assert postfach.suffix_lesen(mandanten.ordner(ka.cfg, ka.basis, "firma-a")) is None


def test_hinweise_ohne_postfach_adresse_und_im_einzelplatz(mserver, grund, tmp_path, server):
    ka = mserver.mandanten["firma-a"][0]
    ka.cfg["postfach"] = {"aktiv": False}
    anna = _clients(mserver)[0]
    m = anna("GET", "/api/eingang")[1]
    assert m["adresse"] is None and "noch nicht eingerichtet" in m["hinweis"]
    assert anna("POST", "/api/eingang/adresse", {"neu": False})[0] == 409
    ka.cfg["postfach"] = {"adresse": "eingang@" + DOMAIN, "warnung_tage": 0}
    assert "warnung_tage" in anna("GET", "/api/eingang")[1]["hinweis"]
    # Einzelplatz (ohne Mandanten): Seite erreichbar, Adresse nur im Mandantenbetrieb
    c = lokal(server)
    s, m, _ = c("GET", "/api/eingang")
    assert s == 200 and "Mandantenbetrieb" in m["hinweis"] and m["adresse"] is None and set(m["quellen"]) == {"mail", "upload", "api"}
    assert c("POST", "/api/eingang/adresse", {"neu": False})[0] == 409
    s, html, _ = c("GET", "/eingang")
    assert s == 200 and "Mandantenbetrieb" in html and 'id="anlegen"' not in html


def test_rechte_links_und_audit_regeln():
    assert not _haendler_erlaubt("/eingang") and not _haendler_erlaubt("/api/eingang") and not _haendler_erlaubt("/api/eingang/adresse")
    assert einordnen("GET", "/api/eingang") == ("lesen", "eingang") and einordnen("GET", "/eingang") == ("lesen", "eingang")
    assert einordnen("POST", "/api/eingang/adresse") == ("aendern", None)
    vorlagen = Path(__file__).resolve().parent.parent / "vorlagen"
    for datei in ("report.html", "status.html"):
        assert 'href="/eingang"' in (vorlagen / datei).read_text(encoding="utf-8"), datei
    assert lp.AUSLOESER["postfach"] == "Plattform-Postfach"
