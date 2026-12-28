"""Phase 8d (ADR-082): Skripte nur mit Einmal-Kennzeichen (CSP), Schutz-Token je Anmeldung (CSRF).

GRENZE: Dass der Browser die Regeln durchsetzt und alle Seiten damit laufen, zeigt der Klicktest in Chromium (docs/TEST-REPORT.md).
"""
# ruff: noqa: F811 – Fixtures aus anderen Testmodulen werden importiert und als Parameter genutzt
from __future__ import annotations

import re

import pytest

from tests.daten import BASIS
from tests.test_betrieb import anmelden, app, grund, srv, uhr  # noqa: F401 – Fixtures
from tests.test_handy import Client
from tests.test_portal import rufe
from tests.test_registrierung import pcfg  # noqa: F401 – Fixture
from wmscout.web.sicherheit import csrf_token

SEITEN = ("/", "/m", "/anfragen", "/haendler", "/ankaeufe", "/eingang", "/abdeckung", "/kennzahlen", "/kalibrierung", "/status", "/standorte", "/zugaenge",
          "/einstellungen", "/konto", "/zwei-faktor", "/einrichtung", "/login", "/einladung", "/passwort")


def pruefe_seite(html: str, csp: str) -> str:
    regeln = dict(r.strip().split(" ", 1) for r in csp.split(";"))
    kennzeichen = re.fullmatch(r"'nonce-([A-Za-z0-9_-]{24})'", regeln["script-src"]).group(1)
    assert "unsafe-inline" not in regeln["style-src-elem"] and "unsafe-eval" not in csp
    marken = re.findall(r"<(?:script|style)\b[^>]*>", html)
    assert marken and all(f'nonce="{kennzeichen}"' in m for m in marken)
    return kennzeichen


def test_vorlagen_ohne_ungekennzeichnete_skripte():
    for f in (BASIS / "vorlagen").glob("*.html"):
        text = f.read_text(encoding="utf-8")
        for zeile in text.splitlines():                                                                  # nachgeladene Skripte
            assert not re.search(r"createElement\(['\"]script", zeile) or "csp_nonce()" in zeile, (f.name, zeile)
        assert text.count('id="drucken"') == 0 or "print()" in text, f.name
        for marke in re.findall(r"<(?:script|style)\b[^>]*>", text):
            assert 'nonce="{{ csp_nonce() }}"' in marke, (f.name, marke)
        assert not re.search(r"""\son[a-z]+\s*=\s*["']""", text) and "javascript:" not in text, f.name
    for f in (BASIS / "wmscout" / "web" / "static").glob("*.js"):
        assert not re.search(r"""\son[a-z]+=\\?["']|\beval\(|new Function|javascript:|createElement\(.script""", f.read_text(encoding="utf-8")), f.name


def test_jede_seite_hat_ein_eigenes_kennzeichen(app):
    anna = Client(app.server_address[1], host="a.test").anmelden("Geheimname Anna")
    gesehen = []
    for pfad in (*SEITEN, "/anfragen"):
        s, html, r = anna("GET", pfad)
        assert s == 200, pfad
        gesehen.append(pruefe_seite(html, r.getheader("Content-Security-Policy")))
    assert len(set(gesehen)) == len(gesehen)
    for pfad in ("/api/ich", "/static/mobil.js"):
        assert "script-src 'none'" in anna("GET", pfad)[2].getheader("Content-Security-Policy")


def test_betreiber_seiten(srv):
    s, html, kopf = rufe(srv, "GET", "/betrieb")
    pruefe_seite(html, kopf["Content-Security-Policy"])
    s, html, kopf = rufe(srv, "GET", "/betrieb", kopf=anmelden(srv))
    pruefe_seite(html, kopf["Content-Security-Policy"])
    assert "Überwachung: nicht eingerichtet" in html


# ---------------------------------------------------------------- CSRF
def test_token_gilt_nur_fuer_die_eigene_anmeldung(app):
    port, k = app.server_address[1], app.mandanten["firma-a"][0]
    anna, mia = (Client(port, host="a.test").anmelden(n) for n in ("Geheimname Anna", "Mia"))
    zweites = Client(port, host="a.test").anmelden("Geheimname Anna")
    assert len({anna.csrf, mia.csrf, zweites.csrf, k.token}) == 4
    sitzung = anna.cookie.split("=", 1)[1]
    assert anna.csrf == csrf_token(sitzung) and sitzung not in anna.csrf
    eigenes = anna.csrf
    for fremd in (mia.csrf, zweites.csrf, k.token, "", "ä", eigenes[:-1]):
        anna.csrf = fremd.encode("utf-8").decode("latin-1")
        s, d, _ = anna("POST", "/api/notiz", {"id": "x", "text": "y"})
        assert (s, d["grund"]) == (403, "csrf"), fremd
    anna.csrf = eigenes
    assert anna("POST", "/api/notiz", {"id": "x", "text": "y"})[1].get("grund") != "csrf"


@pytest.mark.parametrize("pfad", ["/", "/konto"])
def test_seite_traegt_das_token_der_anmeldung(app, pfad):
    k = app.mandanten["firma-a"][0]
    anna = Client(app.server_address[1], host="a.test").anmelden("Geheimname Anna")
    html = anna("GET", pfad)[1]
    assert anna.csrf in html and k.token not in html


def test_token_uebersteht_neustart_und_endet_mit_der_anmeldung(app):
    k = app.mandanten["firma-a"][0]
    anna = Client(app.server_address[1], host="a.test").anmelden("Geheimname Anna")
    k.token = "nach-neustart-anderes-token"
    assert anna("POST", "/api/notiz", {"id": "x", "text": "y"})[1].get("grund") != "csrf"
    alt = anna.csrf
    assert anna("POST", "/api/logout", {})[0] == 200
    anna.anmelden("Geheimname Anna")
    anna.csrf = alt
    assert anna("POST", "/api/notiz", {"id": "x", "text": "y"})[1]["grund"] == "csrf"
