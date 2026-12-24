"""A stand-in for Paystack, for development without an account.

    python scripts/fake_paystack.py

No money and no real card is involved. It answers the five requests
Tidebill makes, shows a payment page with "Pay" and "Cancel", and sends
signed webhooks to the API on port 8030. Everything is kept in memory
and forgotten when it stops. It copies the shape of Paystack's published
examples, so it is no proof that the real service behaves the same way.
"""

import hashlib
import hmac
import html
import json
import os
import threading
import urllib.request
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

PORT = 8060
KEY = os.environ.get("PAYSTACK_SECRET_KEY", "sk_test_stand_in")
WEBHOOK_URL = os.environ.get(
    "FAKE_PAYSTACK_WEBHOOK", "http://127.0.0.1:8030/api/webhooks/paystack/"
)
payments, refunds = {}, {}
lock = threading.Lock()


def now():
    return (
        datetime.now(UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def send_webhook(event, data):
    body = json.dumps({"event": event, "data": data}).encode()
    signature = hmac.new(KEY.encode(), body, hashlib.sha512).hexdigest()
    headers = {
        "Content-Type": "application/json",
        "X-Paystack-Signature": signature,
    }
    try:
        with urllib.request.urlopen(
            urllib.request.Request(WEBHOOK_URL, body, headers), timeout=10
        ) as answer:
            print(f"Webhook {event}: {answer.status}")
    except OSError as error:
        print(f"Webhook {event} was not delivered: {error}")


def finish_refund(refund):
    refund["status"] = "processed"
    send_webhook(
        "refund.processed",
        {
            "status": "processed",
            "transaction_reference": refund["transaction_reference"],
            "domain": "test",
        },
    )


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body, kind="application/json", **headers):
        body = (
            body.encode()
            if isinstance(body, str)
            else json.dumps(body).encode()
        )
        self.send_response(status)
        for name, value in {
            "Content-Type": kind,
            "Content-Length": len(body),
            **headers,
        }.items():
            self.send_header(name, str(value))
        self.end_headers()
        self.wfile.write(body)

    def _ok(self, data):
        self._send(200, {"status": True, "message": "OK", "data": data})

    def _no(self, status, message):
        self._send(status, {"status": False, "message": message})

    def _signed_in(self):
        if self.headers.get("Authorization") == f"Bearer {KEY}":
            return True
        self._no(401, "Invalid key")
        return False

    def do_GET(self):
        path, query = (
            urlsplit(self.path).path,
            parse_qs(urlsplit(self.path).query),
        )
        if path.startswith("/pay/"):
            return self._page(payments.get(path[5:]))
        if not self._signed_in():
            return None
        if path.startswith("/transaction/verify/"):
            payment = payments.get(path.rsplit("/", 1)[1])
            return (
                self._ok(payment)
                if payment
                else self._no(400, "Transaction reference not found")
            )
        if path == "/refund":
            wanted = query.get("reference", [""])[0]
            return self._ok(
                [r for r in refunds.values() if r["reference"] == wanted]
            )
        refund = refunds.get(path.rsplit("/", 1)[1])
        return (
            self._ok(refund) if refund else self._no(404, "Refund not found")
        )

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path.startswith("/pay/"):
            return self._decide(
                payments.get(self.path[5:]), parse_qs(raw.decode())
            )
        if not self._signed_in():
            return None
        with lock:
            if self.path == "/transaction/initialize":
                return self._initialize(json.loads(raw))
            return self._refund(json.loads(raw))

    def _initialize(self, data):
        if data["reference"] in payments:
            return self._no(400, "Duplicate Transaction Reference")
        payments[data["reference"]] = {
            **data,
            "id": len(payments) + 1,
            "domain": "test",
            "status": "abandoned",
            "fees": None,
            "paid_at": None,
        }
        url = f"http://localhost:{PORT}/pay/{data['reference']}"
        return self._ok(
            {
                "authorization_url": url,
                "access_code": "stand-in",
                "reference": data["reference"],
            }
        )

    def _refund(self, data):
        if any(r["reference"] == data["reference"] for r in refunds.values()):
            return self._no(409, "A refund with this reference already exists")
        payment = payments.get(data["transaction"])
        if not payment or payment["status"] != "success":
            return self._no(400, "Transaction has not been paid")
        earlier = sum(
            r["amount"]
            for r in refunds.values()
            if r["transaction_reference"] == data["transaction"]
        )
        if earlier + data["amount"] > payment["amount"]:
            return self._no(400, "Refund is more than the transaction")
        refund = {
            "id": len(refunds) + 1,
            "reference": data["reference"],
            "transaction_reference": data["transaction"],
            "amount": data["amount"],
            "status": "pending",
        }
        refunds[str(refund["id"])] = refund
        threading.Timer(3, finish_refund, [refund]).start()
        return self._ok(refund)

    def _page(self, payment):
        if payment is None:
            return self._no(404, "No such payment")
        amount = f"{payment['currency']} {payment['amount'] / 100:,.2f}"
        return self._send(
            200,
            f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<title>Stand-in payment page</title>
<style>
body {{ font: 16px system-ui; max-width: 24rem; margin: 4rem auto; }}
</style>
<h1 style="font-size:1.3rem">Stand-in payment page</h1>
<p>This is not Paystack. No money moves.</p>
<p><strong>{html.escape(amount)}</strong>
for {html.escape(payment["email"])}</p>
<form method="post"><button name="do" value="pay">Pay</button>
<button name="do" value="cancel">Cancel</button></form></body></html>""",
            "text/html; charset=utf-8",
        )

    def _decide(self, payment, form):
        if payment is None:
            return self._no(404, "No such payment")
        if form.get("do") == ["pay"] and payment["status"] != "success":
            fee = payment["amount"] * 195 // 10_000
            payment.update(status="success", fees=fee, paid_at=now())
            threading.Thread(
                target=send_webhook, args=("charge.success", payment)
            ).start()
        query = urlencode(
            {"trxref": payment["reference"], "reference": payment["reference"]}
        )
        return self._send(
            303,
            "",
            "text/plain",
            Location=f"{payment['callback_url']}?{query}",
        )

    def log_message(self, *args):
        print(f"{self.command} {urlsplit(self.path).path}")


if __name__ == "__main__":
    print(
        f"Stand-in Paystack on http://localhost:{PORT} (nothing here is real)",
        flush=True,
    )
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
