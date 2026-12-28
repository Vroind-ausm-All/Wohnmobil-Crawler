"""Phase 8d (ADR-082): Überwachung mit Alarm – Prüfungen gegen echte Server, Alarm ab dem zweiten Lauf, Erinnerung, Entwarnung.

GRENZE: SMTP und systemd sind nachgebildet; Zustellung beim Mailanbieter und Timer auf einem echten Server sind **nicht geprüft**.
"""
# ruff: noqa: F811 – Fixtures aus anderen Testmodulen werden importiert und als Parameter genutzt
from __future__ import annotations

import os
import shutil
import smtplib
import socket
import subprocess
import time
from types import SimpleNamespace

import pytest

from tests.daten import BASIS
from tests.test_betrieb import anmelden, app, grund, srv, uhr  # noqa: F401 – Fixtures
from tests.test_cli import _scout
from tests.test_kontomail import AN, LINK, WERTE, FakeSmtp
from tests.test_portal import rufe
from tests.test_registrierung import pcfg  # noqa: F401 – Fixture
from tests.test_serverbetrieb import _abschnitte
from wmscout import kontomail
from wmscout import ueberwachung as u
from wmscout.plattform import GELOESCHT, Plattform

T0 = 1_800_000_000.0


@pytest.fixture
def ucfg(app, grund):
    grund["app"]["port"] = app.server_address[1]
    grund["ueberwachung"] = {"email": "betreiber@example.org", "min_frei_gb": 0.001}
    grund["konto_mails"] = AN
    grund["plattform"]["aktiv"] = False
    return grund


class Post:
    """Nimmt Alarme an oder scheitert."""
    def __init__(self, fehler=None):
        self.mails, self.fehler = [], fehler

    def __call__(self, cfg, betreff, text):
        if self.fehler:
            raise self.fehler
        self.mails.append((betreff, text))


# ---------------------------------------------------------------- Prüfungen
def test_alles_in_ordnung(ucfg, tmp_path):
    assert u.pruefe(ucfg, tmp_path) == {}


def test_dienste(app, ucfg, tmp_path):
    p = Plattform(ucfg, tmp_path)
    app.mandanten["firma-b"][0].team.con.execute("UPDATE nutzer SET aktiv=0")                          # Kunde ohne Nutzer: App läuft trotzdem
    assert u.pruefe_dienste(ucfg, tmp_path) == {}
    app.mandanten["firma-a"][0].db.con.execute("ALTER TABLE schema_version RENAME TO weg")
    erg = u.pruefe_dienste(ucfg, tmp_path)
    assert list(erg) == ["dienst:app:firma-a"] and "Fehler 500" in erg["dienst:app:firma-a"]
    with p.db(schreiben=True) as con:
        p.aendern(con, "firma-a", status=GELOESCHT)
    assert u.pruefe_dienste(ucfg, tmp_path) == {}
    with p.db(schreiben=True) as con:
        p.aendern(con, "firma-b", status=GELOESCHT)
    assert u.pruefe_dienste(ucfg, tmp_path) == {} and u.pruefe_sicherungen(ucfg, tmp_path, 30, time.time() + 9e6) == {}      # QA N1: kein Kunde bedient
    app.shutdown()
    app.server_close()
    ucfg["portal"]["aktiv"], ucfg["portal"]["port"] = True, app.server_address[1]
    assert u.pruefe_dienste(ucfg, tmp_path) == {"dienst:app": "Team-App: nicht erreichbar", "dienst:portal": "Ankaufsportal: nicht erreichbar"}


def test_sicherungen(app, ucfg, tmp_path):
    jetzt = time.time()
    assert u.pruefe_sicherungen(ucfg, tmp_path, 30, jetzt) == {}                                          # neue Kunden: erst nach der ersten Nacht
    morgen = jetzt + 31 * 3600
    assert set(u.pruefe_sicherungen(ucfg, tmp_path, 30, morgen)) == {"sicherung:verzeichnis", "sicherung:firma-a", "sicherung:firma-b"}
    from wmscout.sicherung import sichere
    ziel = sichere(tmp_path / "mandanten/firma-a/daten/anzeigen.sqlite", tmp_path / "mandanten/firma-a/daten/sicherungen")
    Plattform(ucfg, tmp_path).sichere()
    assert u.pruefe_sicherungen(ucfg, tmp_path, 30, jetzt + 60) == {}
    os.utime(ziel, (jetzt - 31 * 3600,) * 2)
    erg = u.pruefe_sicherungen(ucfg, tmp_path, 30, jetzt)
    assert list(erg) == ["sicherung:firma-a"] and "zuletzt am" in erg["sicherung:firma-a"]


def test_speicherplatz_und_mails(ucfg, tmp_path):
    assert "GB frei" in u.pruefe_speicherplatz(tmp_path, 10**9)["speicherplatz"]
    kontomail.Warteschlange(tmp_path).einreihen("test", "eva@example.org", {}, jetzt=T0)
    assert u.pruefe_mails(ucfg, tmp_path, T0 + 600) == {}
    text = u.pruefe_mails(ucfg, tmp_path, T0 + 3700)["mails"]
    assert "1 Mail nicht zugestellt" in text and "eva" not in text
    assert u.pruefe_mails({**ucfg, "konto_mails": {}}, tmp_path, T0 + 3700) == {}


def test_systemd(monkeypatch):
    monkeypatch.setattr(u.shutil, "which", lambda n: "/bin/systemctl")
    monkeypatch.setattr(u.Path, "is_dir", lambda self: True)
    aus = "wohnmobil-scout-sicherung.service loaded failed failed Sicherung\nwohnmobil-scout-ueberwachung.service loaded failed failed X\n"
    erg = u.pruefe_systemd(lambda *a, **k: SimpleNamespace(stdout=aus))
    assert list(erg) == ["unit:wohnmobil-scout-sicherung.service"]                                       # nie über sich selbst

    def kaputt(*a, **k):
        raise subprocess.TimeoutExpired("systemctl", 20)
    assert "nicht abfragbar" in u.pruefe_systemd(kaputt)["systemd"]


def test_eine_gescheiterte_pruefung_haelt_die_anderen_nicht_auf(ucfg, tmp_path, monkeypatch):
    def kaputt(*a):
        raise AttributeError("/geheimer/pfad")                                                           # QA M5: auch Unerwartetes
    monkeypatch.setattr(u, "pruefe_speicherplatz", kaputt)
    assert u.pruefe(ucfg, tmp_path) == {"pruefung:Speicherplatz": "Prüfung „Speicherplatz“ nicht möglich (AttributeError)"}


# ---------------------------------------------------------------- Melden
def test_alarm_erinnerung_entwarnung(ucfg, tmp_path):
    post, s = Post(), {"x": "Team-App: nicht erreichbar"}

    def lauf(stoerungen, minuten):
        return u.melde(ucfg, tmp_path, stoerungen, T0 + minuten * 60, post)["mail"]
    assert not lauf(s, 0) and not lauf({}, 5) and post.mails == []                                       # Neustart: kein Alarm, keine Entwarnung
    assert not lauf(s, 10) and lauf(s, 15) and not lauf(s, 20)
    assert post.mails[0][0] == "Wohnmobil-Scout – Störung: Team-App: nicht erreichbar"
    zwei = {**s, "y": "Speicherplatz: nur noch 1,0 GB frei"}
    assert not lauf(zwei, 25) and lauf(zwei, 30) and "Weiterhin offen:\n- Team-App" in post.mails[1][1]
    assert not lauf(zwei, 60 * 24) and lauf(zwei, 60 * 24 + 31) and "Weiterhin gestört: 2 offen" in post.mails[2][0]
    assert lauf({"y": zwei["y"]}, 60 * 25) and "Wieder in Ordnung:\n- Team-App" in post.mails[3][1] and "Entwarnung" not in post.mails[3][0]
    assert lauf({}, 60 * 25 + 5) and "Entwarnung" in post.mails[4][0]
    assert not lauf({}, 60 * 25 + 10) and len(post.mails) == 5


def test_alarm_geht_nicht_verloren(ucfg, tmp_path):
    s, kaputt, gut = {"x": "Team-App: nicht erreichbar"}, Post(OSError("smtp.example.de")), Post()
    u.melde(ucfg, tmp_path, s, T0, kaputt)
    erg = u.melde(ucfg, tmp_path, s, T0 + 300, kaputt)
    assert erg == {"mail": False, "mailfehler": "OSError"} and u.anzeige(tmp_path, T0 + 300)["mailfehler"]
    assert u.melde(ucfg, tmp_path, s, T0 + 600, gut)["mail"]
    u.melde(ucfg, tmp_path, {}, T0 + 900, kaputt)
    assert u.melde(ucfg, tmp_path, {}, T0 + 1200, gut)["mail"] and "Entwarnung" in gut.mails[1][0]
    assert u.anzeige(tmp_path, T0 + 1200) == {"zeit": u._zeit(T0 + 1200), "veraltet": False, "mailfehler": False, "stoerungen": []}


@pytest.mark.parametrize("gemeldet, jetzt_gestoert", [
    ("dienst:app:firma-a", "dienst:app"), ("dienst:portal", "pruefung:Dienste"), ("sicherung:firma-a", "pruefung:Sicherungen"),
    ("sicherung", "pruefung:Sicherungen"), ("unit:x.service", "systemd"), ("mails", "pruefung:Mails"), ("speicherplatz", "pruefung:Speicherplatz")])
def test_keine_entwarnung_ohne_aussage(ucfg, tmp_path, gemeldet, jetzt_gestoert):
    """QA H1"""
    post = Post()
    for i in range(2):
        u.melde(ucfg, tmp_path, {gemeldet: "A"}, T0 + i * 300, post)
    assert not u.melde(ucfg, tmp_path, {jetzt_gestoert: "B"}, T0 + 600, post)["mail"]
    assert u.melde(ucfg, tmp_path, {jetzt_gestoert: "B"}, T0 + 900, post)["mail"] and "Wieder in Ordnung" not in post.mails[1][1]
    assert u.melde(ucfg, tmp_path, {}, T0 + 1200, post)["mail"] and "Entwarnung" in post.mails[2][0] and "- A" in post.mails[2][1]


def test_keine_entwarnung_bei_frischer_stoerung(ucfg, tmp_path):
    post = Post()
    for i in range(2):
        u.melde(ucfg, tmp_path, {"mails": "A"}, T0 + i * 300, post)
    u.melde(ucfg, tmp_path, {"speicherplatz": "B"}, T0 + 600, post)
    assert "Entwarnung" not in post.mails[1][0] and "Gerade aufgetreten:\n- B" in post.mails[1][1] and "Wieder in Ordnung:\n- A" in post.mails[1][1]


def test_volle_platte(ucfg, tmp_path, monkeypatch):
    """QA M1: Der Stand weicht nach RUNTIME_DIRECTORY aus – genau ein Alarm; ohne Ausweichort endet der Lauf mit Fehler."""
    echt, post, s = u.Path.write_text, Post(), {"speicherplatz": "voll"}

    def voll(self, *a, **k):
        if self.parent.name == "daten":
            raise OSError(28, "No space left on device")
        return echt(self, *a, **k)
    monkeypatch.setattr(u.Path, "write_text", voll)
    with pytest.raises(OSError):
        u.melde(ucfg, tmp_path, s, T0, post)
    monkeypatch.setenv("RUNTIME_DIRECTORY", str(tmp_path / "run"))
    assert [u.melde(ucfg, tmp_path, s, T0 + i * 300, post)["mail"] for i in range(5)] == [False, True, False, False, False]
    monkeypatch.setattr(u.Path, "write_text", echt)
    assert u.melde(ucfg, tmp_path, {}, T0 + 1800, post)["mail"] and u._lies(tmp_path / "daten" / u.DATEI)["stoerungen"] == {}


def test_haengende_app_bei_vielen_kunden(ucfg, tmp_path, monkeypatch):
    """QA M2: Verbindungen werden angenommen, aber nie beantwortet."""
    s = socket.create_server(("127.0.0.1", 0), backlog=64)
    ucfg["app"]["port"] = s.getsockname()[1]
    monkeypatch.setattr(u, "ZEITGRENZE", 0.5)
    monkeypatch.setattr(u, "_kunden", lambda c, b: (True, {f"k{i}": {} for i in range(40)}))
    monkeypatch.setattr(u.Plattform, "hostnamen", lambda self: {f"k{i}": [f"k{i}.test"] for i in range(40)})
    beginn = time.monotonic()
    assert u.pruefe_dienste(ucfg, tmp_path) == {"dienst:app": "Team-App: keine Antwort (TimeoutError)"} and time.monotonic() - beginn < 5
    s.close()


def test_einzelner_aussetzer_des_postfachs(ucfg, tmp_path):
    """QA M3"""
    post, s = Post(), {"unit:wohnmobil-scout-eingang.service": "x"}
    assert [u.melde(ucfg, tmp_path, s, T0 + i * 300, post)["mail"] for i in range(4)] == [False, False, False, True]


def test_kaputter_mailversand_bleibt_sichtbar(ucfg, tmp_path):
    """QA M4: auch nach dem letzten Versuch, bis wieder eine Mail hinausgeht; ein unbekannter Empfänger zählt nicht."""
    shutil.copytree(BASIS / "vorlagen", tmp_path / "vorlagen", dirs_exist_ok=True)
    w, e, t = kontomail.Warteschlange(tmp_path), kontomail.einstellungen(ucfg), [T0]

    def lauf(*fehler):
        kontomail.lauf(e, w, lambda _: FakeSmtp(*fehler), uhr=lambda: t[0])
    w.einreihen("einladung", "eva@example.org", WERTE, jetzt=T0)
    for _ in range(8):
        lauf(smtplib.SMTPServerDisconnected("weg"))
        t[0] += 4 * 3600
    assert w.uebersicht()["anzahl"] == {"fehlgeschlagen": 1} and "mails" in u.pruefe_mails(ucfg, tmp_path, t[0] - 8 * 3600)
    w.einreihen("test", "eva@example.org", {}, jetzt=t[0])
    lauf()
    assert u.pruefe_mails(ucfg, tmp_path, t[0]) == {}
    w.einreihen("test", "falsch@example.org", {}, jetzt=t[0] + 1)
    t[0] += 2
    lauf(smtplib.SMTPRecipientsRefused({"falsch@example.org": (550, b"unbekannt")}))
    assert w.uebersicht()["anzahl"]["fehlgeschlagen"] == 2 and u.pruefe_mails(ucfg, tmp_path, t[0]) == {}


@pytest.mark.parametrize("inhalt", ["", "[]", '{"zeit": 1}', '{"zeit": 1, "mailfehler": false, "stoerungen": {"x": 3}}'])
def test_beschaedigter_stand(ucfg, tmp_path, inhalt):
    (tmp_path / "daten").mkdir(exist_ok=True)
    (tmp_path / "daten" / u.DATEI).write_text(inhalt, encoding="utf-8")
    assert u.anzeige(tmp_path)["zeit"] is None
    u.melde(ucfg, tmp_path, {}, T0, Post())
    assert u.lies_stand(tmp_path)["zeit"] == T0


def test_versand_direkt_und_nur_an_den_betreiber(ucfg):
    smtp = FakeSmtp()
    smtp.close = smtp.quit
    u.sende(ucfg, "Wohnmobil-Scout – Störung", "Text", lambda e: smtp)
    assert smtp.mails[0]["To"] == "betreiber@example.org" and smtp.beendet == 1
    for falsch, text in (({"ueberwachung": {}}, "Kein Empfänger"), ({"konto_mails": {}}, "Mailversand")):
        with pytest.raises(u.UeberwachungFehler, match=text):
            u.sende({**ucfg, **falsch}, "a", "b", lambda e: smtp)


def test_einstellungen():
    assert u.einstellungen({}) == u.STANDARD
    for falsch in ({"email": "kein-at"}, {"min_frei_gb": 0}, {"sicherung_stunden": "30"}, {"min_frei_gb": True}, {"min_frei_gb": float("nan")}):
        with pytest.raises(u.UeberwachungFehler, match="ueberwachung"):
            u.einstellungen({"ueberwachung": falsch})
    with pytest.raises(u.UeberwachungFehler):
        u.einstellungen({"ueberwachung": "ja"})


# ---------------------------------------------------------------- Anzeige, Kommandozeile, Dienst
def test_anzeige_in_der_betreiber_verwaltung(srv, tmp_path):
    k = anmelden(srv)
    u.melde({}, tmp_path, {"x": "Sicherung <b>fehlt"}, time.time(), Post())
    html = rufe(srv, "GET", "/betrieb", kopf=k)[1]
    assert "Sicherung &lt;b&gt;fehlt" in html and "läuft zurzeit nicht" not in html
    u.melde({}, tmp_path, {}, time.time() - 7200, Post())
    assert "läuft zurzeit nicht" in rufe(srv, "GET", "/betrieb", kopf=k)[1]
    u.melde({}, tmp_path, {}, time.time(), Post())
    assert "alles in Ordnung" in rufe(srv, "GET", "/betrieb", kopf=k)[1]


def test_kommandozeile(ucfg, tmp_path):
    r = _scout(ucfg, tmp_path, "ueberwachung")
    assert r.returncode in (0, 1) and "Überwachung:" in r.stdout, r.stderr
    r = _scout({**ucfg, "konto_mails": {}}, tmp_path, "ueberwachung", "--testmail")
    assert r.returncode == 1 and "Mailversand" in r.stderr and "Traceback" not in r.stderr and LINK not in r.stderr


def test_dienst_und_timer():
    ordner = BASIS / "betrieb" / "systemd"
    d = _abschnitte((ordner / "wohnmobil-scout-ueberwachung.service").read_text(encoding="utf-8"))["Service"]
    assert d["ExecStart"] == ["/opt/wohnmobil-scout/.venv/bin/python scout.py ueberwachung --melden"] and d["Type"] == ["oneshot"]
    assert d["User"] == ["scout"] and d["ProtectSystem"] == ["strict"] and d["UMask"] == ["0077"]
    assert "-/opt/wohnmobil-scout/mandanten" in d["ReadWritePaths"][0].split() and d["RuntimeDirectoryPreserve"] == ["yes"]     # QA H2, M1
    text = (ordner / "wohnmobil-scout-ueberwachung.timer").read_text(encoding="utf-8")
    assert "NICHT automatisch aktiv" in text and _abschnitte(text)["Install"]["WantedBy"] == ["timers.target"]
