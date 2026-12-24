"""Answer requests as Paystack's published examples do.

It can also be told to fail.
"""

import hashlib
import hmac
import json

import httpx

KEY = "sk_test_for_tests"


class FakePaystack:
    def __init__(self):
        self.payments, self.refunds, self.calls = {}, {}, []
        self.broken = (
            # An exception to raise, or a status code to answer with.
            None
        )
        self.lose_answers = (
            # Do the work, but let the connection drop before answering.
            False
        )

    def request(
        self, method, url, *, headers, timeout, json=None, params=None
    ):
        assert headers["Authorization"] == f"Bearer {KEY}"
        path = url.removeprefix("https://api.paystack.co")
        self.calls.append((method, path))
        if isinstance(self.broken, Exception):
            raise self.broken
        if self.broken:
            return httpx.Response(
                self.broken, json={"status": False, "message": "Broken"}
            )
        status, body = self._answer(method, path, json, params)
        if self.lose_answers:
            raise httpx.ReadTimeout("The answer was lost")
        return httpx.Response(status, json=body)

    def _answer(self, method, path, data, params):
        if path == "/transaction/initialize":
            self.payments[data["reference"]] = {
                "id": len(self.payments) + 1,
                "reference": data["reference"],
                "amount": data["amount"],
                "currency": data["currency"],
                "status": "abandoned",
                "domain": "test",
                "fees": None,
                "paid_at": None,
            }
            return self._ok(
                {
                    "authorization_url": (
                        f"https://checkout.test/{data['reference']}"
                    )
                }
            )
        if path.startswith("/transaction/verify/"):
            payment = self.payments.get(path.rsplit("/", 1)[1])
            return (
                self._ok(payment)
                if payment
                else self._no(400, "Transaction reference not found")
            )
        if (method, path) == ("POST", "/refund"):
            if data["reference"] in self.refunds:
                return self._no(
                    409, "A refund with this reference already exists"
                )
            refund = {**data, "id": len(self.refunds) + 1, "status": "pending"}
            self.refunds[data["reference"]] = refund
            return self._ok(refund)
        if path == "/refund":
            return self._ok([self.refunds[params["reference"]]])
        return self._ok(
            next(
                r
                for r in self.refunds.values()
                if path == f"/refund/{r['id']}"
            )
        )

    @staticmethod
    def _ok(data):
        return 200, {"status": True, "message": "OK", "data": data}

    @staticmethod
    def _no(status, message):
        return status, {"status": False, "message": message}

    def customer_pays(self, payment, **changes):
        self.payments[payment.reference].update(
            {
                "status": "success",
                "fees": 95,
                "paid_at": "2026-12-20T09:15:02.000Z",
            }
            | changes
        )

    def finish_refund(self, refund, status="processed"):
        self.refunds[refund.reference]["status"] = status


def signed(event, data, key=KEY):
    """Return the body and headers of a signed webhook.

    They are signed the way Paystack signs with a secret key.
    """
    body = json.dumps({"event": event, "data": data}).encode()
    return body, {
        "X-Paystack-Signature": (
            hmac.new(key.encode(), body, hashlib.sha512).hexdigest()
        )
    }
