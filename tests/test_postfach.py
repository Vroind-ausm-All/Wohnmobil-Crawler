"""P8a-01 (F3, ADR-071): gemeinsames Plattform-Postfach – Zuordnung über Plus-Adresse mit geheimem Suffix, Fake-IMAP, Zustellung je Mandant.

GRENZE: Das IMAP-Postfach ist nachgebildet (``FakeImap`` mit der Schnittstelle von ``imaplib``); die Mails sind nachgebildet
(tests/nachgebildet_mails.py). Ein echtes Postfach (z. B. IONOS, Zustellung von Plus-Adressen, Delivered-To-Kopf) ist **nicht geprüft**.
"""
from __future__ import annotations

import copy
import os
import socket
import stat as statmod
import time

import pytest

from tests.nachgebildet_mails import KA_ABSENDER, nachgebildet_ka_html, nachgebildet_ka_mail, nachgebildet_mail, nachgebildet_md_mail
from tests.test_cli import _scout
from wmscout import mandanten
from wmscout.datenbank import Datenbank
from wmscout.eingang import postfach
from wmscout.eingang.email import MAX_BYTES, mail_ordner
from wmscout.importer import Importer

DOMAIN = "scout.example.de"


class FakeImap:
    """Nachbildung des Teils von ``imaplib.IMAP4``, den ``postfach.abholen`` nutzt. Mails: UID → Bytes."""

    def __init__(self, mails: dict[int, bytes], kaputt: set[int] = frozenset()):
        self.mails = dict(mails)
        self.geloescht: set[int] = set()
        self.kaputt = set(kaputt)           # FETCH dieser UIDs scheitert
        self.expunged = 0

    def uid(self, befehl, *args):
        if befehl == "SEARCH":
            return "OK", [b" ".join(str(u).encode() for u in sorted(self.mails))]
        uid = int(args[0])
        if befehl == "FETCH":
            if uid in self.kaputt:
                return "NO", [b"Fehler"]
            roh = self.mails[uid]
            if args[1] == "(RFC822.SIZE)":
                return "OK", [f"1 (UID {uid} RFC822.SIZE {len(roh)})".encode()]
            return "OK", [(f"1 (UID {uid} BODY[] {{{len(roh)}}}".encode(), roh), b")"]
        if befehl == "STORE":
            self.geloescht.add(uid)
            return "OK", [b""]
        raise AssertionError(befehl)

    def expunge(self):
        for u in self.geloescht:
            self.mails.pop(u, None)
        self.geloescht = set()
        self.expunged += 1
        return "OK", [b""]


@pytest.fixture(autouse=True)
def kein_netz(monkeypatch):
    def gesperrt(*a, **k):
        raise AssertionError("Netzzugriff im Postfach-Test")
    monkeypatch.setattr(socket, "create_connection", gesperrt)


@pytest.fixture
def grund(cfg, tmp_path):
    c = copy.deepcopy(cfg)
    c["mandanten"] = {"ordner": str(tmp_path / "mandanten")}
    c["postfach"] = {"aktiv": True, "server": "imap.example.de", "adresse": f"eingang@{DOMAIN}"}
    c["eingaenge"] = {"email": {"aktiv": True}}
    for k, url in (("firma-a", "https://a.test"), ("firma-b", "https://b.test")):
        mandanten.anlegen(c, tmp_path, k, k, url)
    return c


def suffix(grund, tmp_path, k, neu=False):
    return postfach.suffix_erzeugen(mandanten.ordner(grund, tmp_path, k), neu=neu)


def an(empfaenger: str, roh: bytes | None = None, kopf: str = "Delivered-To") -> bytes:
    """Mail mit zusätzlichem Empfängerkopf (wie ihn der Mailserver beim Zustellen an die Plus-Adresse setzt)."""
    roh = roh or nachgebildet_ka_mail()
    return f"{kopf}: {empfaenger}\r\n".encode() + roh


def adr(grund, k, s):
    return postfach.adresse(postfach.einstellungen(grund), k, s)


def eml(grund, tmp_path, k, unter=""):
    o = mail_ordner(mandanten.mandant_cfg(grund, tmp_path, k), tmp_path) / unter
    return sorted(p.name for p in o.glob("*.eml")) if o.is_dir() else []


def quarantaene(tmp_path):
    o = tmp_path / "daten" / postfach.QUARANTAENE
    return sorted(o.glob("*.eml")) if o.is_dir() else []


def lauf(grund, tmp_path, imap):
    return postfach.lauf(grund, tmp_path, imap=imap)


# ---------------------------------------------------------------- Einstellungen und Adresse
def test_einstellungen_pruefen(grund):
    e = postfach.einstellungen(grund)
    assert (e.lokal, e.domain, e.port, e.max_mails) == ("eingang", DOMAIN, 993, 200)
    assert not postfach.einstellungen({}).aktiv
    for falsch in ({"adresse": "eingang+x@a.de"}, {"adresse": "ohne-at"}, {"port": 0}, {"max_mails": True},
                   {"passwort_variable": "geheim123!"}, {"aktiv": True, "adresse": "e@a.de"}):
        with pytest.raises(postfach.PostfachFehler):
            postfach.einstellungen({"postfach": falsch})


def test_suffix_geheim_eindeutig_und_neu_erzeugbar(grund, tmp_path):
    a1 = suffix(grund, tmp_path, "firma-a")
    assert suffix(grund, tmp_path, "firma-a") == a1                       # bleibt stabil
    b = suffix(grund, tmp_path, "firma-b")
    assert a1 != b and len(a1) == postfach.SUFFIX_LAENGE
    datei = mandanten.ordner(grund, tmp_path, "firma-a") / "daten" / postfach.DATEI
    if os.name == "posix":
        assert statmod.S_IMODE(datei.stat().st_mode) == 0o600
    a2 = suffix(grund, tmp_path, "firma-a", neu=True)
    assert a2 != a1
    assert adr(grund, "firma-a", a2) == f"eingang+firma-a.{a2}@{DOMAIN}"
    datei.write_text("kaputt", encoding="utf-8")
    assert postfach.suffix_lesen(datei.parent.parent) is None


# ---------------------------------------------------------------- Zuordnung
def test_mail_an_a_landet_nur_bei_a(grund, tmp_path):
    sa, sb = suffix(grund, tmp_path, "firma-a"), suffix(grund, tmp_path, "firma-b")
    imap = FakeImap({1: an(adr(grund, "firma-a", sa)), 2: an(adr(grund, "firma-b", sb), nachgebildet_md_mail())})
    stat = lauf(grund, tmp_path, imap)
    assert stat["zugestellt"] == 2 and stat["je_mandant"] == {"firma-a": 1, "firma-b": 1} and stat["quarantaene"] == 0
    assert len(eml(grund, tmp_path, "firma-a")) == 1 and len(eml(grund, tmp_path, "firma-b")) == 1
    a = (mail_ordner(mandanten.mandant_cfg(grund, tmp_path, "firma-a"), tmp_path) / eml(grund, tmp_path, "firma-a")[0]).read_bytes()
    assert b"kleinanzeigen" in a and imap.mails == {}                      # nach Ablage im Postfach gelöscht
    if os.name == "posix":
        datei = mail_ordner(mandanten.mandant_cfg(grund, tmp_path, "firma-a"), tmp_path) / eml(grund, tmp_path, "firma-a")[0]
        assert statmod.S_IMODE(datei.stat().st_mode) == 0o600


@pytest.mark.parametrize("empfaenger, grund_q", [
    ("eingang+firma-a@" + DOMAIN, "keine_eingangsadresse"),               # Kennung ohne Suffix
    ("eingang+firma-a.aaaaaaaaaaaaaaaa@" + DOMAIN, "falsches_suffix"),    # erratenes Suffix
    ("eingang+firma-x.aaaaaaaaaaaaaaaa@" + DOMAIN, "falsches_suffix"),    # unbekannter Mandant
    ("eingang@" + DOMAIN, "keine_eingangsadresse"),
    ("jemand@anders.de", "keine_eingangsadresse"),
])
def test_erratene_oder_fremde_adresse_geht_in_quarantaene(grund, tmp_path, empfaenger, grund_q):
    suffix(grund, tmp_path, "firma-a")
    stat = lauf(grund, tmp_path, FakeImap({1: an(empfaenger)}))
    assert stat["quarantaene"] == 1 and stat["gruende"] == {grund_q: 1} and stat["zugestellt"] == 0
    assert eml(grund, tmp_path, "firma-a") == [] and len(quarantaene(tmp_path)) == 1


def test_suffix_von_b_mit_kennung_a_wird_nicht_zugestellt(grund, tmp_path):
    suffix(grund, tmp_path, "firma-a")
    sb = suffix(grund, tmp_path, "firma-b")
    stat = lauf(grund, tmp_path, FakeImap({1: an(f"eingang+firma-a.{sb}@{DOMAIN}")}))
    assert stat["gruende"] == {"falsches_suffix": 1} and eml(grund, tmp_path, "firma-a") == eml(grund, tmp_path, "firma-b") == []


def test_alte_adresse_nach_neu_erzeugen_unwirksam(grund, tmp_path):
    alt = suffix(grund, tmp_path, "firma-a")
    neu = suffix(grund, tmp_path, "firma-a", neu=True)
    stat = lauf(grund, tmp_path, FakeImap({1: an(adr(grund, "firma-a", alt)), 2: an(adr(grund, "firma-a", neu), nachgebildet_md_mail())}))
    assert stat["je_mandant"] == {"firma-a": 1} and stat["gruende"] == {"falsches_suffix": 1}


def test_zwei_mandanten_in_einer_mail_mehrdeutig(grund, tmp_path):
    sa, sb = suffix(grund, tmp_path, "firma-a"), suffix(grund, tmp_path, "firma-b")
    roh = an(adr(grund, "firma-a", sa), an(adr(grund, "firma-b", sb), kopf="To"))
    stat = lauf(grund, tmp_path, FakeImap({1: roh}))
    assert stat["gruende"] == {"mehrdeutig": 1} and eml(grund, tmp_path, "firma-a") == eml(grund, tmp_path, "firma-b") == []


@pytest.mark.parametrize("kopf", ["X-Original-To", "Envelope-To", "To", "Cc"])
def test_adresse_in_anderen_empfaengerkoepfen_und_gross_geschrieben(grund, tmp_path, kopf):
    sa = suffix(grund, tmp_path, "firma-a")
    stat = lauf(grund, tmp_path, FakeImap({1: an(f"Suchagent <{adr(grund, 'firma-a', sa).upper()}>", kopf=kopf)}))
    assert stat["je_mandant"] == {"firma-a": 1}


# ---------------------------------------------------------------- Absender, Größe, Fehler
def test_unbekannter_absender_wird_nicht_eingelesen(grund, tmp_path):
    sa = suffix(grund, tmp_path, "firma-a")
    fremd = nachgebildet_mail("werbung@spam.example", "Angebot", nachgebildet_ka_html()).as_bytes()   # Links, aber fremder Absender
    bestaetigung = nachgebildet_mail("forwarding-noreply@google.com", "Bestätigung", None, "Code 123").as_bytes()
    stat = lauf(grund, tmp_path, FakeImap({1: an(adr(grund, "firma-a", sa), fremd), 2: an(adr(grund, "firma-a", sa), bestaetigung)}))
    assert stat["nicht_erkannt"] == 2 and stat["zugestellt"] == 0 and stat["je_mandant"] == {}
    assert eml(grund, tmp_path, "firma-a") == [] and len(eml(grund, tmp_path, "firma-a", "nicht_erkannt")) == 2


def test_unlesbare_mail_beim_mandanten_unter_fehlerhaft(grund, tmp_path):
    sa = suffix(grund, tmp_path, "firma-a")
    kaputt = an(adr(grund, "firma-a", sa), b"From: a@mail.kleinanzeigen.de\r\nX-Lang: " + b"x" * 9000 + b"\r\n\r\nText")
    stat = lauf(grund, tmp_path, FakeImap({1: kaputt}))
    assert stat["fehlerhaft"] == 1 and len(eml(grund, tmp_path, "firma-a", "fehlerhaft")) == 1


def test_zu_grosse_mail_wird_nicht_geladen_und_bleibt_im_postfach(grund, tmp_path):
    sa = suffix(grund, tmp_path, "firma-a")
    gross = an(adr(grund, "firma-a", sa), nachgebildet_ka_mail() + b"x" * (MAX_BYTES + 1))
    imap = FakeImap({1: gross})
    stat = lauf(grund, tmp_path, imap)
    assert stat["zu_gross"] == 1 and stat["abgeholt"] == 0 and eml(grund, tmp_path, "firma-a") == [] and quarantaene(tmp_path) == []
    assert set(imap.mails) == {1}                                          # nicht ohne Ablage gelöscht (QA Q3)


def test_liegen_gebliebene_mails_blockieren_andere_mandanten_nicht(grund, tmp_path):
    """QA Q1: gescheiterte Mails stehen vorn im Postfach, zählen aber nicht zur Grenze max_mails."""
    sa, sb = suffix(grund, tmp_path, "firma-a"), suffix(grund, tmp_path, "firma-b")
    grund["postfach"]["max_mails"] = 2
    ziel_a = mail_ordner(mandanten.mandant_cfg(grund, tmp_path, "firma-a"), tmp_path)
    ziel_a.parent.mkdir(parents=True, exist_ok=True)
    ziel_a.write_text("Datei statt Ordner")
    mails = {i: an(adr(grund, "firma-a", sa), nachgebildet_ka_mail(datum=f"Sat, 17 Oct 2026 08:1{i}:00 +0200")) for i in range(1, 4)}
    mails[9] = an(adr(grund, "firma-b", sb))
    imap = FakeImap(mails)
    stat = lauf(grund, tmp_path, imap)
    assert stat["fehler"] == 3 and stat["je_mandant"] == {"firma-b": 1} and set(imap.mails) == {1, 2, 3}


def test_unerwarteter_fehler_bei_einer_mail_haelt_den_lauf_nicht_auf(grund, tmp_path, monkeypatch):
    sa = suffix(grund, tmp_path, "firma-a")
    original = postfach.einordnen

    def gift(roh):
        if b"Gift" in roh:
            raise RuntimeError("unerwartet")
        return original(roh)
    monkeypatch.setattr(postfach, "einordnen", gift)
    imap = FakeImap({1: an(adr(grund, "firma-a", sa), b"X-Gift: 1\r\n" + nachgebildet_md_mail()), 2: an(adr(grund, "firma-a", sa))})
    stat = lauf(grund, tmp_path, imap)
    assert stat["fehler"] == 1 and stat["je_mandant"] == {"firma-a": 1} and set(imap.mails) == {1} and imap.expunged == 1


@pytest.mark.parametrize("kopf", [
    "Delivered-To: =?utf-8?q?eingang+firma-a.{s}@" + DOMAIN + "?=",          # RFC 2047 kodiert
    'Delivered-To: "eingang+firma-a.{s}"@' + DOMAIN,                          # Local-Part in Anführungszeichen
    "Delivered-To: eingang+firma-a.{s}@" + DOMAIN + ".",                      # Punkt am Ende
    "Delivered-To: eingang+firma-a.{s}x@" + DOMAIN,                           # Suffix verlängert
    "Delivered-To: eingang+../firma-a.{s}@" + DOMAIN,                         # Pfad in der Kennung
])
def test_abweichende_schreibweisen_werden_nicht_zugeordnet(grund, tmp_path, kopf):
    sa = suffix(grund, tmp_path, "firma-a")
    roh = (kopf.format(s=sa) + "\r\n").encode() + nachgebildet_ka_mail()
    assert postfach.zuordnen(roh, postfach.einstellungen(grund), {"firma-a": sa})[0] is None


def test_adresse_nur_im_text_wird_nicht_zugeordnet(grund, tmp_path):
    sa = suffix(grund, tmp_path, "firma-a")
    roh = nachgebildet_mail(KA_ABSENDER, "x", None, f"Bitte an {adr(grund, 'firma-a', sa)}").as_bytes()
    assert postfach.zuordnen(roh, postfach.einstellungen(grund), {"firma-a": sa}) == (None, "keine_eingangsadresse")


def test_fehler_bei_einer_mail_oder_einem_mandanten_haelt_andere_nicht_auf(grund, tmp_path):
    sa, sb = suffix(grund, tmp_path, "firma-a"), suffix(grund, tmp_path, "firma-b")
    ziel_a = mail_ordner(mandanten.mandant_cfg(grund, tmp_path, "firma-a"), tmp_path)
    ziel_a.parent.mkdir(parents=True, exist_ok=True)
    ziel_a.write_text("Datei statt Ordner")                               # Ablage bei A scheitert
    imap = FakeImap({1: an(adr(grund, "firma-a", sa)), 2: an(adr(grund, "firma-b", sb), nachgebildet_md_mail()),
                     3: an(adr(grund, "firma-b", sb))}, kaputt={3})
    stat = lauf(grund, tmp_path, imap)
    assert stat["fehler"] == 2 and stat["je_mandant"] == {"firma-b": 1}
    assert set(imap.mails) == {1, 3}                                       # gescheiterte bleiben im Postfach
    ziel_a.unlink()
    imap.kaputt = set()
    stat = lauf(grund, tmp_path, imap)                                     # nächster Lauf holt sie nach
    assert stat["je_mandant"] == {"firma-a": 1, "firma-b": 1} and imap.mails == {}


def test_kaputter_mandant_fehlt_nur_selbst(grund, tmp_path):
    sa, sb = suffix(grund, tmp_path, "firma-a"), suffix(grund, tmp_path, "firma-b")
    (mandanten.ordner(grund, tmp_path, "firma-b") / "mandant.yaml").write_text("import: {ordner: /tmp}\n", encoding="utf-8")
    stat = lauf(grund, tmp_path, FakeImap({1: an(adr(grund, "firma-a", sa)), 2: an(adr(grund, "firma-b", sb))}))
    assert stat["je_mandant"] == {"firma-a": 1} and stat["gruende"] == {"falsches_suffix": 1}


def test_max_mails_je_lauf(grund, tmp_path):
    sa = suffix(grund, tmp_path, "firma-a")
    grund["postfach"]["max_mails"] = 2
    imap = FakeImap({i: an(adr(grund, "firma-a", sa), nachgebildet_ka_mail(datum=f"Sat, 17 Oct 2026 08:1{i}:00 +0200")) for i in range(1, 6)})
    assert lauf(grund, tmp_path, imap)["abgeholt"] == 2 and len(imap.mails) == 3


# ---------------------------------------------------------------- Doppelte Mails, Einlesen
def test_doppelt_abgeholte_mail_ergibt_kein_doppeltes_inserat(grund, tmp_path):
    sa = suffix(grund, tmp_path, "firma-a")
    roh = an(adr(grund, "firma-a", sa))
    assert lauf(grund, tmp_path, FakeImap({1: roh, 2: roh}))["doppelt"] == 1         # gleicher Inhalt zweimal im Postfach
    m = mandanten.mandant_cfg(grund, tmp_path, "firma-a")
    db = Datenbank(str(tmp_path / m["ausgabe"]["datenbank"]))
    try:
        erst = Importer(m, db).importiere_mails(mail_ordner(m, tmp_path))
        anzahl = db.con.execute("SELECT COUNT(*) FROM anzeigen").fetchone()[0]
        assert erst["neu"] == anzahl > 0
        lauf(grund, tmp_path, FakeImap({7: roh}))                                     # nach dem Einlesen erneut abgeholt
        zweit = Importer(m, db).importiere_mails(mail_ordner(m, tmp_path))
        assert zweit["dateien"] == 1 and zweit["neu"] == 0
        assert db.con.execute("SELECT COUNT(*) FROM anzeigen").fetchone()[0] == anzahl
    finally:
        db.con.close()
    b = mandanten.mandant_cfg(grund, tmp_path, "firma-b")
    assert not (tmp_path / b["ausgabe"]["datenbank"]).exists() or not eml(grund, tmp_path, "firma-b")


def test_quarantaene_wird_nach_frist_geleert(grund, tmp_path):
    roh = an("eingang+firma-a@" + DOMAIN)
    stat = lauf(grund, tmp_path, FakeImap({1: roh, 2: roh}))
    assert stat["quarantaene"] == 1 and stat["doppelt"] == 1                                   # QA Q9
    (datei,) = quarantaene(tmp_path)
    alt = time.time() - 15 * 86400
    os.utime(datei, (alt, alt))
    assert lauf(grund, tmp_path, FakeImap({}))["quarantaene_geloescht"] == 1 and quarantaene(tmp_path) == []


def test_protokoll_ohne_adressen_und_inhalte(grund, tmp_path, caplog):
    sa = suffix(grund, tmp_path, "firma-a")
    m = nachgebildet_mail(KA_ABSENDER, "Geheimer Betreff Wohnmobil", nachgebildet_ka_html())
    caplog.set_level("DEBUG")
    lauf(grund, tmp_path, FakeImap({1: an(adr(grund, "firma-a", sa), m.as_bytes()), 2: an("eingang+firma-a.falsch@" + DOMAIN)}))
    text = caplog.text
    assert "firma-a" in text and sa not in text and "Geheimer" not in text and "kleinanzeigen" not in text.lower() and DOMAIN not in text


def test_ausgeschaltet_und_ohne_zugangsdaten(grund, tmp_path):
    grund["postfach"]["aktiv"] = False
    with pytest.raises(postfach.PostfachFehler, match="ausgeschaltet"):
        postfach.lauf(grund, tmp_path, imap=FakeImap({}))
    with pytest.raises(postfach.PostfachFehler, match="SCOUT_POSTFACH_BENUTZER"):
        postfach.verbinden(postfach.einstellungen({"postfach": {"aktiv": True, "server": "x.de", "adresse": "e@x.de"}}), umgebung={})


def test_postfach_in_mandant_yaml_verboten(grund, tmp_path):
    (mandanten.ordner(grund, tmp_path, "firma-a") / "mandant.yaml").write_text("postfach: {aktiv: true}\n", encoding="utf-8")
    with pytest.raises(mandanten.MandantenFehler, match="postfach"):
        mandanten.mandant_cfg(grund, tmp_path, "firma-a")


# ---------------------------------------------------------------- Kommandozeile
def test_cli_adresse_und_abholen_ohne_zugang(grund, tmp_path):
    r = _scout(grund, tmp_path, "eingang", "adresse", "firma-a")
    assert r.returncode == 0, r.stderr
    erste = r.stdout.strip()
    assert erste.startswith("eingang+firma-a.") and erste.endswith("@" + DOMAIN)
    assert _scout(grund, tmp_path, "eingang", "adresse", "firma-a").stdout.strip() == erste
    r = _scout(grund, tmp_path, "eingang", "adresse", "firma-a", "--neu")
    assert r.returncode != 0 and "--bestaetigt" in r.stderr
    r = _scout(grund, tmp_path, "eingang", "adresse", "firma-a", "--neu", "--bestaetigt")
    assert r.returncode == 0 and r.stdout.strip() != erste
    r = _scout(grund, tmp_path, "eingang", "adresse", "firma-x")
    assert r.returncode != 0 and "unbekannt" in r.stderr
    umgebung = {k: v for k, v in os.environ.items() if not k.startswith("SCOUT_POSTFACH_")}
    r = _scout(grund, tmp_path, "eingang", "abholen", umgebung=umgebung)
    assert r.returncode != 0 and "SCOUT_POSTFACH_BENUTZER" in r.stderr


def test_cli_einlesen_je_mandant(grund, tmp_path):
    import scout                                                           # Mandantenordner liegt absolut in tmp_path
    sa = suffix(grund, tmp_path, "firma-a")
    lauf(grund, tmp_path, FakeImap({1: an(adr(grund, "firma-a", sa))}))
    r = _scout(grund, tmp_path, "eingang", "adresse", "firma-b")                             # liegt nichts im Eingang von B
    assert r.returncode == 0
    fehler: list[str] = []
    erg = scout._postfach_einlesen(grund, ["firma-a", "firma-b"], fehler)
    assert fehler == [] and erg["firma-a"]["neu"] > 0 and erg["firma-b"] == {"neu": 0, "preis": 0, "bekannt": 0}
    grund["eingaenge"] = {"email": {"aktiv": False}}
    assert "ausgeschaltet" in scout._postfach_einlesen(grund, ["firma-a"], fehler)["firma-a"]


def test_keine_zugangsdaten_im_repository():
    from pathlib import Path
    basis = Path(__file__).resolve().parent.parent
    text = (basis / "config.yaml").read_text(encoding="utf-8")
    assert "SCOUT_POSTFACH_PASSWORT" in text and "passwort:" not in text.split("postfach:")[1].split("\n\n")[0]
