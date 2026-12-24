import { useMutation, useQuery } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ApiError, client, unwrap, type Session } from "../api";
import { useSession, useSetSession } from "../session";
import { ErrorNote, Field, fieldErrors } from "../ui";
import { values, Welcome } from "./Welcome";

/** The page behind the link in an invitation email. It works signed in or signed out. */
export function Invite() {
  const { token = "" } = useParams();
  const params = { path: { token } };
  const navigate = useNavigate();
  const setSession = useSetSession();
  const session = useSession();
  const user = session.data?.user;
  const invitation = useQuery({
    queryKey: ["invitation", token],
    queryFn: () => unwrap(client.GET("/api/invitations/{token}/", { params })),
    staleTime: Infinity, // Accepting uses it up. Loading it again would show an error over the success.
  });
  const signOut = useMutation({
    mutationFn: () => unwrap(client.POST("/api/auth/sign-out/")),
    onSuccess: () => session.data && setSession({ ...session.data, user: null, workspaces: [], is_demo: false }),
  });
  const accept = useMutation({
    mutationFn: async (form: Record<string, string>) => {
      if (!user && invitation.data?.has_account)
        await unwrap(
          client.POST("/api/auth/sign-in/", { body: { email: invitation.data.email, password: form.password ?? "" } }),
        );
      return unwrap(client.POST("/api/invitations/{token}/", { params, body: form }));
    },
    onSuccess: (joined: Session) => {
      const before = new Set(session.data?.workspaces.map((item) => item.slug));
      const added = joined.workspaces.find((item) => !before.has(item.slug) && item.name === invitation.data?.workspace);
      setSession(joined);
      navigate(added ? `/w/${added.slug}` : "/", { replace: true });
    },
    onError: () => session.refetch(), // Signing in may have worked even though joining did not.
  });
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    accept.mutate(values(event.currentTarget));
  };

  if (invitation.isPending || session.isPending) return <p className="center muted">Loading…</p>;
  if (invitation.isError) {
    const gone = invitation.error instanceof ApiError && invitation.error.status === 404;
    return (
      <Welcome title={gone ? "This invitation is no longer valid" : "Something went wrong"}>
        {gone ? (
          <p>It may have been used, withdrawn or run out after seven days. Ask the person who invited you for a new one.</p>
        ) : (
          <ErrorNote error={invitation.error} />
        )}
        <p>
          <a href="/">Go to Tidebill</a>
        </p>
      </Welcome>
    );
  }
  const { workspace, invited_by, email, role, has_account } = invitation.data;
  const errors = fieldErrors(accept.error);
  const wrongPerson = user && user.email !== email;
  return (
    <Welcome title={`Join ${workspace}`}>
      <p>
        {invited_by} invited <strong>{email}</strong> as {role === "owner" ? "an" : "a"} {role}.
      </p>
      {wrongPerson ? (
        <>
          <p className="note">You are signed in as {user.email}. Sign out to accept this invitation.</p>
          <ErrorNote error={signOut.error} />
          <button className="primary" onClick={() => signOut.mutate()} disabled={signOut.isPending}>
            Sign out
          </button>
        </>
      ) : (
        <form onSubmit={submit}>
          {!user && !has_account && (
            <Field label="Your name" error={errors.name}>
              {(p) => <input {...p} name="name" maxLength={120} autoComplete="name" required />}
            </Field>
          )}
          {!user && (
            <Field
              label={has_account ? "Your Tidebill password" : "Choose a password"}
              error={errors.password}
              hint={has_account ? undefined : "At least 10 characters."}
            >
              {(p) => (
                <input
                  {...p}
                  name="password"
                  type="password"
                  autoComplete={has_account ? "current-password" : "new-password"}
                  required
                />
              )}
            </Field>
          )}
          <ErrorNote error={accept.error} known={["name", "password"]} />
          <button className="primary" disabled={accept.isPending}>
            {accept.isPending ? "Joining…" : "Accept and join"}
          </button>
        </form>
      )}
    </Welcome>
  );
}
