import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { client, unwrap, type Invitation, type Member, type Role } from "../api";
import { formatMoment } from "../dates";
import { useSession, useWorkspace } from "../session";
import { CopyButton, Dialog, ErrorNote, Field, fieldErrors } from "../ui";

const ROLES: Record<Role, string> = {
  owner: "Owner: everything, including the team and API keys",
  manager: "Manager: customers, plans, subscriptions and payments",
  viewer: "Viewer: can look but not change",
};
const NAMES: Record<Role, string> = { owner: "Owner", manager: "Manager", viewer: "Viewer" };

export function Team() {
  const { slug, isOwner } = useWorkspace();
  const queries = useQueryClient();
  const you = useSession().data?.user?.email;
  const [inviting, setInviting] = useState(false);
  const [removing, setRemoving] = useState<Member | null>(null);
  const path = { workspace_slug: slug };
  const members = useQuery({
    queryKey: ["team", slug, "members"],
    queryFn: () => unwrap(client.GET("/api/workspaces/{workspace_slug}/members/", { params: { path } })),
  });
  const invitations = useQuery({
    queryKey: ["team", slug, "invitations"],
    queryFn: () => unwrap(client.GET("/api/workspaces/{workspace_slug}/invitations/", { params: { path } })),
    enabled: isOwner,
  });
  const refresh = () =>
    Promise.all(
      ["team", "overview", "api-keys", "session"].map((key) => queries.invalidateQueries({ queryKey: [key] })),
    );
  const change = useMutation({
    mutationFn: ({ member, role }: { member: Member; role: Role }) =>
      unwrap(
        client.PATCH("/api/workspaces/{workspace_slug}/members/{id}/", {
          params: { path: { ...path, id: member.id } },
          body: { role },
        }),
      ),
    onSettled: refresh,
  });
  const withdraw = useMutation({
    mutationFn: (invitation: Invitation) =>
      unwrap(
        client.DELETE("/api/workspaces/{workspace_slug}/invitations/{id}/", {
          params: { path: { ...path, id: invitation.id } },
        }),
      ),
    onSettled: refresh,
  });
  function choose(member: Member, role: Role) {
    const warning = "You will no longer be an owner, and only another owner can change that. Continue?";
    if (member.email !== you || window.confirm(warning)) change.mutate({ member, role });
  }
  const waiting = invitations.data?.results ?? [];
  return (
    <>
      <header className="page">
        <h1>Team</h1>
        {isOwner && (
          <button className="primary" onClick={() => setInviting(true)}>
            Invite someone
          </button>
        )}
      </header>
      <ErrorNote error={members.error ?? invitations.error ?? change.error ?? withdraw.error} />
      {members.isPending && <p className="muted">Loading…</p>}
      {members.data && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Email</th>
                <th>Role</th>
                {isOwner && <th className="end">Actions</th>}
              </tr>
            </thead>
            <tbody>
              {members.data.results.map((member) => (
                <tr key={member.id}>
                  <td>
                    <strong>{member.name}</strong> {member.email === you && <span className="muted">(you)</span>}
                  </td>
                  <td>{member.email}</td>
                  <td>
                    {isOwner ? (
                      <select
                        aria-label={`Role of ${member.name}`}
                        value={member.role}
                        disabled={change.isPending}
                        onChange={(e) => choose(member, e.target.value as Role)}
                      >
                        {Object.entries(NAMES).map(([role, name]) => (
                          <option key={role} value={role}>
                            {name}
                          </option>
                        ))}
                      </select>
                    ) : (
                      NAMES[member.role]
                    )}
                  </td>
                  {isOwner && (
                    <td className="end">
                      <button onClick={() => setRemoving(member)} aria-label={`Remove ${member.name}`}>
                        Remove
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {waiting.length > 0 && (
        <div className="scroll">
          <table>
            <caption>Invitations not accepted yet</caption>
            <thead>
              <tr>
                <th>Email</th>
                <th>Role</th>
                <th>Valid until</th>
                <th className="end">Actions</th>
              </tr>
            </thead>
            <tbody>
              {waiting.map((invitation) => (
                <tr key={invitation.id}>
                  <td>{invitation.email}</td>
                  <td>{NAMES[invitation.role]}</td>
                  <td className="nowrap">{formatMoment(invitation.expires_at)}</td>
                  <td className="end">
                    <CopyButton text={invitation.link} label="Copy link" />
                    <button
                      onClick={() => withdraw.mutate(invitation)}
                      disabled={withdraw.isPending}
                      aria-label={`Withdraw the invitation for ${invitation.email}`}
                    >
                      Withdraw
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {inviting && <InviteForm onClose={() => setInviting(false)} onSaved={() => (setInviting(false), refresh())} />}
      {removing && (
        <RemoveDialog
          member={removing}
          isYou={removing.email === you}
          onClose={() => setRemoving(null)}
          onDone={() => (setRemoving(null), refresh())}
        />
      )}
    </>
  );
}

function InviteForm({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const { slug } = useWorkspace();
  const invite = useMutation({
    mutationFn: (body: { email: string; role: Role }) =>
      unwrap(
        client.POST("/api/workspaces/{workspace_slug}/invitations/", {
          params: { path: { workspace_slug: slug } },
          body,
        }),
      ),
    onSuccess: onSaved,
  });
  const errors = fieldErrors(invite.error);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    invite.mutate({ email: String(form.get("email")), role: form.get("role") as Role });
  }
  return (
    <Dialog title="Invite someone" onClose={onClose}>
      <form onSubmit={submit}>
        <Field label="Email" error={errors.email}>
          {(p) => <input {...p} name="email" type="email" autoComplete="off" required />}
        </Field>
        <Field label="Role" error={errors.role}>
          {(p) => (
            <select {...p} name="role" defaultValue="viewer">
              {Object.entries(ROLES).map(([role, text]) => (
                <option key={role} value={role}>
                  {text}
                </option>
              ))}
            </select>
          )}
        </Field>
        <p className="muted">They get a link that works once, for seven days. You can also copy it from this page.</p>
        <ErrorNote error={invite.error} known={["email", "role"]} />
        <footer>
          <button type="button" onClick={onClose}>
            Cancel
          </button>
          <button className="primary" disabled={invite.isPending}>
            {invite.isPending ? "Inviting…" : "Send invitation"}
          </button>
        </footer>
      </form>
    </Dialog>
  );
}

function RemoveDialog(props: { member: Member; isYou: boolean; onClose: () => void; onDone: () => void }) {
  const { member, isYou, onClose, onDone } = props;
  const { slug } = useWorkspace();
  const remove = useMutation({
    mutationFn: () =>
      unwrap(
        client.DELETE("/api/workspaces/{workspace_slug}/members/{id}/", {
          params: { path: { workspace_slug: slug, id: member.id } },
        }),
      ),
    onSuccess: onDone,
  });
  return (
    <Dialog title={isYou ? "Leave this workspace?" : `Remove ${member.name}?`} onClose={onClose}>
      <div className="stack">
        <p>
          {isYou ? "You lose" : "They lose"} access at once.
          {member.role === "owner" &&
            ` API keys ${isYou ? "you" : "they"} created stop working, and invitations ${isYou ? "you" : "they"} sent are withdrawn.`}
        </p>
        <ErrorNote error={remove.error} />
        <div className="actions">
          <button onClick={onClose}>Cancel</button>
          <button className="destructive" onClick={() => remove.mutate()} disabled={remove.isPending}>
            {isYou ? "Leave" : "Remove"}
          </button>
        </div>
      </div>
    </Dialog>
  );
}
