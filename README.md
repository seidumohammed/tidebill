# Tidebill

A subscription billing platform for small software businesses. Each business gets its own workspace to manage customers and plans. Subscriptions, invoices and payments come in the next stages, listed in [PLAN.md](PLAN.md).

**Built with:** Django 6.1, Django REST Framework, PostgreSQL 16, React 19, TypeScript, TanStack Query.

## What works now (stage 1)

- Registration and sign-in with secure session cookies, CSRF protection and rate limits
- Separate workspaces, with owner, manager and viewer roles
- Customers: add, edit, search, page through, archive and restore
- Plans with fixed prices, six currencies, monthly or yearly billing, and free trials
- A log of who changed what
- API documentation generated from the code, at `/api/docs/`

## Design decisions

| Decision | Reason |
|---|---|
| Money is stored as whole numbers in the smallest unit | Floats cannot hold most decimal prices exactly |
| A plan's price cannot be edited | Existing customers agreed to the old price |
| Records are archived, not deleted | Billing history must stay complete |
| One mixin controls all workspace access | A new page cannot forget the check if it uses the mixin |
| Rules are also database constraints | Two requests at the same moment can both pass a check in Python |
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

## Checks

```
cd server
pytest
ruff check .
python manage.py spectacular --file openapi.yaml --validate

cd ../web
npm run types
npm test
npm run build
```
