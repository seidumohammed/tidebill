# Tidebill: subscription billing platform

Tidebill (working name) lets a business set up plans, subscribe customers, send invoices and track recurring revenue. Many businesses share one installation, and none can see another's data.

## Stages

All seven stages are built. The site is at [tidebill.onrender.com](https://tidebill.onrender.com). [docs/go-live.md](docs/go-live.md) explains how it was put online.

| Stage | What gets built | Main skill shown |
|---|---|---|
| 1 | Sign-in, workspaces, roles, customers, plans, activity log, React interface, tests, CI | Multi-tenant design, permissions, API design |
| 2 | Subscriptions, trials, renewals, plan changes, cancellation, invoices with fixed line items and gapless numbers | State machines, transactions, row locking, date handling |
| 3 | Celery and Redis: scheduled billing runs, overdue reminders, PDF invoices, email | Background jobs that are safe to run twice |
| 4 | Payments through a provider's test mode, signed webhooks, refunds, double-entry ledger | Idempotency, reconciliation, financial correctness |
| 5 | Revenue dashboard: monthly recurring revenue, churn, revenue by plan, CSV export | SQL aggregation, query tuning, charts |
| 6 | Team invitations, API keys, rate limits, error tracking, deployment, case study | Security and running software in production |
| 7 | From demo to product: sign-up by email link, password reset, settings, closing a business, deleting an account, real email delivery, privacy and terms | Account security, privacy, preventing abuse |

## Rules that hold in every stage

- Money is stored as whole numbers in the smallest unit (pesewas, cents) with a currency beside it. Floats are never used.
- A plan's price, currency and interval cannot be edited. To change a price, archive the plan and create a new one, so past agreements stay true.
- Customers and plans are archived, never deleted. The one exception is an owner closing the whole business.
- No account exists until someone opens the link sent to its email address.
- Every workspace query goes through one base class. A user who is not a member gets "not found", which does not reveal that the workspace exists.
- Paystack is asked directly before any payment or refund is recorded.
- Every movement of money is a balanced ledger entry. Entries are corrected with new ones, never edited.
- Recurring revenue is always worked out from invoices. It is never stored.
- A workspace always has at least one owner.
- Every change writes an activity entry in the same database transaction.

## Next, if people use it

- Business details on invoices: address, tax number, logo and a corrected name
- Online payments into each business's own Paystack account
- An always-on server, and backups kept outside the database service

## Not planned

Spreading yearly payments over twelve months in the ledger, charging saved cards automatically, part-month charges when a plan changes, tax calculation by country, storing card details, and a mobile app.
