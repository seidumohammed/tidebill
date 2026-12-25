# Case study: Tidebill

Tidebill is a subscription billing platform for small software businesses. I built it to get the parts of billing right that are easy to get wrong.

**Live:** [tidebill.onrender.com](https://tidebill.onrender.com)

**Stack:** Django, Django REST Framework, PostgreSQL, Celery, Redis, React, TypeScript.

## The problem

A small business that sells subscriptions has to send the right invoice on the right day, chase late payers, record payments and know whether revenue is growing. In a spreadsheet, each of these can fail without anyone noticing: a customer billed twice, a payment recorded twice, or a month of revenue that nobody can explain.

The features are common. The hard part is staying correct when two things happen at once, when a job stops halfway, or when another company's service does not answer.

## Five hard parts

### 1. Billing that is safe to run twice

Scheduled jobs crash, overlap and run late. Tidebill's jobs are never told what to do. Each one asks the database what is due, locks that row, does the work and commits. A second run finds nothing left, and a missed night is caught up by the next run.

Emails are saved in the same transaction as the invoice and sent afterwards. A mail failure cannot lose one, and an undone invoice cannot send one.

### 2. Payments when the answer gets lost

Suppose a refund is sent and the connection drops. The money may or may not have moved. Trying again could refund the customer twice, and giving up could leave them unpaid.

Tidebill saves the refund with its own reference before sending it, and tries again with the same reference. If Paystack already has it, Tidebill reads that refund instead of making another. Webhooks are treated as hints: their signature is checked, then Tidebill asks Paystack what really happened.

Every movement of money is also written to a double-entry ledger. PostgreSQL refuses an entry that does not balance, and refuses to change an old one. A separate command compares the ledger with the invoices.

### 3. Revenue figures that explain themselves

Monthly recurring revenue is worked out from invoices each time and never stored, so there is no second set of figures to go wrong. Every change is new, returning, increased, decreased or lost, so the opening figure plus the changes always equals the closing figure. I worked out six months by hand and compared them with the report.

With 4,000 customers and 72,000 invoices the report took about 0.9 seconds on my computer. I tried an extra index and a rewritten query. Repeated timings showed little or no gain, so I kept the simpler query. The next step for a much larger business would be to save finished months.

### 4. Removing someone completely

Removing a person from a team sounds like deleting one row. But an owner may have created API keys or sent invitations that still work, and either could let them back in. Removing an owner, or lowering their role, now ends those too, in the same transaction. Two owners removing each other at the same moment cannot leave a workspace without one, because both changes lock the workspace first.

### 5. Opening it to strangers

The first version online was a view-only demo. Letting anyone sign up raised new questions.

- **Whose address is it?** An account is made only after someone opens the link sent to the address. While checking this I found that a business owner could copy an invitation link and make an account in the invited person's name. Those links now go only to the invited person's inbox.
- **Who uses Tidebill?** Sign-up and password reset give the same answer, after the same work, whether or not the account exists.
- **Could it be used for spam?** Each business has a daily email limit, and part of the day's email is kept for sign-ups and password resets.
- **Can people leave?** Owners can delete a business, and anyone can delete their account. Records that others keep stay, without the person's name or address.

## How it was tested

- 311 server tests and 21 interface tests, run on every pull request with a real PostgreSQL and Redis.
- Tests that start the same action several times at once, for payments, refunds, invoices and invitations.
- For the main safeguards, I removed each one in a copy of the code and confirmed that a test failed. A test that still passes without the safeguard proves nothing.

## What it does not do

- Payments were tested with a stand-in that copies Paystack's published examples, not with Paystack itself. Online payments are off on the live site, and the app refuses a live key.
- Real email delivery and real Sentry reports have not been tested.
- It does not calculate tax, save cards, or charge for part of a month when a plan changes.
- On free hosting the app sleeps. It is woken once a day to do the billing, so an invoice can go out some hours later than it would on an always-on server.

## What I would do next

1. Let each business connect its own Paystack account.
2. Move to an always-on server with its own backups.
3. Save finished months of revenue once a workspace is large enough to need it.
