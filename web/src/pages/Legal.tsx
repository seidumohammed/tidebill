import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useSession } from "../session";

function Page({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="page-narrow legal">
      <p className="brand">
        <img src="/icon.svg" alt="" width="28" height="28" /> Tidebill
      </p>
      <h1>{title}</h1>
      <p className="muted">Last changed on 25 December 2026.</p>
      {children}
      <p>
        <Link to="/">Go to Tidebill</Link>
      </p>
    </main>
  );
}

function Contact() {
  const email = useSession().data?.contact_email;
  return email ? <a href={`mailto:${email}`}>{email}</a> : <>the person who runs this site</>;
}

export function Privacy() {
  return (
    <Page title="Privacy">
      <h2>What is stored</h2>
      <ul>
        <li>Your name, email address and password. The password is stored in a form that cannot be read back.</li>
        <li>What you enter about your business: customers, plans, subscriptions, invoices and payments you record.</li>
        <li>A list of changes, with the name of the person who made each one.</li>
      </ul>
      <p>Card numbers are never asked for or stored.</p>
      <h2>If you are a customer of a business that uses Tidebill</h2>
      <p>
        That business entered your name and email address to send you invoices. Ask the business to correct or remove
        them.
      </p>
      <h2>Who else handles it</h2>
      <ul>
        <li>Render runs the application, in Germany.</li>
        <li>Neon stores the database, in Germany.</li>
        <li>Brevo delivers the emails, so it receives the address, the text and any attached invoice.</li>
        <li>Sentry may receive reports of crashes, with names, addresses and passwords left out.</li>
      </ul>
      <p>Nothing is sold, and there is no advertising or visitor tracking.</p>
      <h2>Cookies</h2>
      <p>Two, both needed: one keeps you signed in, and one protects forms from being sent by other sites.</p>
      <h2>How long it is kept</h2>
      <p>
        Until you delete it. In Settings an owner can close a business, which deletes its records, and anyone can delete
        their own account. Backups made by the database service can hold deleted records for a short time afterwards. If
        you ask to sign up and never finish, your address is deleted after about a week.
      </p>
      <h2>Questions and requests</h2>
      <p>
        To see, correct or remove your information, write to <Contact />.
      </p>
    </Page>
  );
}

export function Terms() {
  return (
    <Page title="Terms">
      <h2>What Tidebill is</h2>
      <p>
        Tidebill keeps track of subscriptions, sends invoices and shows what is owed. It does not collect money, and it
        does not work out tax. It is free, and it is new.
      </p>
      <h2>What you agree to</h2>
      <ul>
        <li>Send invoices and invitations only to people who expect them from you.</li>
        <li>Enter only information you are allowed to hold about your customers.</li>
        <li>Keep your password to yourself, and give each person in your team their own account.</li>
        <li>Do not try to reach other people's records or overload the service.</li>
      </ul>
      <p>Accounts that break these rules can be closed.</p>
      <h2>What is not promised</h2>
      <p>
        The service can be slow, stop for a time or contain mistakes. Check your invoices, and keep your own copies of
        records you need for tax. The service comes without a guarantee, as far as the law allows.
      </p>
      <h2>Limits</h2>
      <p>To prevent spam, each business can send about 50 emails a day. The rest wait until the next day.</p>
      <h2>Changes and questions</h2>
      <p>
        If these terms change, the date at the top changes too. Write to <Contact /> with any question.
      </p>
    </Page>
  );
}
