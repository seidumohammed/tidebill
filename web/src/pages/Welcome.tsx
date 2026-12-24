import { useMutation } from "@tanstack/react-query";
import type { FormEvent, ReactNode } from "react";
import { Link } from "react-router-dom";
import { client, unwrap } from "../api";
import { useSession, useSetSession } from "../session";
import { ErrorNote, Field, fieldErrors } from "../ui";

export const values = (form: HTMLFormElement) => Object.fromEntries(new FormData(form)) as Record<string, string>;

export function Welcome({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="welcome">
      <section>
        <p className="brand">
          <img src="/icon.svg" alt="" width="32" height="32" /> Tidebill
        </p>
        <h1>Recurring revenue, without the spreadsheet.</h1>
        <p>Set up your plans, keep your customers in one place, and see every change your team makes.</p>
      </section>
      <main>
        <h2>{title}</h2>
        {children}
      </main>
    </div>
  );
}

export function SignIn() {
  const setSession = useSetSession();
  const site = useSession().data;
  const demo = useMutation({
    mutationFn: () => unwrap(client.POST("/api/auth/demo/")),
    onSuccess: setSession,
  });
  const signIn = useMutation({
    mutationFn: (body: { email: string; password: string }) => unwrap(client.POST("/api/auth/sign-in/", { body })),
    onSuccess: setSession,
  });
  const errors = fieldErrors(signIn.error);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const { email = "", password = "" } = values(event.currentTarget);
    signIn.mutate({ email, password });
  }
  return (
    <Welcome title="Sign in">
      {site?.demo_available && (
        <div className="demo">
          <button className="primary" disabled={demo.isPending} onClick={() => demo.mutate()}>
            {demo.isPending ? "Opening the demo…" : "Explore the demo"}
          </button>
          <p className="muted">No account needed. Made-up data, view only.</p>
          <ErrorNote error={demo.error} />
        </div>
      )}
      <form onSubmit={submit}>
        <Field label="Email" error={errors.email}>
          {(p) => <input {...p} name="email" type="email" autoComplete="email" required />}
        </Field>
        <Field label="Password" error={errors.password}>
          {(p) => <input {...p} name="password" type="password" autoComplete="current-password" required />}
        </Field>
        <ErrorNote error={signIn.error} known={["email", "password"]} />
        <button className={site?.demo_available ? undefined : "primary"} disabled={signIn.isPending}>
          {signIn.isPending ? "Signing in…" : "Sign in"}
        </button>
      </form>
      {site?.registration_open && (
        <p className="muted">
          New here? <Link to="/register">Create a workspace</Link>
        </p>
      )}
    </Welcome>
  );
}

export function Register() {
  const setSession = useSetSession();
  const register = useMutation({
    mutationFn: (body: { name: string; email: string; password: string; workspace_name: string }) =>
      unwrap(client.POST("/api/auth/register/", { body })),
    onSuccess: setSession,
  });
  const errors = fieldErrors(register.error);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const { name = "", email = "", password = "", workspace_name = "" } = values(event.currentTarget);
    register.mutate({ name, email, password, workspace_name });
  }
  return (
    <Welcome title="Create a workspace">
      <form onSubmit={submit}>
        <Field label="Business name" error={errors.workspace_name}>
          {(p) => <input {...p} name="workspace_name" maxLength={80} autoComplete="organization" required />}
        </Field>
        <Field label="Your name" error={errors.name}>
          {(p) => <input {...p} name="name" maxLength={120} autoComplete="name" required />}
        </Field>
        <Field label="Email" error={errors.email}>
          {(p) => <input {...p} name="email" type="email" autoComplete="email" required />}
        </Field>
        <Field label="Password" error={errors.password} hint="At least 10 characters.">
          {(p) => <input {...p} name="password" type="password" autoComplete="new-password" required />}
        </Field>
        <ErrorNote error={register.error} known={["name", "email", "password", "workspace_name"]} />
        <button className="primary" disabled={register.isPending}>
          {register.isPending ? "Creating…" : "Create workspace"}
        </button>
      </form>
      <p className="muted">
        Already have an account? <Link to="/">Sign in</Link>
      </p>
    </Welcome>
  );
}
