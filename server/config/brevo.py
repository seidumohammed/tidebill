"""Send email through Brevo's web API.

Free Render apps cannot reach the usual mail ports, but they can make
web requests.
"""

import base64
import re
from email.utils import parseaddr

import httpx
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend
from django.utils.html import escape

URL = "https://api.brevo.com/v3/smtp/email"
LONGEST_NAME = 70


class NotAcceptedError(Exception):
    """Brevo answered, and did not take the email."""


def _person(address):
    name, email = parseaddr(address)
    return {"email": email} | ({"name": name[:LONGEST_NAME]} if name else {})


def _as_html(text):
    """The same words, with only our own links made clickable."""
    ours = re.escape(escape(settings.SITE_URL))
    linked = re.sub(
        rf"{ours}/[^\s<]+",
        lambda found: f'<a href="{found[0]}">{found[0]}</a>',
        escape(text),
    )
    return "".join(
        f"<p>{part.replace(chr(10), '<br>')}</p>"
        for part in linked.strip().split("\n\n")
    )


class BrevoBackend(BaseEmailBackend):
    def __init__(self, *, api_key, **options):
        super().__init__(**options)
        self.api_key = api_key

    def send_messages(self, email_messages):
        for message in email_messages:
            self._send(message)
        return len(email_messages)

    def _send(self, message):
        body = {
            "sender": _person(message.from_email),
            "to": [_person(address) for address in message.to],
            "subject": message.subject,
            "textContent": message.body,
            "htmlContent": _as_html(message.body),
        }
        if message.reply_to:
            body["replyTo"] = _person(message.reply_to[0])
        if message.attachments:
            body["attachment"] = [
                {"name": name, "content": base64.b64encode(content).decode()}
                for name, content, _ in message.attachments
            ]
        response = httpx.post(
            URL, json=body, headers={"api-key": self.api_key}, timeout=15
        )
        if not response.is_success:
            try:
                answer = response.json()
                reason = f"{answer.get('code')}: {answer.get('message')}"
            except (ValueError, AttributeError):
                reason = "no details"
            raise NotAcceptedError(f"{response.status_code} {reason}")
