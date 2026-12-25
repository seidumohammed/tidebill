"""Changing an account, closing a business, and deleting a person."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from billing import emails
from billing.models import Customer, Email, Invoice, LedgerEntry
from billing.services import mark_invoice_paid, start_subscription
from workspaces import team
from workspaces.closing import close_workspace, delete_account
from workspaces.models import (
    Activity,
    ApiKey,
    Invitation,
    Membership,
    Role,
    Workspace,
)
from workspaces.services import create_workspace

from .conftest import PASSWORD
from .test_accounts import STRONG, post
from .test_concurrency import at_the_same_moment

pytestmark = pytest.mark.django_db
User = get_user_model()


def bill(business):
    invoice = start_subscription(
        customer=business.customer, plan=business.plan, actor=business.owner
    ).invoices.get()
    mark_invoice_paid(invoice, actor=business.owner)
    return invoice


def close(business, client=None, **change):
    body = {"name": business.workspace.name, "current_password": PASSWORD}
    return (client or business.owner_client).post(
        business.url("close/"), body | change, format="json"
    )


# The account page


def test_people_change_their_own_name(acme):
    response = acme.viewer_client.patch(
        "/api/auth/profile/", {"name": "Vi"}, format="json"
    )
    assert response.json()["user"]["name"] == "Vi"
    acme.owner.refresh_from_db()
    assert acme.owner.name == "acme owner"


def test_changing_a_password_signs_out_everywhere_else(acme):
    elsewhere = APIClient()
    elsewhere.force_login(acme.owner)
    body = {"current_password": PASSWORD, "password": STRONG}
    here = acme.owner_client
    assert post("change-password", here, **body).status_code == 204
    assert here.get(acme.url("customers/")).status_code == 200
    assert elsewhere.get(acme.url("customers/")).status_code == 401


def test_a_password_change_needs_the_old_one_and_a_strong_new_one(acme):
    for body in (
        {"current_password": "wrong", "password": STRONG},
        {"current_password": PASSWORD, "password": "short"},
        {"password": STRONG},
    ):
        response = post("change-password", acme.owner_client, **body)
        assert response.status_code == 400
    acme.owner.refresh_from_db()
    assert acme.owner.check_password(PASSWORD)


def test_guessing_the_password_on_an_open_screen_is_limited(acme):
    codes = [
        post(
            "delete-account", acme.viewer_client, current_password="wrong"
        ).status_code
        for _ in range(11)
    ]
    assert codes == [400] * 10 + [429]


@pytest.mark.parametrize(
    "path", ["change-password", "delete-account", "workspaces"]
)
def test_account_changes_need_a_signed_in_person(path):
    assert post(path).status_code in (401, 403)


def test_a_person_can_own_five_businesses(acme):
    codes = [
        post("workspaces", acme.owner_client, name=f"B{n}").status_code
        for n in range(5)
    ]
    assert codes == [201] * 4 + [409]


# Closing a business


def test_closing_deletes_everything_and_nothing_of_anyone_else(acme, rival):
    bill(acme)
    kept = bill(rival)
    team.invite(
        acme.workspace, email="x@x.test", role="viewer", actor=acme.owner
    )
    team.create_api_key(
        acme.workspace, name="k", can_write=True, actor=acme.owner
    )
    response = close(acme)
    assert response.status_code == 200
    assert response.json()["workspaces"] == []
    assert list(Workspace.objects.all()) == [rival.workspace]
    assert list(Invoice.objects.all()) == [kept]
    assert {e.workspace_id for e in LedgerEntry.objects.all()} == {
        rival.workspace.pk
    }
    assert Customer.objects.count() == 1 and not ApiKey.objects.exists()
    assert not Invitation.objects.exists()
    assert User.objects.filter(pk=acme.owner.pk).exists()


@pytest.mark.parametrize(
    "change", [{"name": "Acme"}, {"name": ""}, {"current_password": "wrong"}]
)
def test_closing_needs_the_name_and_the_password(acme, change):
    assert close(acme, **change).status_code == 400
    assert Workspace.objects.exists()


def test_only_an_owner_of_that_business_can_close_it(acme, rival):
    assert close(acme, acme.manager_client).status_code == 403
    assert close(acme, acme.viewer_client).status_code == 403
    assert close(acme, rival.owner_client).status_code == 404
    _, key = team.create_api_key(
        acme.workspace, name="k", can_write=True, actor=acme.owner
    )
    program = APIClient(HTTP_AUTHORIZATION=f"Bearer {key}")
    assert close(acme, program).status_code in (401, 403)
    assert Workspace.objects.count() == 2


def test_the_ledger_is_locked_again_after_closing(acme, rival):
    from django.db import DatabaseError, transaction

    bill(acme)
    bill(rival)
    with transaction.atomic():
        close_workspace(acme.workspace, actor=acme.owner)
        with pytest.raises(DatabaseError), transaction.atomic():
            LedgerEntry.objects.all().delete()


# Deleting a person


def test_the_only_owner_must_settle_the_business_first(acme):
    body = {"current_password": PASSWORD}
    response = post("delete-account", acme.owner_client, **body)
    assert response.status_code == 409
    assert "acme" in response.json()["detail"]
    assert close(acme).status_code == 200
    response = post("delete-account", acme.owner_client, **body)
    assert response.status_code == 204
    assert not User.objects.filter(pk=acme.owner.pk).exists()


def test_deleting_an_account_leaves_no_trace_of_the_person(acme, rival):
    """The records stay, without the name or the address."""
    nia = User.objects.create_user("nia@new.test", PASSWORD, name="Nia Q")
    invitation = team.invite(
        acme.workspace, email=nia.email, role="viewer", actor=acme.owner
    )
    team.accept_invitation(invitation, user=nia)
    member = acme.workspace.memberships.get(user=nia)
    team.change_role(member, Role.OWNER, actor=acme.owner)
    _, key = team.create_api_key(
        acme.workspace, name="k", can_write=True, actor=nia
    )
    team.invite(acme.workspace, email="pal@new.test", role="owner", actor=nia)
    # Somebody whose address only ends the same way.
    team.invite(
        rival.workspace,
        email="agania@new.test",
        role="viewer",
        actor=rival.owner,
    )
    emails.queue_account_email(Email.Kind.RESET, to=nia.email)

    client = APIClient()
    client.force_login(nia)
    body = {"current_password": PASSWORD}
    assert post("delete-account", client, **body).status_code == 204
    assert client.get("/api/auth/session/").json()["user"] is None

    text = str(
        [
            list(model.objects.values())
            for model in (Activity, Invitation, ApiKey, Email, User)
        ]
    )
    assert "Nia Q" not in text and "'nia@new.test" not in text
    assert "agania@new.test" in text and "acme owner" in text
    program = APIClient(HTTP_AUTHORIZATION=f"Bearer {key}")
    assert program.get(acme.url("customers/")).status_code == 401
    assert not Invitation.objects.get(email="pal@new.test").is_open


@pytest.mark.django_db(transaction=True)
def test_two_owners_leaving_at_once_do_not_leave_it_ownerless(acme):
    second = User.objects.create_user("two@acme.test", PASSWORD, name="Two")
    Membership.objects.create(
        workspace=acme.workspace, user=second, role=Role.OWNER
    )
    results = at_the_same_moment(
        [lambda: delete_account(acme.owner), lambda: delete_account(second)]
    )
    assert sum(isinstance(r, team.TeamError) for r in results) == 1
    assert acme.workspace.memberships.filter(role=Role.OWNER).count() == 1


@pytest.mark.django_db(transaction=True)
def test_the_limit_on_businesses_holds_for_requests_at_once(acme):
    for n in range(3):
        create_workspace(name=f"B{n}", owner=acme.owner)

    def ask():
        client = APIClient()
        client.force_login(acme.owner)
        return post("workspaces", client, name="More").status_code

    assert sorted(at_the_same_moment([ask] * 4)) == [201, 409, 409, 409]
