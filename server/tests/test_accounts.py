"""Signing up, signing in, and getting back in."""

import re
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from accounts import links
from accounts.models import User
from billing import emails
from billing.models import Email
from workspaces.models import Workspace

from .conftest import PASSWORD
from .test_concurrency import at_the_same_moment

pytestmark = pytest.mark.django_db
STRONG = "correct-horse-battery"
NEW = {"name": "Efua", "password": STRONG, "workspace_name": "New Co"}


def post(path, client=None, **body):
    client = client or APIClient()
    return client.post(f"/api/auth/{path}/", body, format="json")


def token_from_inbox(page):
    """Ask for what is waiting to be sent, then open the last email."""
    emails.send_due_emails()
    found = re.search(rf"/{page}#(\S+)", mail.outbox[-1].body)
    return found and found[1]


def sign_up(email="Efua@New.test"):
    assert post("sign-up", email=email).status_code == 202
    return token_from_inbox("finish")


def forgot(email="owner@acme.test"):
    assert post("forgot-password", email=email).status_code == 202
    return token_from_inbox("reset")


# Signing up


def test_sign_up_from_the_first_page_to_a_workspace():
    token = sign_up()
    assert mail.outbox[0].to == ["efua@new.test"]
    assert not User.objects.exists()  # Nothing until the link is opened.
    checked = post("check-link", kind="sign_up", token=token)
    assert checked.json() == {"email": "efua@new.test"}
    client = APIClient()
    response = post("register", client, token=token, **NEW)
    assert response.status_code == 201
    assert response.json()["user"]["email"] == "efua@new.test"
    assert response.json()["workspaces"][0]["role"] == "owner"
    assert client.get("/api/auth/session/").json()["user"]["name"] == "Efua"


def test_a_sign_up_link_works_once():
    token = sign_up()
    assert post("register", token=token, **NEW).status_code == 201
    link = post("check-link", kind="sign_up", token=token)
    assert link.status_code == 404
    again = post("register", token=token, **NEW)
    assert again.status_code == 409 and Workspace.objects.count() == 1


def test_a_changed_or_old_sign_up_link_is_refused(monkeypatch):
    token = sign_up()
    for bad in (token[:-1], "x", token.replace(token[0], "A", 1) + "b"):
        assert post("register", token=bad, **NEW).status_code == 409
    monkeypatch.setattr(links, "SIGN_UP_LASTS", -1)
    assert post("register", token=token, **NEW).status_code == 409
    assert not User.objects.exists()


def test_a_link_cannot_be_used_for_the_other_purpose(acme):
    reset, sign_up_link = forgot(), sign_up()
    assert post("register", token=reset, **NEW).status_code == 409
    body = {"token": sign_up_link, "password": STRONG}
    assert post("reset-password", **body).status_code == 409


@pytest.mark.parametrize(
    "change",
    [
        {"password": "short"},
        {"password": "password1234"},
        {"password": "efua@new.test"},
        {"name": ""},
        {"name": "Win at https://bad.test"},
        {"workspace_name": "www.bad.test"},
    ],
)
def test_bad_details_save_nothing(change):
    token = sign_up()
    response = post("register", token=token, **NEW | change)
    assert response.status_code == 400
    assert not User.objects.exists() and not Workspace.objects.exists()


def test_sign_up_does_not_reveal_who_has_an_account(acme):
    known = post("sign-up", email="OWNER@acme.test")
    unknown = post("sign-up", email="nobody@acme.test")
    assert known.status_code == unknown.status_code == 202
    assert known.content == unknown.content == b""
    emails.send_due_emails()
    first, second = mail.outbox
    assert "already have" in first.subject and "/reset#" in first.body
    assert "/finish#" in second.body


@pytest.mark.parametrize("missing", ["switch", "mail", "contact"])
def test_registration_stays_closed_until_everything_is_ready(
    settings, acme, missing
):
    token = links.sign_up_url("a@a.test").partition("#")[2]
    if missing == "switch":
        settings.REGISTRATION_OPEN = False
    elif missing == "mail":
        settings.MAILERS = {}
    else:
        settings.CONTACT_EMAIL = ""
    session = APIClient().get("/api/auth/session/").json()
    assert session["registration_open"] is False
    assert post("sign-up", email="a@a.test").status_code == 403
    assert post("register", token=token, **NEW).status_code == 403
    made = post("workspaces", acme.owner_client, name="Second")
    assert made.status_code == 403
    assert not Email.objects.exists() and Workspace.objects.count() == 1


def test_one_address_gets_at_most_three_emails_an_hour(acme):
    for _ in range(5):
        assert post("sign-up", email="a@a.test").status_code == 202
        assert post("forgot-password", email="a@a.test").status_code == 202
    assert Email.objects.filter(to="a@a.test").count() == 3
    Email.objects.update(created_at=timezone.now() - timedelta(hours=2))
    post("sign-up", email="a@a.test")
    assert Email.objects.filter(to="a@a.test").count() == 4


# Signing in


def test_sign_in_and_out(acme):
    client = APIClient()
    body = {"email": "Owner@acme.test", "password": PASSWORD}
    assert post("sign-in", client, **body).status_code == 200
    assert post("sign-out", client).status_code == 204
    assert client.get("/api/auth/session/").json()["user"] is None


def test_sign_in_gives_the_same_answer_for_unknown_email_and_wrong_password(
    acme,
):
    answers = [
        post("sign-in", email=email, password="wrong").json()
        for email in ("owner@acme.test", "nobody@acme.test")
    ]
    assert answers[0] == answers[1]


def test_guesses_at_one_account_are_limited_and_others_can_still_sign_in(
    acme, rival
):
    codes = [
        post(
            "sign-in",
            email=f"{'O' * (n % 2) or 'o'}wner@acme.test",
            password="wrong",
        ).status_code
        for n in range(21)
    ]
    assert codes == [400] * 20 + [429]
    other = post("sign-in", email="owner@rival.test", password=PASSWORD)
    assert other.status_code == 200


@pytest.mark.parametrize("body", ["[]", '"x"', "{", "null"])
def test_sign_in_refuses_a_body_that_makes_no_sense(body):
    response = APIClient().post(
        "/api/auth/sign-in/", body, content_type="application/json"
    )
    assert response.status_code == 400


@pytest.mark.parametrize(
    "path",
    [
        "sign-in",
        "sign-up",
        "forgot-password",
        "check-link",
        "register",
        "reset-password",
    ],
)
def test_the_public_forms_need_a_csrf_token(path):
    client = APIClient(enforce_csrf_checks=True)
    assert post(path, client).status_code == 403
    client.get("/api/auth/session/")
    token = client.cookies["csrftoken"].value
    response = client.post(
        f"/api/auth/{path}/", {}, format="json", HTTP_X_CSRFTOKEN=token
    )
    assert response.status_code == 400


def test_changes_need_a_csrf_token_after_signing_in(acme):
    client = APIClient(enforce_csrf_checks=True)
    client.force_login(acme.owner)
    assert post("profile", client).status_code == 403
    new = {"name": "A", "email": "a@a.test"}
    response = client.post(acme.url("customers/"), new, format="json")
    assert response.status_code == 403
    client.get("/api/auth/session/")
    response = client.post(
        acme.url("customers/"),
        new,
        format="json",
        HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
    )
    assert response.status_code == 201


# Forgotten passwords


def test_a_forgotten_password(acme):
    token = forgot()
    link = post("check-link", kind="reset", token=token)
    assert link.json() == {"email": "owner@acme.test"}
    client = APIClient()
    body = {"token": token, "password": STRONG}
    assert post("reset-password", client, **body).status_code == 200
    assert client.get(acme.url("customers/")).status_code == 200
    # Whoever was signed in with the old password is signed out.
    assert acme.owner_client.get(acme.url("customers/")).status_code == 401
    old = post("sign-in", email="owner@acme.test", password=PASSWORD)
    assert old.status_code == 400


def test_a_reset_link_works_once(acme):
    token = forgot()
    body = {"token": token, "password": STRONG}
    assert post("reset-password", **body).status_code == 200
    assert post("reset-password", **body).status_code == 409


def test_a_reset_link_runs_out_after_an_hour(acme, settings):
    assert settings.PASSWORD_RESET_TIMEOUT == 3600
    token = forgot()
    settings.PASSWORD_RESET_TIMEOUT = -1
    body = {"token": token, "password": STRONG}
    assert post("reset-password", **body).status_code == 409


def test_a_reset_link_opens_only_its_own_account(acme, rival):
    pk, _, secret = forgot().partition(".")
    for token in (
        f"{rival.owner.pk}.{secret}",
        f"{pk}.{secret[:-1]}",
        f"{pk}.",
        "9" * 40 + f".{secret}",
        f"²{pk}.{secret}",
        "x",
    ):
        body = {"token": token, "password": STRONG}
        assert post("reset-password", **body).status_code == 409
        link = post("check-link", kind="reset", token=token)
        assert link.status_code == 404


def test_a_weak_new_password_leaves_the_link_working(acme):
    token = forgot()
    weak = post("reset-password", token=token, password="short")
    assert weak.status_code == 400
    body = {"token": token, "password": STRONG}
    assert post("reset-password", **body).status_code == 200


def test_forgetting_does_not_reveal_who_has_an_account(acme):
    known = post("forgot-password", email="owner@acme.test")
    unknown = post("forgot-password", email="nobody@acme.test")
    assert known.status_code == unknown.status_code == 202
    assert Email.objects.count() == 2  # The same work for both.
    emails.send_due_emails()
    assert [message.to for message in mail.outbox] == [["owner@acme.test"]]
    assert Email.objects.get(to="nobody@acme.test").status == "skipped"


def test_a_link_that_waited_too_long_is_not_sent(acme):
    post("forgot-password", email="owner@acme.test")
    post("sign-up", email="a@a.test")
    Email.objects.update(created_at=timezone.now() - timedelta(hours=2))
    emails.send_due_emails()
    assert not mail.outbox


# Two requests at once


@pytest.mark.django_db(transaction=True)
def test_a_double_click_makes_one_account():
    token = sign_up()
    codes = at_the_same_moment(
        [lambda: post("register", token=token, **NEW).status_code] * 4
    )
    assert sorted(codes) == [201, 409, 409, 409]
    assert User.objects.count() == Workspace.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_a_reset_link_used_twice_at_once_works_once(acme):
    token = forgot()
    codes = at_the_same_moment(
        [
            lambda n=n: (
                post(
                    "reset-password", token=token, password=f"{STRONG}-{n}"
                ).status_code
            )
            for n in range(4)
        ]
    )
    assert sorted(codes) == [200, 409, 409, 409]
