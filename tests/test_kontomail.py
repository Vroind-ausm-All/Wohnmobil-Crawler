"""P8b-01 (ADR-073): Konto-Mails – Vorlagen, Warteschlange mit Wiederholung, SMTP nur über TLS, Einladung per Mail.

GRENZE: Der SMTP-Server ist nachgebildet. Ein echter Mailanbieter, Zustellung, SPF/DKIM/DMARC sind **nicht geprüft**.
"""
from __future__ import annotations

import copy
import os
import shutil
import smtplib
import sqlite3
import stat as statmod
import threading
import time

import pytest

from tests.daten import BASIS
from tests.test_cli import _scout
from tests.test_handy import Client
from wmscout import kontomail as km
from wmscout import mandanten
from wmscout.app import erstelle_server, erstelle_server_mandanten

LINK = "https://a.test/einladung#GEHEIMES-TOKEN"
WERTE = {"datum": "01.02.2027", "name": "Ben Beispiel", "firma": "Firma A", "eingeladen_von": "Anna", "link": LINK, "nr": "7"}
AN = {"aktiv": True, "server": "smtp.example.de", "absender": "konto@scout.example.de"}
T0 = 1_800_000_000.0


class FakeSmtp:
    def __init__(self, *fehler):
        self.fehler, self.mails, self.beendet = list(fehler), [], 0

    def send_message(self, m):
        f = self.fehler.pop(0) if self.fehler else None
        if f:
            raise f
        self.mails.append(m)

    def quit(self):
        self.beendet += 1


@pytest.fixture
def w(tmp_path):
    shutil.copytree(BASIS / "vorlagen", tmp_path / "vorlagen")
    return km.Warteschlange(tmp_path)


E = km.einstellungen({"konto_mails": AN})


def senden(w, smtp, jetzt=T0):
    return km.lauf(E, w, lambda e: smtp, uhr=lambda: jetzt)


def zeilen(w):
    con = sqlite3.connect(w.pfad)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute("SELECT * FROM konto_mails ORDER BY id")]
    finally:
        con.close()


# ---------------------------------------------------------------- Einstellungen, Vorlagen
def test_einstellungen():
    assert km.einstellungen({}).aktiv is False and E.port == 587 and E.sicherheit == "starttls"
    for falsch in ({"aktiv": True}, {"sicherheit": "keine"}, {"port": 0}, {"port": "587"}, {"max_je_tag": True},
                   {"absender": "kein-at"}, {"passwort_variable": "mein passwort"}):
        with pytest.raises(km.KontoMailFehler, match="konto_mails"):
            km.einstellungen({"konto_mails": falsch})
    with pytest.raises(km.KontoMailFehler):
        km.einstellungen({"konto_mails": "ja"})


@pytest.mark.parametrize("adresse", ["", "ben", "ben@", "ben@localhost", "a@b.de\nBcc: x@y.de", "a@b.de,c@d.de", "Ben <a@b.de>", "a..b@c.de",
                                     "x" * 250 + "@b.de"])
def test_falsche_adressen(adresse):
    with pytest.raises(km.KontoMailFehler):
        km.adresse_pruefen(adresse)


def test_jede_art_hat_vorlage_mit_link():
    for art in km.ARTEN:
        betreff, text = km.erstelle(BASIS, art, WERTE)
        assert betreff and "Betreff" not in text and "{{" not in betreff + text
        assert (LINK in text) == (art not in ("test", "registrierung_neu", "geloescht"))
    assert km.erstelle(BASIS, "einladung", WERTE)[0] == "Einladung zum Wohnmobil-Scout von Firma A"
    with pytest.raises(km.KontoMailFehler):
        km.erstelle(BASIS, "verkaeufer", WERTE)


def test_namen_koennen_weder_kopfzeilen_noch_fremde_links_einschleusen():
    boese = {**WERTE, "firma": "Bank\r\nBcc: opfer@x.de", "name": "https://boese.example/x www.boese.example",
             "eingeladen_von": "boese。example boese．example"}
    betreff, text = km.erstelle(BASIS, "einladung", boese)
    assert "\n" not in betreff and "opfer@x.de" not in betreff + text and "boese.example" not in text and text.count("://") == 1
    km.nachricht(E, "ben@example.de", betreff, text)
    assert km.anzeigetext("Müller & Söhne KG 2.0") == "Müller & Söhne KG 2.0"
    for link in ("http://a.test/x", "javascript:alert(1)", "https://a.test/x\nMehr", "https://a.test@boese.example/", "/einladung"):
        with pytest.raises(km.KontoMailFehler):
            km.erstelle(BASIS, "einladung", {**WERTE, "link": link})


# ---------------------------------------------------------------- Warteschlange und Versand
def test_senden_und_danach_ohne_adresse_und_link(w, caplog):
    caplog.set_level("DEBUG")
    w.einreihen("einladung", "ben@example.de", WERTE, jetzt=T0)
    if os.name == "posix":
        assert statmod.S_IMODE(w.pfad.stat().st_mode) == 0o600
    smtp = FakeSmtp()
    assert senden(w, smtp) == {"gesendet": 1, "offen": 0, "fehlgeschlagen": 0} and smtp.beendet == 1
    m = smtp.mails[0]
    assert m["To"] == "ben@example.de" and "konto@scout.example.de" in m["From"] and m["Auto-Submitted"] == "auto-generated"
    assert LINK in m.get_content()
    z = zeilen(w)[0]
    assert z["status"] == "gesendet" and z["an"] is z["text"] is z["betreff"] is None
    roh = w.pfad.read_bytes()
    assert b"GEHEIMES-TOKEN" not in roh and b"ben@example.de" not in roh
    assert "GEHEIMES-TOKEN" not in caplog.text and "ben@example.de" not in caplog.text
    assert senden(w, smtp)["gesendet"] == 0 and len(smtp.mails) == 1


def test_voruebergehender_fehler_wird_mit_abstand_wiederholt(w, caplog):
    w.einreihen("einladung", "ben@example.de", WERTE, jetzt=T0)
    weg = FakeSmtp(*[OSError("smtp ben@example.de weg")] * 99)
    jetzt = T0
    for warte in km.WARTEZEITEN:
        assert senden(w, weg, jetzt)["offen"] == 1
        assert senden(w, weg, jetzt + warte - 1) == {"gesendet": 0, "offen": 0, "fehlgeschlagen": 0}
        jetzt += warte
    assert senden(w, weg, jetzt)["fehlgeschlagen"] == 1
    z = zeilen(w)[0]
    assert z["versuche"] == len(km.WARTEZEITEN) + 1 and z["an"] is None and z["fehler"] == "OSError"
    assert "ben@example.de" not in caplog.text and w.uebersicht()["anzahl"] == {"fehlgeschlagen": 1}


def test_nicht_erreichbar_beendet_lauf_und_erholt_sich(w):
    for i in range(3):
        w.einreihen("einladung", f"n{i}@example.de", WERTE, jetzt=T0)

    def tot(e):
        raise ConnectionRefusedError
    assert km.lauf(E, w, tot, uhr=lambda: T0)["offen"] == 1                      # nicht alle Mails verbrauchen einen Versuch
    assert senden(w, FakeSmtp(), T0 + 60)["gesendet"] == 3


def test_abgelehnter_empfaenger_endgueltig_und_haelt_andere_nicht_auf(w):
    w.einreihen("einladung", "weg@example.de", WERTE, jetzt=T0)
    w.einreihen("einladung", "ben@example.de", WERTE, jetzt=T0)
    smtp = FakeSmtp(smtplib.SMTPRecipientsRefused({"weg@example.de": (550, b"unknown weg@example.de")}))
    assert senden(w, smtp) == {"gesendet": 1, "offen": 0, "fehlgeschlagen": 1}
    assert zeilen(w)[0]["fehler"] == "SMTPRecipientsRefused 550"
    for ex, endgueltig in ((smtplib.SMTPRecipientsRefused({"a": (451, b"")}), False), (smtplib.SMTPAuthenticationError(535, b""), False),
                           (smtplib.SMTPSenderRefused(553, b"", "a"), False), (smtplib.SMTPDataError(554, b""), True)):
        assert km._einordnen(ex)[1] is endgueltig


def test_voruebergehend_abgelehnter_empfaenger_haelt_andere_nicht_auf(w):
    for n in ("voll", "ben"):
        w.einreihen("einladung", f"{n}@example.de", WERTE, jetzt=T0)
    smtp = FakeSmtp(smtplib.SMTPRecipientsRefused({"voll@example.de": (450, b"")}))
    assert senden(w, smtp) == {"gesendet": 1, "offen": 1, "fehlgeschlagen": 0}


def test_gesperrte_datei_nach_dem_senden_kein_doppelversand(w, tmp_path):
    w.einreihen("einladung", "ben@example.de", WERTE, jetzt=T0)
    kurz, sperre = km.Warteschlange(tmp_path, wartezeit=0.2), sqlite3.connect(w.pfad, isolation_level=None, check_same_thread=False)

    class Sperrt(FakeSmtp):
        def send_message(self, m):
            super().send_message(m)
            sperre.execute("BEGIN IMMEDIATE")
            threading.Timer(0.5, sperre.execute, ("ROLLBACK",)).start()          # länger als EINE Wartezeit
    smtp = Sperrt()
    assert km.lauf(E, kurz, lambda e: smtp, uhr=lambda: T0)["gesendet"] == 1
    assert km.lauf(E, kurz, lambda e: smtp, uhr=lambda: T0 + 700)["gesendet"] == 0 and len(smtp.mails) == 1
    sperre.close()


def test_versuche_ohne_ergebnis_sind_begrenzt(w):
    w.einreihen("einladung", "ben@example.de", WERTE, jetzt=T0)
    ids, jetzt = [], T0
    while m := w._naechste(jetzt):
        ids.append(m["kopf_id"])
        jetzt += km.HAENGT_NACH
    assert len(ids) == len(km.WARTEZEITEN) + 1 and len(set(ids)) == 1            # gleiche Message-ID bei jedem Versuch
    assert zeilen(w)[0]["status"] == "fehlgeschlagen" and zeilen(w)[0]["text"] is None


def test_ausschalten_leert_die_warteschlange(w, tmp_path):
    w.einreihen("einladung", "ben@example.de", WERTE)
    assert km.Versand({"konto_mails": {"aktiv": False}}, tmp_path).starte() is None
    assert zeilen(w) == [] and b"GEHEIMES-TOKEN" not in w.pfad.read_bytes()


def test_fehlende_zugangsdaten_sind_erkennbar(w, tmp_path, caplog, monkeypatch):
    monkeypatch.delenv("SCOUT_KONTOMAIL_BENUTZER", raising=False)
    w.einreihen("einladung", "ben@example.de", WERTE, jetzt=T0)
    assert km.lauf(E, w, uhr=lambda: T0)["offen"] == 1
    assert "SCOUT_KONTOMAIL_BENUTZER" in w.uebersicht()["fehler"][0]["fehler"]
    caplog.clear()
    v = km.Versand({"konto_mails": AN}, tmp_path)
    monkeypatch.setattr(v, "_schleife", lambda: None)
    v.starte()
    assert "SCOUT_KONTOMAIL_BENUTZER" in caplog.text


def test_neue_einladung_ersetzt_offene(w):
    w.einreihen("einladung", "alt@example.de", WERTE, "a", bezug="nutzer:1", jetzt=T0)
    w.einreihen("einladung", "zwei@example.de", WERTE, "a", bezug="nutzer:2", jetzt=T0)
    w.einreihen("einladung", "fremd@example.de", WERTE, "b", bezug="nutzer:1", jetzt=T0)
    w.einreihen("einladung", "neu@example.de", WERTE, "a", bezug="nutzer:1", jetzt=T0)
    smtp = FakeSmtp()
    senden(w, smtp)
    assert {m["To"] for m in smtp.mails} == {"zwei@example.de", "fremd@example.de", "neu@example.de"}


def test_verfallen_abgebrochener_lauf_und_aufbewahrung(w):
    w.einreihen("passwort", "ben@example.de", WERTE, jetzt=T0)
    m = w._naechste(T0)                                                          # Prozess bricht nach dem Reservieren ab
    assert w._naechste(T0 + 1) is None                                           # ein zweiter Lauf bekommt sie nicht
    wieder = w._naechste(T0 + km.HAENGT_NACH)
    assert wieder["id"] == m["id"] and wieder["versuche"] == 2
    w._ergebnis(m, None, False, T0 + km.HAENGT_NACH)                             # verspätetes Ergebnis des ersten Laufs zählt nicht mehr
    assert zeilen(w)[0]["status"] == "in_arbeit"
    w._ergebnis(wieder, "OSError", False, T0 + km.HAENGT_NACH)
    smtp = FakeSmtp()
    senden(w, smtp, T0 + 3600)                                                   # Link gilt 1 h: nicht mehr senden
    assert smtp.mails == [] and zeilen(w)[0]["status"] == "verfallen" and zeilen(w)[0]["text"] is None
    senden(w, smtp, T0 + 3600 + km.AUFBEWAHRUNG + 1)
    assert zeilen(w) == []


def test_mengengrenzen(w):
    for i in range(3):
        w.einreihen("einladung", f"n{i}@example.de", WERTE, "firma-a", 3, jetzt=T0)
    with pytest.raises(km.KontoMailFehler, match="Mehr als 3"):
        w.einreihen("einladung", "n9@example.de", WERTE, "firma-a", 3, jetzt=T0)
    for i in range(km.MAX_JE_ADRESSE):
        w.einreihen("einladung", "Ben@example.de", WERTE, f"m{i}", 3, jetzt=T0)
    with pytest.raises(km.KontoMailFehler, match="diese Adresse"):
        w.einreihen("einladung", "ben@EXAMPLE.de", WERTE, "firma-b", 3, jetzt=T0)
    w.einreihen("passwort", "ben@example.de", WERTE, "firma-b", 3, jetzt=T0)     # andere Art: von Einladungen nicht gesperrt
    w.einreihen("einladung", "ben@example.de", WERTE, "firma-a", 3, jetzt=T0 + 86401)


def test_parallele_laeufe_senden_jede_mail_genau_einmal(w):
    for i in range(20):
        w.einreihen("einladung", f"n{i}@example.de", WERTE, jetzt=T0)
    smtp = FakeSmtp()
    t = [threading.Thread(target=senden, args=(w, smtp)) for _ in range(3)]
    [x.start() for x in t]
    [x.join(30) for x in t]
    assert sorted(m["To"] for m in smtp.mails) == sorted(f"n{i}@example.de" for i in range(20))


def test_hintergrund_versand(w, tmp_path):
    assert km.Versand({}, tmp_path).starte() is None                             # ausgeschaltet: kein Thread
    smtp = FakeSmtp()
    v = km.Versand({"konto_mails": AN}, tmp_path, takt=30, verbinde=lambda e: smtp)
    t = v.starte()
    w.einreihen("einladung", "ben@example.de", WERTE)                            # weckt sofort, nicht erst nach 30 s
    ende = time.monotonic() + 10
    while not smtp.mails and time.monotonic() < ende:
        time.sleep(0.02)
    v.beende()
    t.join(10)
    assert len(smtp.mails) == 1 and not t.is_alive()


# ---------------------------------------------------------------- SMTP: nur verschlüsselt
@pytest.mark.parametrize("sicherheit, erwartet", [("starttls", ["SMTP", "starttls", "login"]), ("ssl", ["SMTP_SSL", "login"])])
def test_verbinden_verschluesselt_vor_anmeldung(monkeypatch, sicherheit, erwartet):
    ablauf = []

    def klasse(name):
        class S:
            def __init__(self, server, port, timeout, context=None):
                ablauf.append(name)
                assert name == "SMTP" or context.check_hostname

            def starttls(self, context):
                assert context.check_hostname
                ablauf.append("starttls")
                if scheitern:
                    raise smtplib.SMTPNotSupportedError

            def login(self, b, p):
                ablauf.append("login")

            def close(self):
                ablauf.append("close")
        return S
    monkeypatch.setattr(smtplib, "SMTP", klasse("SMTP"))
    monkeypatch.setattr(smtplib, "SMTP_SSL", klasse("SMTP_SSL"))
    e = km.einstellungen({"konto_mails": {**AN, "sicherheit": sicherheit}})
    zugang = {"SCOUT_KONTOMAIL_BENUTZER": "b", "SCOUT_KONTOMAIL_PASSWORT": "p"}
    scheitern = False
    km.verbinden(e, zugang)
    assert ablauf == erwartet
    with pytest.raises(km.KontoMailFehler, match="SCOUT_KONTOMAIL_PASSWORT"):
        km.verbinden(e, {})
    if sicherheit == "starttls":                                                 # Server ohne TLS: keine Anmeldung im Klartext
        scheitern = True
        ablauf.clear()
        with pytest.raises(smtplib.SMTPNotSupportedError):
            km.verbinden(e, zugang)
        assert ablauf == ["SMTP", "starttls", "close"]


# ---------------------------------------------------------------- App
@pytest.fixture
def mserver(cfg, tmp_path, w):
    c = copy.deepcopy(cfg)
    c["mandanten"], c["konto_mails"] = {"ordner": str(tmp_path / "mandanten")}, dict(AN)
    mandanten.anlegen(c, tmp_path, "firma-a", "Firma A", "https://a.test")
    srv = erstelle_server_mandanten(c, tmp_path, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    k = srv.mandanten["firma-a"][0]
    k.team.nutzer_anlegen("Anna", "sicher1234", "inhaber")
    k.team.nutzer_anlegen("Mia", "sicher1234", "mitarbeiter")
    yield srv
    srv.shutdown()
    srv.server_close()


def test_einladung_per_mail(mserver, w):
    port, k = mserver.server_address[1], mserver.mandanten["firma-a"][0]
    anna, mia = Client(port, host="a.test").anmelden("Anna"), Client(port, host="a.test").anmelden("Mia")
    assert "E-Mail (optional" in anna("GET", "/zugaenge")[1]
    pfad, ben = "/api/nutzer/einladen", {"name": "Ben", "rolle": "mitarbeiter", "email": "ben@example.de"}
    assert mia("POST", pfad, ben)[0] == 403
    assert anna("POST", pfad, {**ben, "email": "quatsch"})[0] == 400
    assert k.db.con.execute("SELECT COUNT(*) FROM nutzer WHERE name='Ben'").fetchone()[0] == 0 and not w.pfad.exists()
    s, d, _ = anna("POST", pfad, ben)
    assert s == 200 and d["mail_eingereiht"] is True and d["link"].startswith("https://a.test/einladung#")
    smtp = FakeSmtp()
    km.lauf(E, w, lambda e: smtp)
    assert smtp.mails[0]["To"] == "ben@example.de" and d["link"] in smtp.mails[0].get_content() and "Firma A" in smtp.mails[0]["Subject"]
    assert zeilen(w)[0]["mandant"] == "firma-a"
    s, d, _ = anna("POST", pfad, {"name": "Carl", "rolle": "mitarbeiter"})                       # ohne Adresse wie bisher
    assert s == 200 and d["mail_eingereiht"] is False and len(zeilen(w)) == 1

    sperre = sqlite3.connect(w.pfad, isolation_level=None)                                       # Warteschlange gesperrt:
    sperre.execute("BEGIN IMMEDIATE")
    beginn = time.monotonic()
    s, d, _ = anna("POST", pfad, {**ben, "name": "Dora", "email": "dora@example.de"})  # Einladung gilt, App wartet nur kurz
    assert time.monotonic() - beginn < 3
    sperre.close()
    assert s == 200 and d["mail_eingereiht"] is False and "Link selbst weitergeben" in " ".join(d["hinweise"]) and d["link"]


def test_einladung_per_mail_nur_wenn_eingerichtet(mserver):
    k = mserver.mandanten["firma-a"][0]
    anna = Client(mserver.server_address[1], host="a.test").anmelden("Anna")
    daten = {"name": "Ben", "rolle": "mitarbeiter", "email": "ben@example.de"}
    k.cfg["app"].update(oeffentliche_url="", erlaubte_hosts=["a.test"])
    assert anna("POST", "/api/nutzer/einladen", daten)[0] == 409
    k.kontomail = km.einstellungen({})
    assert anna("POST", "/api/nutzer/einladen", daten)[0] == 409
    assert "E-Mail (optional" not in anna("GET", "/zugaenge")[1]
    assert k.db.con.execute("SELECT COUNT(*) FROM nutzer WHERE name='Ben'").fetchone()[0] == 0


def test_einladung_im_einzelplatz(cfg, db, tmp_path, w):
    c = copy.deepcopy(cfg)
    c["konto_mails"] = dict(AN)
    c["app"]["oeffentliche_url"] = "https://a.test"
    srv, _, _ = erstelle_server(c, db, tmp_path, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        cl = Client(srv.server_address[1])
        cl.csrf = cl("GET", "/api/ich")[1]["csrf"]
        s, d, _ = cl("POST", "/api/nutzer/einladen", {"name": "Ben", "rolle": "inhaber", "email": "ben@example.de"})
        assert s == 200 and d["mail_eingereiht"] is True and zeilen(w)[0]["mandant"] == ""
    finally:
        srv.shutdown()
        srv.server_close()


def test_konto_mails_in_mandant_yaml_verboten(mserver, tmp_path):
    p = tmp_path / "mandanten" / "firma-a" / "mandant.yaml"
    p.write_text(p.read_text(encoding="utf-8") + "konto_mails: {aktiv: true}\n", encoding="utf-8")
    with pytest.raises(mandanten.MandantenFehler, match="konto_mails"):
        mandanten.mandant_cfg({"mandanten": {"ordner": str(tmp_path / "mandanten")}}, tmp_path, "firma-a")


def test_cli(cfg, tmp_path):
    c = copy.deepcopy(cfg)
    c["konto_mails"] = {"aktiv": False}
    r = _scout(c, tmp_path, "kontomail", "status")
    assert r.returncode == 0 and "Konto-Mails: aus" in r.stdout
    r = _scout(c, tmp_path, "kontomail", "senden")
    assert r.returncode != 0 and "ausgeschaltet" in r.stderr
    c["konto_mails"] = {"aktiv": True}
    r = _scout(c, tmp_path, "kontomail", "status")
    assert r.returncode != 0 and "server und absender" in r.stderr and "Traceback" not in r.stderr
    c["konto_mails"] = dict(AN)
    r = _scout(c, tmp_path, "kontomail", "test", "--an", "ben@example.de")
    assert r.returncode != 0 and "SCOUT_KONTOMAIL_BENUTZER" in r.stderr and "Traceback" not in r.stderr
