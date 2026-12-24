"""Recurring revenue, worked out from the invoices.

Monthly recurring revenue (MRR) is what customers have agreed to pay for
a normal month. A yearly price counts as one twelfth. It is not the same
as money received: late payments, voided invoices and refunds do not
change it, and customers in a free trial are not in it yet.

Each month is measured at two moments, the evening before it starts and
its last evening (or today). Every customer is then new, returning,
paying more, paying less, lost or unchanged, so the opening figure plus
the movements always equals the closing figure. Someone who joins and
leaves within one month is not seen.
"""

from datetime import date

from django.db import connection
from django.db.models import F, Sum
from django.db.models.functions import TruncMonth

from .models import Account, LedgerEntry, LedgerPosting

# An invoice's price holds until the next invoice for that subscription,
# or until the subscription ends. Amounts are rounded for each invoice
# first, so every total below adds up exactly.
SPANS = """
WITH spans AS (
    SELECT i.customer_id, i.plan_id, i.currency,
        i.period_start AS starts,
        COALESCE(
            LEAD(i.period_start) OVER (
                PARTITION BY i.subscription_id ORDER BY i.period_start
            ),
            s.ended_on
        ) AS ends,
        MIN(i.period_start) OVER (
            PARTITION BY i.customer_id, i.currency
        ) AS first_started,
        CASE p.interval
            WHEN 'year' THEN ROUND(i.total_minor / 12.0)
            ELSE i.total_minor
        END::bigint AS monthly
    FROM billing_invoice i
    JOIN billing_subscription s ON s.id = i.subscription_id
    JOIN billing_plan p ON p.id = i.plan_id
    WHERE i.workspace_id = %(workspace)s
)
"""
MONTHS = """
, months AS (
    SELECT m::date AS month,
        (m - interval '1 day')::date AS opening,
        LEAST(
            (m + interval '1 month' - interval '1 day')::date,
            %(today)s::date
        ) AS closing
    FROM generate_series(
        %(first)s::timestamp, %(today)s::timestamp, interval '1 month'
    ) AS m
), customers AS (
    SELECT m.month, s.currency, s.customer_id,
        MIN(s.first_started) > m.opening AS is_first,
        COALESCE(SUM(s.monthly) FILTER (
            WHERE s.starts <= m.opening
            AND (s.ends IS NULL OR s.ends > m.opening)
        ), 0) AS before,
        COALESCE(SUM(s.monthly) FILTER (
            WHERE s.starts <= m.closing
            AND (s.ends IS NULL OR s.ends > m.closing)
        ), 0) AS after
    FROM months m
    JOIN spans s ON s.starts <= m.closing
        AND (s.ends IS NULL OR s.ends > m.opening)
    GROUP BY m.month, m.opening, s.currency, s.customer_id
)
SELECT month, currency,
    SUM(before)::bigint AS opening_minor,
    COALESCE(SUM(after) FILTER (
        WHERE before = 0 AND is_first
    ), 0)::bigint AS new_minor,
    COALESCE(SUM(after) FILTER (
        WHERE before = 0 AND NOT is_first
    ), 0)::bigint AS returning_minor,
    COALESCE(SUM(after - before) FILTER (
        WHERE before > 0 AND after > before
    ), 0)::bigint AS increased_minor,
    COALESCE(SUM(after - before) FILTER (
        WHERE after > 0 AND after < before
    ), 0)::bigint AS decreased_minor,
    COALESCE(SUM(-before) FILTER (
        WHERE after = 0
    ), 0)::bigint AS lost_minor,
    SUM(after)::bigint AS closing_minor,
    COUNT(*) FILTER (WHERE before > 0) AS customers_opening,
    COUNT(*) FILTER (WHERE before = 0 AND after > 0) AS customers_gained,
    COUNT(*) FILTER (WHERE before > 0 AND after = 0) AS customers_lost,
    COUNT(*) FILTER (WHERE after > 0) AS customers_closing
FROM customers
GROUP BY month, currency
"""
PLANS = """
SELECT s.currency, p.name AS plan,
    COUNT(DISTINCT s.customer_id) AS customers,
    SUM(s.monthly)::bigint AS monthly_minor
FROM spans s
JOIN billing_plan p ON p.id = s.plan_id
WHERE s.starts <= %(today)s AND (s.ends IS NULL OR s.ends > %(today)s)
GROUP BY s.currency, p.id, p.name
ORDER BY s.currency, monthly_minor DESC, p.name
"""
AMOUNTS = [
    "opening",
    "new",
    "returning",
    "increased",
    "decreased",
    "lost",
    "closing",
]
COUNTS = [
    "customers_opening",
    "customers_gained",
    "customers_lost",
    "customers_closing",
]


def _rows(sql, **params):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        names = [column.name for column in cursor.description]
        return [
            dict(zip(names, row, strict=True)) for row in cursor.fetchall()
        ]


def _received(workspace, first):
    """Return money received less money sent back, by month.

    The figures come from the ledger.
    """
    rows = (
        LedgerPosting.objects.filter(
            entry__workspace=workspace,
            entry__entry_date__gte=first,
            entry__kind__in=[
                LedgerEntry.Kind.PAYMENT_RECEIVED,
                LedgerEntry.Kind.PAYMENT_REFUNDED,
            ],
            account__in=[Account.PAYSTACK, Account.OUTSIDE, Account.FEES],
        )
        .order_by()
        .values(
            currency=F("entry__currency"),
            month=TruncMonth("entry__entry_date"),
        )
        .annotate(total=Sum("amount_minor"))
    )
    return {(row["currency"], row["month"]): row["total"] for row in rows}


def report(workspace, *, months, today):
    """One section for each currency.

    Currencies are never added together.
    """
    last = today.year * 12 + today.month - 1
    names = [
        date(index // 12, index % 12 + 1, 1)
        for index in range(last - months + 1, last + 1)
    ]
    rows = _rows(
        SPANS + MONTHS, workspace=workspace.pk, first=names[0], today=today
    )
    received = _received(workspace, names[0])
    plans = _rows(SPANS + PLANS, workspace=workspace.pk, today=today)
    found = {(row["currency"], row["month"]): row for row in rows}
    currencies = sorted({currency for currency, _ in [*found, *received]})
    return {
        "as_of": today,
        "currencies": [
            {
                "currency": currency,
                "months": [
                    _month(
                        name,
                        found.get((currency, name)),
                        received.get((currency, name), 0),
                    )
                    for name in names
                ],
                "plans": [
                    plan for plan in plans if plan["currency"] == currency
                ],
            }
            for currency in currencies
        ],
    }


def _month(name, row, received):
    row = row or dict.fromkeys(
        [f"{amount}_minor" for amount in AMOUNTS] + COUNTS, 0
    )
    opening = row["customers_opening"]
    return row | {
        "month": name,
        "received_minor": received,
        # Nobody could leave a month that began with no customers, so it
        # has no rate.
        "lost_percent": (
            round(100 * row["customers_lost"] / opening, 1)
            if opening
            else None
        ),
    }
