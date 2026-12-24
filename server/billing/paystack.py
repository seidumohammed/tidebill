"""Talking to Paystack:

a small API client and the webhook signature check. Test mode only.

Sources: Paystack's OpenAPI description and documentation samples on
github.com/PaystackOSS.
"""

import hashlib
import hmac
import re
import time
from urllib.parse import quote

import httpx
from django.conf import settings

CURRENCIES = {
    "GHS",
    "KES",
    "NGN",
    "USD",
}  # Those Paystack takes, out of the ones Tidebill has.
TOLERANCE_SECONDS = 300


class ProviderUnavailableError(Exception):
    """We do not know whether the request worked. Ask again later."""


class ProviderRefusedError(Exception):
    """Paystack answered no.

    Repeating the same request will not help.
    """

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def configured():
    return bool(settings.PAYSTACK_SECRET_KEY)


def _call(method, path, **options):
    try:
        response = httpx.request(
            method,
            settings.PAYSTACK_URL + path,
            headers={
                "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}"
            },
            timeout=10,
            **options,
        )
        body = response.json()
    except (httpx.HTTPError, ValueError) as error:
        raise ProviderUnavailableError(type(error).__name__) from error
    # A wrong key (401) is our mistake to fix, not an answer about the
    # payment.
    if response.status_code >= 500 or response.status_code in (
        401,
        403,
        408,
        429,
    ):
        raise ProviderUnavailableError(f"HTTP {response.status_code}")
    if not isinstance(body, dict):
        raise ProviderUnavailableError("Unexpected answer")
    if response.status_code >= 400 or not body.get("status"):
        raise ProviderRefusedError(
            response.status_code, str(body.get("message", ""))[:200]
        )
    return body.get("data")


def start_transaction(
    *, reference, email, amount_minor, currency, callback_url
):
    """Returns the address of the page where the customer pays."""
    data = _call(
        "POST",
        "/transaction/initialize",
        json={
            "reference": reference,
            "email": email,
            "amount": amount_minor,
            "currency": currency,
            "callback_url": callback_url,
        },
    )
    return data["authorization_url"]


def fetch_transaction(reference):
    return _call("GET", f"/transaction/verify/{quote(reference, safe='')}")


def create_refund(*, reference, transaction, amount_minor, currency, note):
    """Safe to repeat:

    Paystack allows one refund for each reference, so a second try finds
    the first.
    """
    try:
        return _call(
            "POST",
            "/refund",
            json={
                "reference": reference,
                "transaction": transaction,
                "amount": amount_minor,
                "currency": currency,
                "merchant_note": note,
            },
        )
    except ProviderRefusedError as error:
        if error.status != 409:
            raise
    data = _call("GET", "/refund", params={"reference": reference})
    for refund in data if isinstance(data, list) else [data]:
        if refund and refund.get("reference") == reference:
            return refund
    raise ProviderUnavailableError("The refund exists but could not be found")


def fetch_refund(provider_id):
    return _call("GET", f"/refund/{quote(provider_id, safe='')}")


def signature_is_valid(body: bytes, headers, *, now=None):
    """Check that Paystack sent this body, and that nobody changed it.

    The newer header signs a timestamp too, so an old message cannot be
    replayed later. Once its secret is set, the older header is refused:
    otherwise a leaked API key would be enough to forge messages.
    """
    if settings.PAYSTACK_WEBHOOK_SECRET:
        return _new_signature_is_valid(
            body, headers.get("Paystack-Signature", ""), now or time.time()
        )
    expected = hmac.new(
        settings.PAYSTACK_SECRET_KEY.encode(), body, hashlib.sha512
    ).hexdigest()
    return _same(expected, headers.get("X-Paystack-Signature", ""))


def _new_signature_is_valid(body, header, now):
    """Check a signature in the newer format.

    The header looks like t=<seconds>,v1=<key id>:<hex>, with one v1 for
    each secret in use.
    """
    parts = [part.strip().partition("=") for part in header.split(",")]
    times = [value for name, _, value in parts if name == "t"]
    if len(times) != 1 or not re.fullmatch(r"[0-9]{1,12}", times[0]):
        return False
    if abs(now - int(times[0])) > TOLERANCE_SECONDS:
        return False
    signed = times[0].encode() + b"." + body
    expected = hmac.new(
        settings.PAYSTACK_WEBHOOK_SECRET.encode(), signed, hashlib.sha512
    ).hexdigest()
    return any(
        _same(expected, value.partition(":")[2])
        for name, _, value in parts
        if name == "v1"
    )


def _same(expected, given):
    # Takes the same time wherever the first difference is, so it gives
    # no hints.
    return hmac.compare_digest(expected.encode(), given.encode())
