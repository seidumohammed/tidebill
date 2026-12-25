import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { client, unwrap } from "../api";
import { useSession, useSetSession, useWorkspace } from "../session";
import { Dialog, ErrorNote, Field, fieldErrors } from "../ui";
import { values } from "./Welcome";

/** Hands the form's fields to `save`. */
const send = (save: (fields: Record<string, string>) => void) => (event: FormEvent<HTMLFormElement>) => {
  event.preventDefault();
  save(values(event.currentTarget));
};

export function Settings() {
  const { name, isOwner } = useWorkspace();
  const session = useSession().data;
  const [adding, setAdding] = useState(false);
  return (
    <>
      <header className="page">
        <h1>Settings</h1>
      </header>
      <YourAccount />
      {session?.registration_open && (
        <div className="settings">
          <section>
            <h2>Another business</h2>
            <p>Each business has its own customers, invoices and team.</p>
            {adding ? <NewBusiness /> : <button onClick={() => setAdding(true)}>Add a business</button>}
          </section>
        </div>
      )}
      {isOwner && (
        <div className="settings">
          <section>
            <h2>Close {name}</h2>
            <p>
              This deletes its customers, subscriptions, invoices and ledger for everyone in the team. Download your
              invoices first, because you may need them for tax.
            </p>
            <CloseBusiness />
          </section>
        </div>
      )}
    </>
  );
}

export function YourAccount() {
  const user = useSession().data?.user;
  const setSession = useSetSession();
  const [saves, setSaves] = useState(0);
  const rename = useMutation({
    mutationFn: ({ name = "" }: Record<string, string>) =>
      unwrap(client.PATCH("/api/auth/profile/", { body: { name } })),
    onSuccess: setSession,
  });
  const change = useMutation({
    mutationFn: ({ current_password = "", password = "" }: Record<string, string>) =>
      unwrap(client.POST("/api/auth/change-password/", { body: { current_password, password } })),
    onSuccess: () => setSaves(saves + 1),
  });
  const errors = fieldErrors(change.error);
  return (
    <div className="settings">
      <section>
        <h2>Your account</h2>
        <p className="muted">You sign in as {user?.email}.</p>
        <form onSubmit={send((fields) => rename.mutate(fields))}>
          <Field label="Your name" error={fieldErrors(rename.error).name}>
            {(p) => (
              <input {...p} name="name" defaultValue={user?.name} maxLength={120} autoComplete="name" required />
            )}
          </Field>
          <ErrorNote error={rename.error} known={["name"]} />
          {rename.isSuccess && <Saved>Your name is saved.</Saved>}
          <button disabled={rename.isPending}>Save name</button>
        </form>
      </section>
      <section>
        <h2>Password</h2>
        {/* A new key empties the form after each change. */}
        <form key={saves} onSubmit={send((fields) => change.mutate(fields))}>
          <Field label="Current password" error={errors.current_password}>
            {(p) => <input {...p} name="current_password" type="password" autoComplete="current-password" required />}
          </Field>
          <Field label="New password" error={errors.password} hint="At least 10 characters.">
            {(p) => <input {...p} name="password" type="password" autoComplete="new-password" required />}
          </Field>
          <ErrorNote error={change.error} known={["current_password", "password"]} />
          {change.isSuccess && <Saved>Your password is changed. Other devices are signed out.</Saved>}
          <button disabled={change.isPending}>Change password</button>
        </form>
      </section>
      <section>
        <h2>Delete your account</h2>
        <p>Your name and email address are removed. Businesses that other people own keep their records.</p>
        <DeleteAccount />
      </section>
    </div>
  );
}

const Saved = ({ children }: { children: string }) => (
  <p className="note success" role="status">
    {children}
  </p>
);

export function NewBusiness() {
  const setSession = useSetSession();
  const session = useSession().data;
  const navigate = useNavigate();
  const create = useMutation({
    mutationFn: ({ name = "" }: Record<string, string>) =>
      unwrap(client.POST("/api/auth/workspaces/", { body: { name } })),
    onSuccess: (updated) => {
      const before = new Set(session?.workspaces.map((item) => item.slug));
      setSession(updated);
      const added = updated.workspaces.find((item) => !before.has(item.slug));
      navigate(added ? `/w/${added.slug}` : "/");
    },
  });
  return (
    <form onSubmit={send((fields) => create.mutate(fields))}>
      <Field
        label="Business name"
        error={fieldErrors(create.error).name}
        hint="Your customers see this on their invoices."
      >
        {(p) => <input {...p} name="name" maxLength={80} autoComplete="organization" required />}
      </Field>
      <ErrorNote error={create.error} known={["name"]} />
      <button className="primary" disabled={create.isPending}>
        Create business
      </button>
    </form>
  );
}

function CloseBusiness() {
  const { slug, name } = useWorkspace();
  const setSession = useSetSession();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const close = useMutation({
    mutationFn: ({ name: typed = "", current_password = "" }: Record<string, string>) =>
      unwrap(
        client.POST("/api/workspaces/{workspace_slug}/close/", {
          params: { path: { workspace_slug: slug } },
          body: { name: typed, current_password },
        }),
      ),
    onSuccess: (session) => {
      setSession(session);
      navigate("/", { replace: true });
    },
  });
  const errors = fieldErrors(close.error);
  return (
    <>
      <button onClick={() => (close.reset(), setOpen(true))}>Close this business</button>
      {open && (
        <Dialog title={`Close ${name}?`} onClose={() => setOpen(false)}>
          <form onSubmit={send((fields) => close.mutate(fields))}>
            <p>Everything in it is deleted for good. This cannot be undone.</p>
            <Field label={`Type ${name} to confirm`} error={errors.name}>
              {(p) => <input {...p} name="name" autoComplete="off" required />}
            </Field>
            <Field label="Your password" error={errors.current_password}>
              {(p) => <input {...p} name="current_password" type="password" autoComplete="current-password" required />}
            </Field>
            <ErrorNote error={close.error} known={["name", "current_password"]} />
            <footer>
              <button type="button" onClick={() => setOpen(false)}>
                Keep it
              </button>
              <button className="destructive" disabled={close.isPending}>
                {close.isPending ? "Deleting…" : "Delete everything"}
              </button>
            </footer>
          </form>
        </Dialog>
      )}
    </>
  );
}

function DeleteAccount() {
  const session = useSession().data;
  const setSession = useSetSession();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const remove = useMutation({
    mutationFn: ({ current_password = "" }: Record<string, string>) =>
      unwrap(client.POST("/api/auth/delete-account/", { body: { current_password } })),
    onSuccess: () => {
      if (session) setSession({ ...session, user: null, workspaces: [] });
      navigate("/", { replace: true });
    },
  });
  return (
    <>
      <button onClick={() => (remove.reset(), setOpen(true))}>Delete my account</button>
      {open && (
        <Dialog title="Delete your account?" onClose={() => setOpen(false)}>
          <form onSubmit={send((fields) => remove.mutate(fields))}>
            <p>This cannot be undone. If you are the only owner of a business, close it first.</p>
            <Field label="Your password" error={fieldErrors(remove.error).current_password}>
              {(p) => <input {...p} name="current_password" type="password" autoComplete="current-password" required />}
            </Field>
            <ErrorNote error={remove.error} known={["current_password"]} />
            <footer>
              <button type="button" onClick={() => setOpen(false)}>
                Keep it
              </button>
              <button className="destructive" disabled={remove.isPending}>
                {remove.isPending ? "Deleting…" : "Delete my account"}
              </button>
            </footer>
          </form>
        </Dialog>
      )}
    </>
  );
}
