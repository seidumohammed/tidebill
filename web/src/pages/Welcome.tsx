import { useMutation, useQuery } from "@tanstack/react-query";
import type { FormEvent, ReactNode } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { ApiError, client, unwrap } from "../api";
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
        <p className="small muted">
          <Link to="/privacy">Privacy</Link> · <Link to="/terms">Terms</Link>
        </p>
      </main>
    </div>
  );
}

export function SignIn() {
  const setSession = useSetSession();
  const site = useSession().data;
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
      <form onSubmit={submit}>
        <Field label="Email" error={errors.email}>
          {(p) => <input {...p} name="email" type="email" autoComplete="email" required />}
        </Field>
        <Field label="Password" error={errors.password}>
          {(p) => <input {...p} name="password" type="password" autoComplete="current-password" required />}
        </Field>
        <ErrorNote error={signIn.error} known={["email", "password"]} />
        <button className="primary" disabled={signIn.isPending}>
          {signIn.isPending ? "Signing in…" : "Sign in"}
        </button>
      </form>
      <p>
        <Link to="/forgot">Forgot your password?</Link>
      </p>
      {site?.registration_open ? (
        <p className="divided">
          New to Tidebill? <Link to="/register">Create a free account</Link>
        </p>
      ) : (
        <p className="divided muted">New accounts are closed at the moment.</p>
      )}
    </Welcome>
  );
}

type AskProps = {
  title: string;
  intro: string;
  button: string;
  sent: string;
  path: "/api/auth/sign-up/" | "/api/auth/forgot-password/";
  children?: ReactNode;
};

/** Ask for an address and send a link to it. The answer never says whether the address has an account. */
function AskForLink({ title, intro, button, sent, path, children }: AskProps) {
  const ask = useMutation({ mutationFn: (email: string) => unwrap(client.POST(path, { body: { email } })) });
  if (ask.isSuccess)
    return (
      <Welcome title="Check your email">
        <p role="status">
          {sent} <strong>{ask.variables}</strong>. It can take a few minutes. If it does not arrive, look in your spam
          folder.
        </p>
        <p>
          <button className="link" onClick={() => ask.reset()}>
            Use a different address
          </button>
        </p>
      </Welcome>
    );
  return (
    <Welcome title={title}>
      <p>{intro}</p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          ask.mutate(values(event.currentTarget).email ?? "");
        }}
      >
        <Field label="Email" error={fieldErrors(ask.error).email}>
          {(p) => <input {...p} name="email" type="email" autoComplete="email" required />}
        </Field>
        {children}
        <ErrorNote error={ask.error} known={["email"]} />
        <button className="primary" disabled={ask.isPending}>
          {ask.isPending ? "Sending…" : button}
        </button>
      </form>
      <p className="muted">
        Already have an account? <Link to="/">Sign in</Link>
      </p>
    </Welcome>
  );
}

export function SignUp() {
  return (
    <AskForLink
      title="Create your account"
      intro="We will email you a link to choose a password and name your business."
      button="Email me a link"
      sent="We sent a link to"
      path="/api/auth/sign-up/"
    >
      <p className="small muted">
        By signing up you accept the <Link to="/terms">terms</Link> and the <Link to="/privacy">privacy notice</Link>.
      </p>
    </AskForLink>
  );
}

export function Forgot() {
  return (
    <AskForLink
      title="Choose a new password"
      intro="Enter the email address you sign in with, and we will send you a link."
      button="Email me a link"
      sent="If there is an account for it, we sent a link to"
      path="/api/auth/forgot-password/"
    />
  );
}

/** The secret after "#" in the address. Browsers keep that part to themselves, so it is in no server's log. */
function useLink(kind: "sign_up" | "reset") {
  const token = useLocation().hash.slice(1);
  const owner = useQuery({
    queryKey: ["link", kind, token],
    queryFn: () => unwrap(client.POST("/api/auth/check-link/", { body: { kind, token } })),
    enabled: token !== "",
    staleTime: Infinity, // Using the link ends it. Checking again would show an error over the success.
  });
  const gone = token === "" || (owner.error instanceof ApiError && owner.error.status < 500);
  return { token, email: owner.data?.email, error: owner.error, gone };
}

function LinkProblem({ gone, error, again }: { gone: boolean; error: unknown; again: string }) {
  if (!gone && !error) return <p className="center muted">Loading…</p>;
  return (
    <Welcome title={gone ? "This link no longer works" : "Something went wrong"}>
      {gone ? (
        <p>
          It may have run out or been used already. <Link to={again}>Ask for a new one</Link> or{" "}
          <Link to="/">sign in</Link>.
        </p>
      ) : (
        <ErrorNote error={error} />
      )}
    </Welcome>
  );
}

/** Password managers save the address and the password together, so the form holds both. */
function AccountEmail({ email }: { email: string }) {
  return (
    <Field label="Email">{(p) => <input {...p} type="email" autoComplete="username" value={email} readOnly />}</Field>
  );
}

export function FinishSignUp() {
  const { token, email, error, gone } = useLink("sign_up");
  const setSession = useSetSession();
  const navigate = useNavigate();
  const register = useMutation({
    mutationFn: ({ name = "", password = "", workspace_name = "" }: Record<string, string>) =>
      unwrap(client.POST("/api/auth/register/", { body: { token, name, password, workspace_name } })),
    onSuccess: (session) => {
      setSession(session);
      navigate("/", { replace: true });
    },
  });
  if (!email) return <LinkProblem gone={gone} error={error} again="/register" />;
  const errors = fieldErrors(register.error);
  return (
    <Welcome title="Finish signing up">
      <form
        onSubmit={(event) => {
          event.preventDefault();
          register.mutate(values(event.currentTarget));
        }}
      >
        <AccountEmail email={email} />
        <Field label="Password" error={errors.password} hint="At least 10 characters.">
          {(p) => <input {...p} name="password" type="password" autoComplete="new-password" required />}
        </Field>
        <Field label="Your name" error={errors.name}>
          {(p) => <input {...p} name="name" maxLength={120} autoComplete="name" required />}
        </Field>
        <Field label="Business name" error={errors.workspace_name} hint="Your customers see this on their invoices.">
          {(p) => <input {...p} name="workspace_name" maxLength={80} autoComplete="organization" required />}
        </Field>
        <ErrorNote error={register.error} known={["name", "password", "workspace_name"]} />
        <button className="primary" disabled={register.isPending}>
          {register.isPending ? "Creating…" : "Create account"}
        </button>
      </form>
    </Welcome>
  );
}

export function ResetPassword() {
  const { token, email, error, gone } = useLink("reset");
  const setSession = useSetSession();
  const navigate = useNavigate();
  const reset = useMutation({
    mutationFn: (password: string) => unwrap(client.POST("/api/auth/reset-password/", { body: { token, password } })),
    onSuccess: (session) => {
      setSession(session);
      navigate("/", { replace: true });
    },
  });
  if (!email) return <LinkProblem gone={gone} error={error} again="/forgot" />;
  return (
    <Welcome title="Choose a new password">
      <form
        onSubmit={(event) => {
          event.preventDefault();
          reset.mutate(values(event.currentTarget).password ?? "");
        }}
      >
        <AccountEmail email={email} />
        <Field label="New password" error={fieldErrors(reset.error).password} hint="At least 10 characters.">
          {(p) => <input {...p} name="password" type="password" autoComplete="new-password" required />}
        </Field>
        <ErrorNote error={reset.error} known={["password"]} />
        <button className="primary" disabled={reset.isPending}>
          {reset.isPending ? "Saving…" : "Save and sign in"}
        </button>
      </form>
    </Welcome>
  );
}
