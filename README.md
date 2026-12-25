# Tidebill

A subscription billing platform for small software businesses. Each business gets its own workspace to manage customers, plans, subscriptions and invoices, emails customers for it, takes payments through Paystack's test mode and reports recurring revenue.

**Live demo: [tidebill.onrender.com](https://tidebill.onrender.com)**. Choose **Explore the demo** to look around without an account. The data is made up and nothing can be changed. If nobody has visited recently, the first page takes about a minute to load.

The [case study](docs/case-study.md) explains the hardest problems and what I would do next. [PLAN.md](PLAN.md) lists the rules every part follows.

**Built with:** Django 6.1, Django REST Framework, PostgreSQL 16, Celery, Redis, React 19, TypeScript, TanStack Query.

## What it does

- Registration and sign-in with secure session cookies, CSRF protection and rate limits
- Separate workspaces, with owner, manager and viewer roles
- Customers: add, edit, search, page through, archive and restore
- Plans with fixed prices, six currencies, monthly or yearly billing, and free trials
- Subscriptions: free trials, renewals, plan changes, and cancelling today or at the end of the period
- Invoices with gapless numbers for each business, which can be marked paid or voided but never edited
- Scheduled jobs for renewals, reminders and email, safe to run twice or in two places at once
- PDF invoices, emailed when issued, with reminders 1, 7 and 14 days after the due date
- Failed emails are tried again with longer waits, and each invoice shows what was sent
- A payment page for each invoice that customers open from a private link, without an account
- Full and part refunds, protected against double clicks and lost connections
- Signed webhooks, and a job that asks Paystack about anything that is still unfinished
- A double-entry ledger, with a command that compares it with the invoices
- A revenue page: monthly recurring revenue, why it moved, customers lost and revenue by plan
- CSV downloads for invoices and revenue, safe to open in a spreadsheet
- Team invitations by email, role changes and removal, with at least one owner always left
- API keys for other programs, read only or able to change things, each with its own request limit
- Crash reports to Sentry, without personal data (optional)
- A log of who changed what
- A one-click demo that can look at everything and change nothing
- API documentation generated from the code, at `/api/docs/`

## Design decisions

| Decision | Reason |
|---|---|
| Money is stored as whole numbers in the smallest unit | Floats cannot hold most decimal prices exactly |
| A plan's price cannot be edited | Existing customers agreed to the old price |
| Records are archived, not deleted | Billing history must stay complete |
| One mixin controls all workspace access | A new page cannot forget the check if it uses the mixin |
| Rules are also database constraints | Two requests at the same moment can both pass a check in Python |
| Invoice numbers come from a locked counter | A database sequence leaves gaps when a transaction fails |
| Invoices copy the customer and plan details | Renaming a customer must not change an old invoice |
| Plan changes wait for the next renewal, except during a trial | No part-month charges or credits to explain |
| Billing returns to its original day after a short month | 31 January, 28 February, then 31 March again |
| Emails are saved with the invoice and sent later by a job | A crash or a mail failure cannot lose one, or send one for an invoice that was undone |
| Jobs look in the database for work, instead of being told what to do | An extra run does nothing, and a missed run is caught up |
| PDFs are made on request | Invoice details never change, so there is nothing to store |
| A webhook or a returning browser only triggers a question to Paystack | Paystack's own answer is saved, so a forged, late, repeated or missing message does no harm |
| A refund is saved before it is sent, with a fixed reference | If the answer is lost, trying again finds the first refund instead of making a second |
| A second payment is recorded as owed to the customer | The money is real, so hiding or refusing it would make the books wrong |
| The database refuses unbalanced, changed or deleted ledger entries | The rule holds even for someone working directly in the database |
| The app does not start with a live Paystack key | This is a demonstration and must never take real money |
| Revenue is worked out from invoices, not stored | There is no second set of figures to drift away from the first |
| Late payments and voided invoices do not change recurring revenue | It measures what customers agreed to pay, and cash is shown separately |
| Only a fingerprint of an API key is stored | A leaked database does not give anyone a working key |
| Removing an owner ends the keys and invitations they made | Otherwise a removed person keeps a way back in |
| API keys can never manage the team or other keys | A stolen key cannot give itself more access |
| Django serves the built interface | One address, so cookies stay simple and there is one thing to deploy |
| Session cookies, not tokens in browser storage | Scripts on the page cannot read the session cookie |
| TypeScript types are generated from the API | A changed field breaks the build, not the live page |

## Run it locally

You need Python 3.12 or later, Node.js 22 and PostgreSQL 16. The script starts a private database on port 5441 and does not touch other databases.

```
python scripts/dev_db.py start

cd server
python -m venv ../.venv
../.venv/Scripts/activate          (on macOS or Linux: source ../.venv/bin/activate)
pip install -r requirements-dev.txt
copy .env.example .env             (on macOS or Linux: cp .env.example .env)
python manage.py migrate
python manage.py seed_demo
python manage.py runserver 8030
```

To run every scheduled job once, without Redis, use `python manage.py run_billing`. Billing days follow UTC. Emails are printed in the terminal, and the demo workspace never sends any.

To run the jobs on a schedule, set `REDIS_URL` in `.env` and start a worker and the scheduler, each in its own terminal in `server`:

```
celery -A config worker --loglevel INFO          (on Windows, add: --pool solo)
celery -A config beat --schedule ../.beat
```

Without Redis on your computer, `python scripts/dev_redis.py` starts a stand-in for development on port 6390.

To send real email, set `EMAIL_URL`, for example `smtp+tls://user:password@mail.example.com:587`, and `DEFAULT_FROM_EMAIL`.

To try payments without a Paystack account, uncomment the two `PAYSTACK` lines in `.env`, restart the API and run `python scripts/fake_paystack.py` in another terminal. It shows a stand-in payment page and sends signed webhooks. `run_billing` or a worker processes them. Demo invoices cannot be paid, so register your own account and use a GHS, KES, NGN or USD plan.

To use Paystack's own test mode, set `PAYSTACK_SECRET_KEY` to a test key and leave out `PAYSTACK_URL`. Which currencies work depends on the country of the Paystack account.

In a second terminal:

```
cd web
npm ci
npm run dev
```

Open http://localhost:5670. Local demo accounts, both with the password `tidebill-demo-2026`:

- `owner@example.com` can change everything
- `viewer@example.com` can only look

All demo people and companies are made up.

## Use the API

An owner can create a key on the **API keys** page. It is shown once.

```
curl -H "Authorization: Bearer YOUR_KEY" http://localhost:5670/api/workspaces/YOUR_WORKSPACE/customers/
```

Every endpoint is described at `/api/docs/`. A missing or wrong key gets 401, a key without permission gets 403, and more than 120 requests a minute gets 429.

## Put it online

`Dockerfile` builds one image that serves both the API and the interface. `render.yaml` sets it up on Render, and [docs/go-live.md](docs/go-live.md) has the steps. On a live server the demo accounts have no password, and registration and the admin site are off unless switched on.

To try the live settings locally, run `npm run build` in `web`, then `python scripts/live_check.py`, and open http://localhost:8040.

## Checks

Python follows PEP 8: 79 characters for code and 72 for comments and docstrings, both checked by Ruff.

```
cd server
pytest
ruff check . ../scripts
ruff format --check . ../scripts
python manage.py spectacular --file openapi.yaml --validate
python manage.py check_ledger

cd ../web
npm run types
npm test
npm run build
```
