import pytest
from rest_framework.test import APIClient

from workspaces import team
from workspaces.models import ApiKey

pytestmark = pytest.mark.django_db


def make(business, can_write=False, name="Robot"):
    body = {"name": name, "can_write": can_write}
    response = business.owner_client.post(
        business.url("api-keys/"), body, format="json"
    )
    assert response.status_code == 201
    return response.json()


def program(key, **options):
    client = APIClient(**options)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {key}")
    return client


def test_the_key_is_shown_once_and_never_stored(acme):
    made = make(acme)
    assert made["key"].startswith("tbk_") and len(made["key"]) > 40
    listed = acme.owner_client.get(acme.url("api-keys/"))
    assert (
        "key" not in listed.json()["results"][0]
        and made["key"] not in listed.content.decode()
    )
    row = ApiKey.objects.values().get()
    assert made["key"] not in str(row) and row["prefix"] == made["key"][:12]
    assert made["key"] not in str(list(acme.workspace.activity.values()))


def test_a_read_key_can_look_but_not_change(acme):
    client = program(make(acme)["key"])
    assert client.get(acme.url("customers/")).json()["count"] == 1
    assert client.get(acme.url("revenue/")).status_code == 200
    assert (
        client.post(
            acme.url("customers/"), {"name": "A", "email": "a@a.test"}
        ).status_code
        == 403
    )


def test_a_write_key_works_without_a_csrf_token_and_is_named_in_the_activity(
    acme,
):
    client = program(
        make(acme, can_write=True)["key"], enforce_csrf_checks=True
    )
    body = {"name": "Ada", "email": "ada@a.test"}
    customer = client.post(acme.url("customers/"), body, format="json")
    assert customer.status_code == 201
    entry = acme.workspace.activity.first()
    assert (entry.actor, entry.actor_name, entry.subject) == (
        None,
        "Robot (API key)",
        "Ada",
    )
    body = {"customer": customer.json()["id"], "plan": str(acme.plan.pk)}
    assert (
        client.post(
            acme.url("subscriptions/"), body, format="json"
        ).status_code
        == 201
    )
    invoice = acme.workspace.invoices.get()
    assert (
        client.post(acme.url(f"invoices/{invoice.pk}/mark-paid/")).status_code
        == 200
    )


def test_a_key_opens_one_workspace(acme, rival):
    client = program(make(acme, can_write=True)["key"])
    assert client.get(rival.url("customers/")).status_code == 404
    assert (
        client.post(
            rival.url("customers/"), {"name": "A", "email": "a@a.test"}
        ).status_code
        == 404
    )


def test_a_key_never_manages_people_or_keys(acme):
    made = make(acme, can_write=True)
    client = program(made["key"])
    member = acme.workspace.memberships.get(role="viewer").pk
    for method, path in [
        ("get", "api-keys/"),
        ("post", "api-keys/"),
        ("post", f"api-keys/{made['id']}/revoke/"),
        ("get", "invitations/"),
        ("post", "invitations/"),
        ("patch", f"members/{member}/"),
        ("delete", f"members/{member}/"),
    ]:
        assert (
            getattr(client, method)(
                acme.url(path), {"role": "owner"}, format="json"
            ).status_code
            == 403
        )
    assert client.get("/api/auth/session/").json()["user"] is None


@pytest.mark.parametrize(
    "header",
    ["Bearer", "Bearer ", "Bearer tbk_wrong", "Bearer a b", "bearer é"],
)
def test_wrong_keys_are_refused(acme, header):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=header)
    assert client.get(acme.url("customers/")).status_code == 401


def test_a_wrong_key_is_refused_even_with_a_valid_session(acme):
    response = acme.owner_client.get(
        acme.url("customers/"), headers={"Authorization": "Bearer tbk_wrong"}
    )
    assert response.status_code == 401


def test_a_revoked_key_stops_at_once(acme):
    made = make(acme)
    client = program(made["key"])
    assert client.get(acme.url("customers/")).status_code == 200
    url = acme.url(f"api-keys/{made['id']}/revoke/")
    assert acme.owner_client.post(url).json()["revoked_at"]
    assert client.get(acme.url("customers/")).status_code == 401
    # Again is harmless.
    assert acme.owner_client.post(url).status_code == 200
    assert (
        acme.workspace.activity.filter(action="api_key.revoked").count() == 1
    )


def test_a_key_stops_when_its_maker_is_switched_off(acme):
    client = program(make(acme)["key"])
    acme.owner.is_active = False
    acme.owner.save()
    assert client.get(acme.url("customers/")).status_code == 401


def test_each_key_has_its_own_limit(acme, monkeypatch):
    monkeypatch.setattr(
        "workspaces.access.ApiKeyRateThrottle.THROTTLE_RATES",
        {"api_key": "3/min"},
    )
    first, second = program(make(acme)["key"]), program(make(acme)["key"])
    codes = [first.get(acme.url("customers/")).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    assert second.get(acme.url("customers/")).status_code == 200
    assert acme.owner_client.get(acme.url("customers/")).status_code == 200


def test_sending_email_with_a_key_counts_towards_both_limits(
    acme, monkeypatch
):
    from billing import services
    from billing.models import Email

    services.start_subscription(
        customer=acme.customer, plan=acme.plan, actor=acme.owner
    )
    invoice = acme.workspace.invoices.get()
    client = program(make(acme, can_write=True)["key"])
    monkeypatch.setattr(
        "rest_framework.throttling.ScopedRateThrottle.THROTTLE_RATES",
        {"send_email": "1/hour"},
    )
    codes = []
    for _ in range(2):
        Email.objects.all().update(status="failed")
        codes.append(
            client.post(acme.url(f"invoices/{invoice.pk}/send/")).status_code
        )
    assert codes == [200, 429]


def test_last_used_is_written_at_most_once_a_minute(
    acme, django_assert_num_queries
):
    client = program(make(acme)["key"])
    client.get(acme.url("customers/"))
    first = ApiKey.objects.get().last_used_at
    client.get(acme.url("customers/"))
    assert first and ApiKey.objects.get().last_used_at == first


def test_there_is_a_limit_on_the_number_of_keys(acme, monkeypatch):
    monkeypatch.setattr(team, "MAX_KEYS", 1)
    make(acme)
    response = acme.owner_client.post(
        acme.url("api-keys/"), {"name": "Two"}, format="json"
    )
    assert response.status_code == 409
