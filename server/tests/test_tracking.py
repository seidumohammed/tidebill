import json

import pytest
import sentry_sdk
from django.http import HttpResponse
from django.test import Client
from sentry_sdk.transport import Transport

from config.tracking import start_tracking, without_private_data


class Kept(Transport):
    """Keeps reports here instead of sending them."""

    def __init__(self):
        super().__init__()
        self.reports = []

    def capture_envelope(self, envelope):
        self.reports += [
            item.payload.json for item in envelope.items if item.payload.json
        ]


@pytest.fixture
def reports():
    kept = Kept()
    start_tracking(
        "https://public@sentry.invalid/1", environment="test", transport=kept
    )
    yield kept.reports
    sentry_sdk.init()  # Off again.


def test_a_crash_is_reported_without_private_data(
    reports, monkeypatch, settings
):
    from config import urls

    def broken(request, **kwargs):
        password = "".join(["hunt", "er2"])  # noqa: F841  Joined, because reports include source lines.
        raise RuntimeError(
            "Key (email)=(lena@example.com) already exists, sent with"
            " tbk_abc-123_x"
        )

    pattern = next(
        item for item in urls.urlpatterns if getattr(item, "name", "") == "pay"
    )
    monkeypatch.setattr(pattern, "callback", broken)
    client = Client(raise_request_exception=False)
    response = client.post(
        "/api/pay/a-secret-token/?email=lena@example.com",
        {"card": "body-secret"},
        content_type="application/json",
        headers={
            "Authorization": "Bearer tbk_header-secret",
            "Cookie": "sessionid=cookie-secret",
        },
    )
    assert response.status_code == 500 and isinstance(response, HttpResponse)
    sent = json.dumps(reports)
    assert "RuntimeError" in sent and "test_tracking" in sent
    for private in [
        "lena@",
        "abc-123",
        "a-secret-token",
        "hunter2",
        "body-secret",
        "header-",
        "cookie-",
    ]:
        assert private not in sent, private


def test_links_and_nested_text_are_cleaned():
    dirty = {
        "a": [("https://x.test/invite/12.sig?x=1", 5)],
        "b": "/pay/abc.def/checkout/",
    }
    assert without_private_data(dirty) == {
        "a": [["https://x.test/invite/[removed]?x=1", 5]],
        "b": "/pay/[removed]/checkout/",
    }
