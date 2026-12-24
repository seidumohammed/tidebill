# Putting Tidebill online

The app runs on Render and the database on Neon. Both have free plans. Checked on 24 December 2026; look at [Render's free plan](https://render.com/docs/free) and [Neon's pricing](https://neon.com/pricing) before you start, because terms change.

## Before you start

`main` must contain `render.yaml`, and its checks must be green.

## 1. Create the database (Neon)

1. Sign up at neon.com and create a project named `tidebill` in the **Frankfurt** region, so it sits near the app.
2. Copy the connection string. It starts with `postgresql://` and contains the password. Do not put it in chat, in email or in the repository.

## 2. Create the app (Render)

1. Sign up at render.com with GitHub and give it access to the `tidebill` repository only.
2. Choose **New**, then **Blueprint**, then the repository. Render reads `render.yaml`.
3. When it asks for `DATABASE_URL`, paste the Neon connection string.
4. Apply. The first start creates the tables and the demo data.

If Render asks for a card or shows a price, stop and check that the plan is **Free**.

## 3. Check it

- The address ends in `onrender.com`. Open it in a private window.
- **Explore the demo** opens with one click, and no page has an add, edit or archive button.
- `/admin/` and `/register` do not offer admin or registration.
- Open it on a phone.

Then add the address to the README, the repository's About box, your CV and LinkedIn.

## What to expect on the free plan

- The app sleeps after 15 minutes without visitors, and the next visit takes about a minute. Open it yourself just before an interview.
- Billing jobs run when the app wakes, not on a schedule. The schedule needs Redis and a second, always-on process running `celery -A config worker --beat --schedule /tmp/beat`, which the free plan does not include.
- The demo workspace never sends email. Its invoices show which emails would have gone out.
- The demo is rebuilt when it is more than a week old, the next time the app starts.
- There are no automatic alerts when something breaks. Errors are in Render's **Logs** tab.

## Settings

| Setting | Live value | Meaning |
|---|---|---|
| `DEMO_ENABLED` | true | Shows the one-click, view-only demo |
| `REGISTRATION_OPEN` | false | Strangers cannot create accounts or store personal data |
| `ADMIN_ENABLED` | false | Hides Django's admin site |
| `EMAIL_URL` | not set | No email is sent. Free Render apps cannot use the usual mail ports |
| `REDIS_URL` | not set | Rate limits are counted in the app's memory, which is enough for one process |
| `NUM_PROXIES` | not set | All visitors share the sign-in and demo limits. Render does not document how it reports visitor addresses, so a guess could let someone dodge the limits |

## Updating and undoing

A merge to `main` goes live after its checks pass. To undo one, use **Rollback** in Render, then revert the change in GitHub. A rollback does not undo database migrations.
