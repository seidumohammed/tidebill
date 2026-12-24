"""Invitations and roles.

This includes ways someone might try to get in or stay in.
"""

from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from billing import emails
from billing.models import Email
from workspaces import demo, team
from workspaces.models import ApiKey, Invitation, Membership, Role

from .conftest import PASSWORD
from .test_concurrency import at_the_same_moment

pytestmark = pytest.mark.django_db
NEW = {"name": "Nia", "password": "correct-horse-battery"}


def invite(business, email="nia@new.test", role="viewer", client=None):
    client = client or business.owner_client
    return client.post(
        business.url("invitations/"),
        {"email": email, "role": role},
        format="json",
    )


def path_of(response):
    return f"/api/invitations/{response.json()['link'].rsplit('/', 1)[1]}/"


def member(business, role):
    return business.workspace.memberships.get(role=role)


def test_a_new_person_joins_even_while_registration_is_closed(acme, settings):
    settings.REGISTRATION_OPEN = False
    link = path_of(invite(acme, "Nia@New.test", "manager"))
    client = APIClient()
    assert client.get(link).json() == {
        "workspace": "acme",
        "invited_by": "acme owner",
        "email": "nia@new.test",
        "role": "manager",
        "has_account": False,
    }
    response = client.post(link, NEW, format="json")
    assert response.status_code == 200
    assert [(w["slug"], w["role"]) for w in response.json()["workspaces"]] == [
        (acme.workspace.slug, "manager")
    ]
    assert client.get(acme.url("customers/")).status_code == 200
    assert acme.workspace.activity.first().action == "workspace.joined"


def test_the_email_holds_the_link(acme):
    response = invite(acme)
    assert emails.send_due_emails() == (1, 0)
    [message] = mail.outbox
    assert (
        message.to == ["nia@new.test"]
        and response.json()["link"] in message.body
    )
    assert "acme owner has invited you to acme" in message.body


def test_an_invitation_withdrawn_before_the_email_is_sent_sends_nothing(acme):
    pk = invite(acme).json()["id"]
    assert (
        acme.owner_client.delete(acme.url(f"invitations/{pk}/")).status_code
        == 204
    )
    emails.send_due_emails()
    assert (
        not mail.outbox
        and Email.objects.get(kind="invitation").status == "skipped"
    )


def test_a_link_works_once(acme):
    link = path_of(invite(acme))
    assert APIClient().post(link, NEW, format="json").status_code == 200
    assert APIClient().get(link).status_code == 404
    assert APIClient().post(link, NEW, format="json").status_code == 404


@pytest.mark.parametrize("change", ["expires_at", "revoked_at"])
def test_an_old_or_withdrawn_link_is_refused(acme, change):
    link = path_of(invite(acme))
    Invitation.objects.update(
        **{change: timezone.now() - timedelta(seconds=1)}
    )
    assert APIClient().get(link).status_code == 404
    assert APIClient().post(link, NEW, format="json").status_code == 404
    assert not User.objects.filter(email="nia@new.test").exists()


def test_a_changed_link_is_refused(acme):
    link = path_of(invite(acme))
    number, signature = link.strip("/").rsplit("/", 1)[1].split(".")
    for token in [
        f"{int(number) + 1}.{signature}",
        f"{number}.{signature[:-1]}",
        number,
        "x",
    ]:
        assert APIClient().get(f"/api/invitations/{token}/").status_code == 404


def test_someone_else_cannot_use_the_link_while_signed_in(acme, rival):
    link = path_of(invite(acme))
    response = rival.owner_client.post(link)
    assert (
        response.status_code == 409
        and "nia@new.test" in response.json()["detail"]
    )
    assert acme.workspace.memberships.count() == 3


def test_an_existing_account_must_sign_in_first(acme, rival):
    link = path_of(invite(acme, "owner@rival.test"))
    client = APIClient()
    assert client.get(link).json()["has_account"]
    assert client.post(link, NEW, format="json").status_code == 403
    assert User.objects.get(email="owner@rival.test").check_password(PASSWORD)
    assert rival.owner_client.post(link).status_code == 200
    assert acme.workspace.memberships.filter(
        user=rival.owner, role="viewer"
    ).exists()


def test_a_weak_password_creates_nothing(acme):
    link = path_of(invite(acme))
    for body in [
        {},
        {"name": "Nia"},
        NEW | {"password": "short"},
        NEW | {"password": "nia@new.test"},
    ]:
        assert APIClient().post(link, body, format="json").status_code == 400
    assert (
        Invitation.objects.get().is_open
        and not User.objects.filter(email="nia@new.test").exists()
    )


def test_accepting_needs_a_csrf_token(acme):
    link = path_of(invite(acme))
    assert (
        APIClient(enforce_csrf_checks=True)
        .post(link, NEW, format="json")
        .status_code
        == 403
    )


def test_invitations_that_make_no_sense(acme, settings):
    assert invite(acme, "manager@acme.test").status_code == 409
    assert invite(acme).status_code == 201
    assert invite(acme).status_code == 409
    Invitation.objects.update(expires_at=timezone.now())
    assert invite(acme).status_code == 201  # The first one ran out.
    assert invite(acme, "not-an-email").status_code == 400
    assert invite(acme, "x@y.test", "admin").status_code == 400


def test_the_demo_account_cannot_be_given_a_second_workspace(
    acme, settings, monkeypatch
):
    """If it could, any owner would be able to close the public demo."""
    settings.DEMO_ENABLED = True
    monkeypatch.setattr(demo, "DAYS", 20)
    demo.build_demo()
    assert invite(acme, demo.VISITOR_EMAIL).status_code == 409
    old = Invitation.objects.create(
        workspace=acme.workspace,
        email=demo.VISITOR_EMAIL,
        role="viewer",
        expires_at=timezone.now() + timedelta(days=1),
    )
    client = APIClient()
    client.post("/api/auth/demo/")
    assert (
        client.post(
            f"/api/invitations/{team._signer.sign(str(old.pk))}/"
        ).status_code
        == 409
    )
    assert demo.demo_visitor()


def test_invitations_are_rate_limited(acme):
    codes = [invite(acme, f"p{n}@new.test").status_code for n in range(21)]
    assert codes == [201] * 20 + [429]


@pytest.mark.parametrize("role", ["manager", "viewer"])
def test_only_owners_manage_the_team(acme, role):
    client = getattr(acme, f"{role}_client")
    invitation, target = invite(acme).json()["id"], member(acme, "viewer").pk
    key = team.create_api_key(
        acme.workspace, name="k", can_write=False, actor=acme.owner
    )[0].pk
    attempts = [
        ("get", "invitations/"),
        ("post", "invitations/"),
        ("delete", f"invitations/{invitation}/"),
        ("patch", f"members/{target}/"),
        ("delete", f"members/{target}/"),
        ("get", "api-keys/"),
        ("post", "api-keys/"),
        ("post", f"api-keys/{key}/revoke/"),
    ]
    for method, path in attempts:
        assert (
            getattr(client, method)(
                acme.url(path), {"role": "owner"}, format="json"
            ).status_code
            == 403
        )
    assert client.get(acme.url("members/")).status_code == 200


def test_a_rivals_team_is_out_of_reach(acme, rival):
    invitation = invite(rival).json()["id"]
    key = team.create_api_key(
        rival.workspace, name="k", can_write=False, actor=rival.owner
    )[0].pk
    for method, path in [
        ("patch", f"members/{member(rival, 'viewer').pk}/"),
        ("delete", f"members/{member(rival, 'viewer').pk}/"),
        ("delete", f"invitations/{invitation}/"),
        ("post", f"api-keys/{key}/revoke/"),
    ]:
        call = getattr(acme.owner_client, method)
        assert (
            call(acme.url(path), {"role": "owner"}, format="json").status_code
            == 404
        )
        assert (
            call(rival.url(path), {"role": "owner"}, format="json").status_code
            == 404
        )


def test_changing_and_removing_a_member(acme):
    pk = member(acme, "viewer").pk
    url = acme.url(f"members/{pk}/")
    assert (
        acme.owner_client.patch(
            url, {"role": "manager"}, format="json"
        ).json()["role"]
        == "manager"
    )
    assert (
        acme.viewer_client.post(
            acme.url("customers/"), {}, format="json"
        ).status_code
        == 400
    )
    assert acme.owner_client.delete(url).status_code == 204
    assert (
        acme.viewer_client.get(acme.url("customers/")).status_code == 404
    )  # At once, while signed in.


def test_the_last_owner_stays(acme):
    url = acme.url(f"members/{member(acme, 'owner').pk}/")
    assert (
        acme.owner_client.patch(
            url, {"role": "viewer"}, format="json"
        ).status_code
        == 409
    )
    assert acme.owner_client.delete(url).status_code == 409
    assert acme.workspace.memberships.filter(role="owner").count() == 1


@pytest.mark.parametrize("how", ["demoted", "removed"])
def test_losing_ownership_closes_every_way_back(acme, how):
    second = member(acme, "manager")
    team.change_role(second, Role.OWNER, actor=acme.owner)
    url = acme.url(f"members/{second.pk}/")
    link = path_of(
        invite(
            acme,
            "second-address@new.test",
            "owner",
            client=acme.manager_client,
        )
    )
    _, key = team.create_api_key(
        acme.workspace, name="mine", can_write=True, actor=second.user
    )
    _, others = team.create_api_key(
        acme.workspace, name="hers", can_write=True, actor=acme.owner
    )
    if how == "removed":
        assert acme.owner_client.delete(url).status_code == 204
    else:
        assert (
            acme.owner_client.patch(
                url, {"role": "viewer"}, format="json"
            ).status_code
            == 200
        )
    assert APIClient().post(link, NEW, format="json").status_code == 404
    get = APIClient().get
    assert (
        get(
            acme.url("customers/"), headers={"Authorization": f"Bearer {key}"}
        ).status_code
        == 401
    )
    assert (
        get(
            acme.url("customers/"),
            headers={"Authorization": f"Bearer {others}"},
        ).status_code
        == 200
    )


def test_a_former_owner_cannot_finish_what_they_started(acme):
    """The permission check passed just before they were removed."""
    Membership.objects.filter(user=acme.owner).update(role="viewer")
    for attempt in [
        lambda: team.invite(
            acme.workspace, email="a@a.test", role="owner", actor=acme.owner
        ),
        lambda: team.create_api_key(
            acme.workspace, name="k", can_write=True, actor=acme.owner
        ),
        lambda: team.change_role(
            member(acme, "manager"), "owner", actor=acme.owner
        ),
    ]:
        with pytest.raises(team.TeamError):
            attempt()


@pytest.mark.django_db(transaction=True)
def test_two_owners_removing_each_other_leave_one(acme):
    second = member(acme, "manager")
    team.change_role(second, Role.OWNER, actor=acme.owner)
    first = acme.workspace.memberships.get(user=acme.owner)
    at_the_same_moment(
        [
            lambda: team.remove_member(second, actor=acme.owner),
            lambda: team.remove_member(first, actor=second.user),
        ]
    )
    assert acme.workspace.memberships.filter(role="owner").count() == 1


@pytest.mark.django_db(transaction=True)
def test_one_link_opened_twice_makes_one_member(acme):
    invite(acme)
    invitation = Invitation.objects.get()
    at_the_same_moment([lambda: team.accept_invitation(invitation, **NEW)] * 2)
    assert User.objects.filter(email="nia@new.test").count() == 1
    assert acme.workspace.memberships.count() == 4
    assert not ApiKey.objects.exists()
