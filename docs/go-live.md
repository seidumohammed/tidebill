# Putting Tidebill online

The app runs on Render and the database on Neon. Both have free plans. Checked on 24 December 2026; look at [Render's free plan](https://render.com/docs/free) and [Neon's pricing](https://neon.com/pricing) before you start, because terms change.

## Before you start

`main` must contain `render.yaml`, and its checks must be green.

## 1. Create the database (Neon)

1. Sign up at neon.com and create a project named `tidebill` in the **Frankfurt** region, so it sits near the app.
2. Copy the connection string. It starts with `postgresql://` and contains the password. Do not put it in chat, in email or in the repository.

## 2. Set up email (Brevo)

Signing up depends on email, and free Render apps cannot use the usual mail ports. Brevo sends through its web API instead.

1. Sign up at brevo.com on the free plan. Check its daily limit. Tidebill assumes 300 emails a day; if yours differs, set `EMAILS_PER_DAY` in Render.
2. Under **Senders**, add the address your emails will come from and confirm it.
3. Create an API key. Treat it like a password: do not put it in chat, in email or in the repository.
4. If Brevo has a setting that limits API keys to known IP addresses, Render's address must be allowed or the setting turned off for this key.

An address you own at a free provider, such as Gmail, may be replaced by one of Brevo's own, and is more likely to land in spam. A domain of your own fixes both. Add it in Brevo when you have one, and change `DEFAULT_FROM_EMAIL`.

## 3. Create the app (Render)

1. Sign up at render.com with GitHub and give it access to the `tidebill` repository only.
2. Choose **New**, then **Blueprint**, then the repository. Render reads `render.yaml`.
3. Fill in what it asks for: `DATABASE_URL` is the Neon connection string. The others are in the table below.
4. Apply. The first start creates the tables.

If Render asks for a card or shows a price, stop and check that the plan is **Free**.

**If the app already exists,** Render does not ask. Open the app, choose **Environment**, and add `BREVO_API_KEY`, `DEFAULT_FROM_EMAIL` and `CONTACT_EMAIL`. Check that `REGISTRATION_OPEN` is `true`, and remove `DEMO_ENABLED`.

## 4. Check it

- Open the site in a private window and choose **Create a free account**. The link should arrive within a minute or two. If it does not, look in spam, then in Render's **Logs** for `NotAcceptedError`, which includes Brevo's reason.
- Create a plan, a customer with your own address and a subscription. The invoice should arrive with its PDF.
- Use **Forgot your password?** once.
- Read the privacy page and the terms as a visitor would, and check that they are true for you.
- `/admin/` shows "not found". Open the site on a phone.

## What to expect on the free plan

- The app sleeps after 15 minutes without visitors, and the next visit takes about a minute.
- `.github/workflows/daily.yml` visits it each morning, so billing runs every day. GitHub switches the schedule off after 60 days without a change to the repository. Turn it on again under **Actions**.
- While the app is awake, it sends each email at once and runs the billing jobs every hour.
- Neon's free plan keeps only a short history to restore from: six hours when this was written. Before a business depends on Tidebill, move to paid hosting with real backups.
- Errors are in Render's **Logs** tab. To be told about them, set up Sentry as described below.

## Settings

| Setting | Live value | Meaning |
|---|---|---|
| `REGISTRATION_OPEN` | true | Anyone can sign up, once the next three are set |
| `BREVO_API_KEY` | from Brevo | Sends email. Without it, emails wait and registration stays closed |
| `DEFAULT_FROM_EMAIL` | your confirmed sender | The address emails come from |
| `CONTACT_EMAIL` | an address you read | Shown to everyone on the privacy page. Without it, registration stays closed |
| `EMAILS_PER_DAY` | 300 | Brevo's daily limit. 30% is kept for sign-ups and password resets |
| `EMAILS_PER_WORKSPACE` | 50 | The most one business can send in a day |
| `ADMIN_ENABLED` | false | Hides Django's admin site |
| `SENTRY_DSN` | not set | Crashes are only logged. See below |
| `REDIS_URL` | not set | The app runs its own jobs and counts rate limits in memory, which is enough for one process |
| `NUM_PROXIES` | not set | Visitors share most limits. Render does not document how it reports visitor addresses, so a guess could let someone dodge the limits. Guesses at one account are limited separately |

To stop new accounts at any time, set `REGISTRATION_OPEN` to `false`. Existing accounts keep working.

## Online payments

They are off on the live site, even with a test key, because a test card could then settle a real invoice. Businesses record payments by hand. Real online payments need each business to connect its own Paystack account, which is not built.

## Error tracking (optional)

1. Sign up at sentry.io, check that the plan is free, and create a Django project.
2. Copy its DSN, a web address that says where reports go, and set it in Render as `SENTRY_DSN`.

Reports say what broke and where. Names, emails, passwords, payment links, invitation links and API keys are left out. This was tested without a Sentry account, so check the first real report yourself.

## Updating and undoing

A merge to `main` goes live after its checks pass. To undo one, use **Rollback** in Render, then revert the change in GitHub. A rollback does not undo database migrations.
