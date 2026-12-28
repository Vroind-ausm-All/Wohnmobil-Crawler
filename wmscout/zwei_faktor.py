"""Zwei-Faktor-Anmeldung für Inhaber (Phase 8d, ADR-081): Einmalcodes einer Authenticator-App (TOTP, RFC 6238) und Notfallcodes.

Das Geheimnis liegt lesbar in der Datenbank des Betriebs (der Server muss damit rechnen), nie im Export, im Log oder im Audit.
Notfallcodes sind zufällig (80 Bit) und nur als Hash gespeichert. Jeder Code gilt genau einmal.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time
from collections.abc import Callable
from datetime import datetime
from urllib.parse import quote, urlencode

from .datenbank import Datenbank

SCHRITT, FENSTER = 30, 1                       # Sekunden je Code; ein Schritt Abweichung der Uhr in beide Richtungen
NOTFALLCODES = 10
ANBIETER = "Wohnmobil-Scout"


def berechne(geheimnis: str, schritt: int) -> str:
    h = hmac.new(base64.b32decode(geheimnis), schritt.to_bytes(8, "big"), hashlib.sha1).digest()
    i = h[-1] & 15
    return f"{(int.from_bytes(h[i:i + 4], 'big') & 0x7FFFFFFF) % 1_000_000:06d}"


def passender_schritt(geheimnis: str, code: str, jetzt: float) -> int | None:
    mitte, treffer = int(jetzt // SCHRITT), None
    for s in range(mitte - FENSTER, mitte + FENSTER + 1):
        if hmac.compare_digest(berechne(geheimnis, s), code):
            treffer = s
    return treffer


def adresse(geheimnis: str, name: str, firma: str) -> str:
    """otpauth-Adresse für die Authenticator-App."""
    return (f"otpauth://totp/{quote(f'{ANBIETER}: {name} ({firma})'[:120], safe='')}?"
            + urlencode({"secret": geheimnis, "issuer": ANBIETER}, quote_via=quote))


def qr_svg(text: str) -> str:
    import segno
    return segno.make(text, error="m", micro=False).svg_inline(scale=4, border=4, dark="#000", light="#fff")


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


class ZweiFaktor:
    def __init__(self, db: Datenbank, uhr: Callable[[], float] = time.time):
        self.db, self.con, self.uhr = db, db.con, uhr

    def _zeile(self, nutzer_id: int):
        return self.con.execute("SELECT geheimnis, aktiv_seit, letzter_schritt FROM zwei_faktor WHERE nutzer_id=?", (nutzer_id,)).fetchone()

    def aktiv(self, nutzer_id: int) -> bool:
        z = self._zeile(nutzer_id)
        return bool(z and z["aktiv_seit"])

    def stand(self, nutzer_id: int) -> dict:
        z = self._zeile(nutzer_id)
        return {"aktiv_seit": z["aktiv_seit"] if z else None,
                "codes": self.con.execute("SELECT COUNT(*) FROM zwei_faktor_codes WHERE nutzer_id=?", (nutzer_id,)).fetchone()[0]}

    def beginne(self, nutzer_id: int) -> str | None:
        """Neues Geheimnis; es gilt erst nach ``aktiviere``. None: schon eingeschaltet (erst ausschalten)."""
        neu = base64.b32encode(secrets.token_bytes(20)).decode()
        with self.db.transaktion():
            if self.aktiv(nutzer_id):
                return None
            self.con.execute("INSERT OR REPLACE INTO zwei_faktor (nutzer_id, geheimnis) VALUES (?,?)", (nutzer_id, neu))
        return neu

    def aktiviere(self, nutzer_id: int, code: str, sitzung_hash: str) -> list[str] | None:
        """Einschalten mit dem ersten Code der App; andere Anmeldungen dieses Zugangs enden. Rückgabe: Notfallcodes (nur jetzt lesbar)."""
        with self.db.transaktion():
            z = self._zeile(nutzer_id)
            if not z or z["aktiv_seit"]:
                return None
            code = re.sub(r"\s", "", code)
            s = passender_schritt(z["geheimnis"], code, self.uhr()) if re.fullmatch(r"[0-9]{6}", code) else None
            if s is None:
                return None
            self.con.execute("UPDATE zwei_faktor SET aktiv_seit=?, letzter_schritt=? WHERE nutzer_id=?",
                             (datetime.now().isoformat(timespec="seconds"), s, nutzer_id))
            self.con.execute("DELETE FROM sitzungen WHERE nutzer_id=? AND token_hash<>?", (nutzer_id, sitzung_hash))
            return self._codes_anlegen(nutzer_id)

    def _codes_anlegen(self, nutzer_id: int) -> list[str]:
        codes = [base64.b32encode(secrets.token_bytes(10)).decode().lower() for _ in range(NOTFALLCODES)]
        self.con.execute("DELETE FROM zwei_faktor_codes WHERE nutzer_id=?", (nutzer_id,))
        self.con.executemany("INSERT INTO zwei_faktor_codes (nutzer_id, code_hash) VALUES (?,?)", [(nutzer_id, _hash(c)) for c in codes])
        return ["-".join(c[i:i + 4] for i in range(0, 16, 4)) for c in codes]

    def neue_codes(self, nutzer_id: int) -> list[str]:
        with self.db.transaktion():
            return self._codes_anlegen(nutzer_id)

    def einloesen(self, nutzer_id: int, eingabe: str) -> bool:
        """Code der App oder Notfallcode prüfen und verbrauchen; ein mitgelesener Code gilt kein zweites Mal."""
        code = re.sub(r"[\s-]", "", eingabe).lower()
        with self.db.transaktion():
            z = self._zeile(nutzer_id)
            if not z or not z["aktiv_seit"]:
                return False
            if re.fullmatch(r"[0-9]{6}", code):
                s = passender_schritt(z["geheimnis"], code, self.uhr())
                return s is not None and self.con.execute("UPDATE zwei_faktor SET letzter_schritt=? WHERE nutzer_id=? AND letzter_schritt<?",
                                                          (s, nutzer_id, s)).rowcount > 0
            if not re.fullmatch(r"[a-z2-7]{16}", code):
                return False
            return self.con.execute("DELETE FROM zwei_faktor_codes WHERE nutzer_id=? AND code_hash=?", (nutzer_id, _hash(code))).rowcount > 0

    def ausschalten(self, nutzer_id: int, sitzungen_beenden: bool = False) -> bool:
        with self.db.transaktion():
            war = self.con.execute("DELETE FROM zwei_faktor WHERE nutzer_id=? AND aktiv_seit IS NOT NULL", (nutzer_id,)).rowcount > 0
            self.con.execute("DELETE FROM zwei_faktor_codes WHERE nutzer_id=?", (nutzer_id,))
            if sitzungen_beenden:
                self.con.execute("DELETE FROM sitzungen WHERE nutzer_id=?", (nutzer_id,))
        return war
