"""The most important tests in the project:

no business can see or change another's data.
"""

import pytest
from rest_framework.test import APIClient

READS = [
    "overview/",
    "members/",
    "customers/",
    "plans/",
    "subscriptions/",
    "invoices/",
    "invoices/export/",
    "ledger/",
    "ledger/balances/",
    "revenue/",
    "revenue/export/",
]


@pytest.mark.parametrize("path", READS)
def test_other_workspaces_look_like_they_do_not_exist(acme, rival, path):
    assert acme.owner_client.get(acme.url(path)).status_code == 200
    assert acme.owner_client.get(rival.url(path)).status_code == 404
    assert (
        acme.owner_client.get(
            f"/api/workspaces/no-such-place/{path}"
        ).status_code
        == 404
    )


@pytest.mark.parametrize("path", READS)
def test_signed_out_requests_are_refused(acme, path):
    assert APIClient().get(acme.url(path)).status_code == 401


@pytest.mark.parametrize("kind", ["customer", "plan"])
def test_a_rivals_record_cannot_be_reached_through_your_own_workspace(
    acme, rival, kind
):
    target = getattr(rival, kind)
    url = acme.url(f"{kind}s/{target.pk}/")
    assert acme.owner_client.get(url).status_code == 404
    assert (
        acme.owner_client.patch(
            url, {"name": "Taken"}, format="json"
        ).status_code
        == 404
    )
    assert acme.owner_client.post(f"{url}archive/").status_code == 404
    target.refresh_from_db()
    assert target.name != "Taken" and target.archived_at is None


def test_lists_and_members_hold_only_your_own_records(acme, rival):
    for path, expected in [
        ("customers/", str(acme.customer.pk)),
        ("plans/", str(acme.plan.pk)),
    ]:
        assert [
            row["id"]
            for row in acme.owner_client.get(acme.url(path)).json()["results"]
        ] == [expected]
    emails = {
        row["email"]
        for row in acme.owner_client.get(acme.url("members/")).json()[
            "results"
        ]
    }
    assert emails == {
        "owner@acme.test",
        "manager@acme.test",
        "viewer@acme.test",
    }


def test_a_workspace_in_the_request_body_is_ignored(acme, rival):
    body = {
        "name": "Dee",
        "email": "dee@x.test",
        "workspace": str(rival.workspace.pk),
    }
    assert (
        acme.owner_client.post(
            acme.url("customers/"), body, format="json"
        ).status_code
        == 201
    )
    assert rival.workspace.customers.count() == 1


def test_viewers_can_read_but_not_change(acme):
    url = acme.url(f"customers/{acme.customer.pk}/")
    assert acme.viewer_client.get(url).status_code == 200
    assert (
        acme.viewer_client.patch(
            url, {"name": "No"}, format="json"
        ).status_code
        == 403
    )
    assert acme.viewer_client.post(f"{url}archive/").status_code == 403
    new = {"name": "No", "email": "no@x.test"}
    assert (
        acme.viewer_client.post(
            acme.url("customers/"), new, format="json"
        ).status_code
        == 403
    )


def test_managers_can_change(acme):
    url = acme.url(f"customers/{acme.customer.pk}/")
    assert (
        acme.manager_client.patch(
            url, {"name": "Yes"}, format="json"
        ).status_code
        == 200
    )
