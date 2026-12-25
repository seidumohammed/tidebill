# Tidebill

A subscription billing platform for small software businesses. Each business gets its own workspace to manage customers, plans, subscriptions and invoices, emails customers, records payments and reports recurring revenue.

**Live: [tidebill.onrender.com](https://tidebill.onrender.com)**. If nobody has visited recently, the first page takes about a minute to load.

The [case study](docs/case-study.md) explains the hardest problems and what I would do next. [PLAN.md](PLAN.md) lists the rules every part follows.

**Built with:** Django 6.1, Django REST Framework, PostgreSQL 16, Celery, Redis, React 19, TypeScript, TanStack Query.

## What it does

- Sign-up through a link sent to your email address, password reset, and secure session cookies
- A settings page to change your name or password, close a business, or delete your account
- Limits on sign-in attempts and on how much email one business can send
- Separate workspaces, with owner, manager and viewer roles
- Customers: add, edit, search, page through, archive and restore
- Plans with fixed prices, six currencies, monthly or yearly billing, and free trials
- Subscriptions: free trials, renewals, plan changes, and cancelling today or at the end of the period
- Invoices with gapless numbers for each business, which can be marked paid or voided but never edited
- Scheduled jobs for renewals, reminders and email, safe to run twice or in two places at once
- PDF invoices, emailed when issued, with reminders 1, 7 and 14 days after the due date
- Failed emails are tried again with longer waits, and each invoice shows what was sent
- In development only: a payment page for each invoice, through Paystack's test mode
- Full and part refunds, protected against double clicks and lost connections
- Signed webhooks, and a job that asks Paystack about anything that is still unfinished
- A double-entry ledger, with a command that compares it with the invoices
- A revenue page: monthly recurring revenue, why it moved, customers lost and revenue by plan
- CSV downloads for invoices and revenue, safe to open in a spreadsheet
- Team invitations by email, role changes and removal, with at least one owner always left
- API keys for other programs, read only or able to change things, each with its own request limit
- Crash reports to Sentry, without personal data (optional)
- A log of who changed what
- API documentation generated from the code, at `/api/docs/`

## Design decisions

| Decision | Reason |
|---|---|
| Money is stored as whole numbers in the smallest unit | Floats cannot hold most decimal prices exactly |
| A plan's price cannot be edited | Existing customers agreed to the old price |
| Records are archived, not deleted, until the owner closes the business | Billing history must stay complete, but it belongs to the business |
| An account is made only after its email link is opened | Nobody can hold an account in someone else's name |
| Sign-up and password reset never say whether an account exists | Otherwise anyone could find out who uses Tidebill |
| The secret in an account link comes after `#` | Browsers do not send that part, so it stays out of server logs |
| Owners cannot see the invitation links they send | With one they could make an account in someone else's name |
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
| The live site takes no online payments, and the app refuses a live Paystack key | Every business's money would arrive in one Paystack account |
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
python manage.py runserver 8030
```

To run every scheduled job once, without Redis, use `python manage.py run_billing`. Billing days follow UTC. The API also runs the jobs every hour and sends each email as soon as it is saved. In development, emails are printed in its terminal.

To run the jobs on a schedule, set `REDIS_URL` in `.env` and start a worker and the scheduler, each in its own terminal in `server`:

```
celery -A config worker --loglevel INFO          (on Windows, add: --pool solo)
celery -A config beat --schedule ../.beat
```

Without Redis on your computer, `python scripts/dev_redis.py` starts a stand-in for development on port 6390.

To send real email, set `DEFAULT_FROM_EMAIL` and either `BREVO_API_KEY` or `EMAIL_URL`, for example `smtp+tls://user:password@mail.example.com:587`.

To try payments without a Paystack account, uncomment the two `PAYSTACK` lines in `.env`, restart the API and run `python scripts/fake_paystack.py` in another terminal. It shows a stand-in payment page and sends signed webhooks. `run_billing` or a worker processes them. Use a GHS, KES, NGN or USD plan.

To use Paystack's own test mode, set `PAYSTACK_SECRET_KEY` to a test key and leave out `PAYSTACK_URL`. Which currencies work depends on the country of the Paystack account.

In a second terminal:

```
cd web
npm ci
npm run dev
```

Open http://localhost:5670 and create an account with any address. The link to finish is printed in the API's terminal, where long lines are wrapped with `=`.

## Use the API

An owner can create a key on the **API keys** page. It is shown once.

```
curl -H "Authorization: Bearer YOUR_KEY" http://localhost:5670/api/workspaces/YOUR_WORKSPACE/customers/
```

Every endpoint is described at `/api/docs/`. A missing or wrong key gets 401, a key without permission gets 403, and more than 120 requests a minute gets 429.

## Put it online

`Dockerfile` builds one image that serves both the API and the interface. `render.yaml` sets it up on Render, and [docs/go-live.md](docs/go-live.md) has the steps. On a live server, registration stays closed until email and a contact address are set up, and the admin site is off.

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
