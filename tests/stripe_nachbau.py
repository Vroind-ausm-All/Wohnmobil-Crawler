"""Nachgebildetes Stripe für Tests: Kunden, Preise, Bezahlseiten, Abos und Rechnungen im Speicher, dazu unterschriebene Meldungen.

GRENZE: Verhalten nach der öffentlichen Dokumentation nachgebaut, nicht mit dem echten Dienst abgeglichen.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlparse

from wmscout.zahlung import Voruebergehend, _flach

GEHEIMNIS = "whsec_test"
START, BETRIEB = "price_start", "price_betrieb"


class StripeNachbau:
    echt = False

    def __init__(self, uhr):
        self.uhr, self.rufe, self.stoerung, self.n = uhr, [], None, 0
        self.kunden, self.abos, self.sitzungen, self.rechnungen, self.einmalig = {}, {}, {}, [], {}
        self.preise = {k: {"id": k, "active": True, "currency": "eur", "unit_amount": b, "tax_behavior": "exclusive",
                           "recurring": {"interval": "month", "interval_count": 1}} for k, b in ((START, 9900), (BETRIEB, 123450))}

    def _nr(self, art):
        self.n += 1
        return f"{art}_{self.n}"

    def __call__(self, methode, pfad, daten=None, einmalig=None):
        if einmalig and einmalig in self.einmalig:
            return self.einmalig[einmalig]
        erg = self._ruf(methode, pfad, daten)
        if einmalig:
            self.einmalig[einmalig] = erg
        return erg

    def _ruf(self, methode, pfad, daten):
        d, teile = dict(_flach(daten or {})), pfad.split("/")
        self.rufe.append((methode, pfad, d))
        if self.stoerung:
            raise self.stoerung
        if teile[0] == "prices":
            return self.preise[teile[1]]
        if teile[0] == "tax_rates":
            return {"id": teile[1], "active": True, "percentage": 19.0, "inclusive": False}
        if teile[0] == "customers":
            nr = teile[1] if len(teile) > 1 else self._nr("cus")
            self.kunden.setdefault(nr, {"id": nr}).update(d)
            return self.kunden[nr]
        if teile[0] == "checkout":
            if len(teile) == 2:
                nr = self._nr("cs")
                self.sitzungen[nr] = {"id": nr, "status": "open", "url": f"https://checkout.stripe.com/c/pay/{nr}", "daten": d}
                return self.sitzungen[nr]
            s = self.sitzungen[teile[2]]
            if teile[-1] == "expire":
                if s["status"] != "open":
                    raise Voruebergehend("abgelehnt", 400, "invalid_request_error")
                s["status"] = "expired"
            return s
        if teile[0] == "subscriptions":
            if methode == "GET":
                return {"data": [a for a in reversed(self.abos.values()) if a["customer"] == d["customer"]]}
            if methode == "DELETE":
                self.abos[teile[1]]["status"] = "canceled"
                return self.abos[teile[1]]
            if len(teile) == 1:
                return self.abo(d["customer"], d["items[0][price]"], art=d["collection_method"], trial=d.get("trial_end"))
            self.abos[teile[1]]["cancel_at"] = int(d["cancel_at"]) if d["cancel_at"] else None
            return self.abos[teile[1]]
        if teile[0] == "billing_portal":
            return {"url": f"https://billing.stripe.com/p/session/{d['customer']}"}
        if teile[0] == "invoices":
            return {"data": [r for r in self.rechnungen if r["customer"] == d["customer"]]}
        raise AssertionError(f"unerwartet: {methode} {pfad}")

    # ---------- Was der Kunde bei Stripe tut
    def abo(self, kunde, preis, art="charge_automatically", trial=None, status=None):
        nr = self._nr("sub")
        self.abos[nr] = {"id": nr, "customer": kunde, "status": status or ("trialing" if trial else "active"), "collection_method": art, "cancel_at": None,
                         "items": {"data": [{"price": {"id": preis}, "current_period_end": int(trial or self.uhr() + 30 * 86400)}]}}
        return self.abos[nr]

    def bezahle(self, sitzung):
        s = self.sitzungen[sitzung]
        assert s["status"] == "open"
        s["status"] = "complete"
        return self.abo(s["daten"]["customer"], s["daten"]["line_items[0][price]"], trial=s["daten"].get("subscription_data[trial_end]"))

    def rechnung(self, kunde, status="open", **felder):
        r = {"id": self._nr("in"), "customer": kunde, "status": status, "number": f"WS-{self.n:04d}", "created": int(self.uhr()), "total": 11781,
             "currency": "eur", "due_date": int(self.uhr()) + 14 * 86400, "hosted_invoice_url": "https://invoice.stripe.com/i/x",
             "invoice_pdf": "https://pay.stripe.com/invoice/x/pdf", **felder}
        self.rechnungen.append(r)
        return r

    def meldung(self, objekt, typ="customer.subscription.updated", echt=False, geheimnis=GEHEIMNIS, zeit=None):
        """(Inhalt, Kopfzeile ``Stripe-Signature``)"""
        roh = json.dumps({"id": self._nr("evt"), "type": typ, "livemode": echt, "data": {"object": objekt}}).encode()
        t = int(self.uhr() if zeit is None else zeit)
        return roh, f"t={t},v1={hmac.new(geheimnis.encode(), str(t).encode() + b'.' + roh, hashlib.sha256).hexdigest()},v0=alt"


def starte_http(nachbau, port=0):
    """Derselbe Nachbau hinter echtem HTTP – prüft Kodierung, Anmeldung und Fehlerbehandlung von ``zahlung.Stripe``."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _los(self):
            u = urlparse(self.path)
            koerper = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            self.server.koepfe.append(dict(self.headers))
            try:
                status, d = 200, nachbau(self.command, u.path.removeprefix("/v1/"), dict(parse_qsl(u.query or koerper, keep_blank_values=True)))
            except Voruebergehend as e:
                status, d = e.status or 500, {"error": {"type": e.code, "message": "geheime Angabe eva@example.org"}}
            b = json.dumps(d).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        do_GET = do_POST = do_DELETE = _los
    s = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    s.koepfe = []
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s
