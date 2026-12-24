import pytest
from rest_framework.test import APIClient

from accounts.models import User
from workspaces.models import Workspace

from .conftest import PASSWORD

pytestmark = pytest.mark.django_db
NEW = {
    "name": "Efua",
    "email": "Efua@New.test",
    "password": "correct-horse-battery",
    "workspace_name": "New Co",
}


def test_register_creates_user_workspace_and_session():
    client = APIClient()
    response = client.post("/api/auth/register/", NEW, format="json")
    assert response.status_code == 201
    assert response.json()["user"]["email"] == "efua@new.test"
    assert response.json()["workspaces"][0]["role"] == "owner"
    assert client.get("/api/auth/session/").json()["user"]["name"] == "Efua"


@pytest.mark.parametrize(
    "change",
    [
        {"password": "short"},
        {"password": "password1234567"[:12]},
        {"email": "x"},
    ],
)
def test_register_rejects_bad_details_and_saves_nothing(change):
    response = APIClient().post(
        "/api/auth/register/", NEW | change, format="json"
    )
    assert response.status_code == 400
    assert not User.objects.exists() and not Workspace.objects.exists()


def test_register_rejects_an_email_in_use_whatever_the_case(acme):
    response = APIClient().post(
        "/api/auth/register/",
        NEW | {"email": "OWNER@acme.test"},
        format="json",
    )
    assert response.status_code == 400 and "email" in response.json()


def test_sign_in_and_out(acme):
    client = APIClient()
    body = {"email": "Owner@acme.test", "password": PASSWORD}
    assert (
        client.post("/api/auth/sign-in/", body, format="json").status_code
        == 200
    )
    assert client.post("/api/auth/sign-out/").status_code == 204
    assert client.get("/api/auth/session/").json()["user"] is None


def test_sign_in_gives_the_same_answer_for_unknown_email_and_wrong_password(
    acme,
):
    answers = [
        APIClient()
        .post(
            "/api/auth/sign-in/",
            {"email": email, "password": "wrong"},
            format="json",
        )
        .json()
        for email in ("owner@acme.test", "nobody@acme.test")
    ]
    assert answers[0] == answers[1]


def test_sign_in_is_rate_limited(acme):
    body = {"email": "owner@acme.test", "password": "wrong"}
    codes = [
        APIClient().post("/api/auth/sign-in/", body, format="json").status_code
        for _ in range(11)
    ]
    assert codes == [400] * 10 + [429]


def test_sign_in_and_changes_need_a_csrf_token(acme):
    client = APIClient(enforce_csrf_checks=True)
    body = {"email": "owner@acme.test", "password": PASSWORD}
    assert (
        client.post("/api/auth/sign-in/", body, format="json").status_code
        == 403
    )
    client.get("/api/auth/session/")
    token = client.cookies["csrftoken"].value
    assert (
        client.post(
            "/api/auth/sign-in/", body, format="json", HTTP_X_CSRFTOKEN=token
        ).status_code
        == 200
    )
    new = {"name": "A", "email": "a@a.test"}
    assert (
        client.post(acme.url("customers/"), new, format="json").status_code
        == 403
    )
    token = client.cookies["csrftoken"].value
    response = client.post(
        acme.url("customers/"), new, format="json", HTTP_X_CSRFTOKEN=token
    )
    assert response.status_code == 201
