"""Härtung der Web-App (Phase G0, ADR-030): Bremse gegen Passwort-Raten, Sicherheits-Header, Herkunftsprüfung.

Alles ohne zusätzliche Dienste und im Speicher des laufenden Servers (ein Neustart setzt die Bremse zurück – für den
Pilotbetrieb gehören zusätzlich Ratenlimits in den Reverse-Proxy, docs/PILOTBETRIEB.md).
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections import deque
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

# Skripte laufen nur mit dem Einmal-Kennzeichen (Nonce) der Seite: eingeschleuste <script>, onclick= und javascript: bleiben wirkungslos
# (ADR-082). Ebenso <style>. style="…" bleibt erlaubt – damit lässt sich kein Skript starten; style-src gilt nur für ältere Browser, die
# style-src-elem/-attr nicht kennen. Ohne Kennzeichen (JSON, Dateien) läuft gar kein Skript.
_CSP = ("default-src 'self'; script-src {skript}; worker-src 'self'; style-src 'self' 'unsafe-inline'; style-src-elem 'self'{stil}; "
        "style-src-attr 'unsafe-inline'; img-src 'self' data: blob: https:; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'self'; object-src 'none'")
CSP = _CSP.format(skript="'none'", stil="")
SICHERHEITS_KOPF = {"Content-Security-Policy": CSP, "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff",
                    "Referrer-Policy": "no-referrer", "Permissions-Policy": "geolocation=(), microphone=()",
                    "Cross-Origin-Opener-Policy": "same-origin"}

_seite = threading.local()                   # jede Anfrage hat ihren eigenen Thread


def csp_nonce() -> str:
    """In den Vorlagen: ``<script nonce="{{ csp_nonce() }}">``. Gleich für die ganze Seite, bis ``seiten_kopf`` sie abschließt."""
    if not getattr(_seite, "nonce", None):
        _seite.nonce = secrets.token_urlsafe(18)
    return _seite.nonce


def seiten_kopf() -> dict[str, str]:
    """Kopfzeile zur eben erzeugten HTML-Seite; die nächste Seite bekommt ein neues Kennzeichen."""
    n, _seite.nonce = csp_nonce(), None
    return {"Content-Security-Policy": _CSP.format(skript=f"'nonce-{n}'", stil=f" 'nonce-{n}'")}


def vorlagen_umgebung(basis: Path) -> Environment:
    env = Environment(loader=FileSystemLoader(str(basis / "vorlagen")), autoescape=True)
    env.globals["csp_nonce"] = csp_nonce
    return env


def csrf_token(sitzung: str) -> str:
    """Token für ändernde Anfragen, abgeleitet aus der Sitzung: gilt nur für diese Anmeldung und übersteht einen Neustart des Servers.
    Die Sitzung lässt sich daraus nicht berechnen."""
    return hmac.new(sitzung.encode("utf-8", "replace"), b"wohnmobil-scout csrf v1", hashlib.sha256).hexdigest()


class LoginBremse:
    """Fehlversuche je (IP, Name) und je IP in einem Zeitfenster; ab der Grenze wird bis zum Ablauf des ältesten Versuchs
    gesperrt (429). Je Paar statt je Name: ein Angreifer kann so nicht den Zugang eines Kollegen von dessen Gerät aus sperren."""

    def __init__(self, max_je_name: int = 5, max_je_ip: int = 20, fenster_sek: int = 900, uhr=time.monotonic):
        self.max_name, self.max_ip, self.fenster, self.uhr = max_je_name, max_je_ip, fenster_sek, uhr
        self._fehler: dict[tuple, deque] = {}
        self._sperre = threading.Lock()

    def _aufraeumen(self, schluessel: tuple, jetzt: float) -> deque:
        d = self._fehler.setdefault(schluessel, deque())
        while d and d[0] <= jetzt - self.fenster:
            d.popleft()
        return d

    def wartezeit(self, ip: str, name: str) -> int:
        """Sekunden bis zum nächsten erlaubten Versuch (0 = jetzt erlaubt)."""
        jetzt = self.uhr()
        with self._sperre:
            warten = 0.0
            for schluessel, grenze in ((("ip", ip), self.max_ip), (("name", ip, name.strip().lower()), self.max_name)):
                d = self._aufraeumen(schluessel, jetzt)
                if len(d) >= grenze:
                    warten = max(warten, d[0] + self.fenster - jetzt)
            return int(warten + 0.999)

    def fehlschlag(self, ip: str, name: str):
        jetzt = self.uhr()
        with self._sperre:
            for schluessel in (("ip", ip), ("name", ip, name.strip().lower())):
                self._aufraeumen(schluessel, jetzt).append(jetzt)
            if len(self._fehler) > 10_000:           # Speicher begrenzen: leere Einträge verwerfen
                for k in [k for k, d in self._fehler.items() if not d]:
                    del self._fehler[k]

    def erfolg(self, ip: str, name: str):
        with self._sperre:
            self._fehler.pop(("name", ip, name.strip().lower()), None)
