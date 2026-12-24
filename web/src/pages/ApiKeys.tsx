import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { client, unwrap, type ApiKey } from "../api";
import { formatMoment } from "../dates";
import { useWorkspace } from "../session";
import { CopyButton, Dialog, ErrorNote, Field, fieldErrors } from "../ui";

export function ApiKeys() {
  const { slug } = useWorkspace();
  const queries = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [revoking, setRevoking] = useState<ApiKey | null>(null);
  const keys = useQuery({
    queryKey: ["api-keys", slug],
    queryFn: () =>
      unwrap(client.GET("/api/workspaces/{workspace_slug}/api-keys/", { params: { path: { workspace_slug: slug } } })),
    staleTime: 0,
  });
  const refresh = () =>
    Promise.all(["api-keys", "overview"].map((key) => queries.invalidateQueries({ queryKey: [key, slug] })));
  const rows = keys.data?.results ?? [];
  return (
    <>
      <header className="page">
        <h1>API keys</h1>
        <button className="primary" onClick={() => setCreating(true)}>
          Create key
        </button>
      </header>
      <p className="muted">
        A key lets another program use this workspace, up to 120 requests a minute. It can never manage the team or
        other keys. <a href="/api/docs/">Read the API documentation</a>
      </p>
      <pre className="code">
        curl -H "Authorization: Bearer YOUR_KEY" {window.location.origin}/api/workspaces/{slug}/customers/
      </pre>
      <ErrorNote error={keys.error} />
      {keys.isPending && <p className="muted">Loading…</p>}
      {keys.data && rows.length === 0 && <p className="empty">There are no keys yet.</p>}
      {rows.length > 0 && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Key</th>
                <th>Access</th>
                <th>Created</th>
                <th>Last used</th>
                <th className="end">Status</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((key) => (
                <tr key={key.id}>
                  <td>
                    <strong>{key.name}</strong>
                  </td>
                  <td>
                    <code>{key.prefix}…</code>
                  </td>
                  <td>{key.can_write ? "Read and change" : "Read only"}</td>
                  <td>
                    {formatMoment(key.created_at)} <span className="muted block">{key.created_by_name}</span>
                  </td>
                  <td>{key.last_used_at ? formatMoment(key.last_used_at) : <span className="muted">Never</span>}</td>
                  <td className="end">
                    {key.revoked_at ? (
                      <span className="badge">Revoked</span>
                    ) : (
                      <button onClick={() => setRevoking(key)} aria-label={`Revoke ${key.name}`}>
                        Revoke
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {creating && <CreateDialog onClose={() => (setCreating(false), refresh())} />}
      {revoking && (
        <RevokeDialog
          apiKey={revoking}
          onClose={() => setRevoking(null)}
          onDone={() => (setRevoking(null), refresh())}
        />
      )}
    </>
  );
}

function CreateDialog({ onClose }: { onClose: () => void }) {
  const { slug } = useWorkspace();
  const create = useMutation({
    mutationFn: (body: { name: string; can_write: boolean }) =>
      unwrap(
        client.POST("/api/workspaces/{workspace_slug}/api-keys/", { params: { path: { workspace_slug: slug } }, body }),
      ),
    gcTime: 0, // The key must not stay in memory after this dialog closes.
  });
  const errors = fieldErrors(create.error);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    create.mutate({ name: String(form.get("name")), can_write: form.get("access") === "write" });
  }
  if (create.data)
    return (
      <Dialog title={`Key for ${create.data.name}`} onClose={onClose}>
        <div className="stack">
          <p>Copy the key now and keep it somewhere safe. It cannot be shown again.</p>
          <pre className="code">{create.data.key}</pre>
          <div className="actions">
            <CopyButton text={create.data.key} label="Copy key" />
            <button className="primary" onClick={onClose}>
              Done
            </button>
          </div>
        </div>
      </Dialog>
    );
  return (
    <Dialog title="Create key" onClose={onClose}>
      <form onSubmit={submit}>
        <Field label="Name" error={errors.name} hint="The program that will use it. Its changes appear under this name.">
          {(p) => <input {...p} name="name" maxLength={60} autoComplete="off" required />}
        </Field>
        <Field label="Access" error={errors.can_write}>
          {(p) => (
            <select {...p} name="access" defaultValue="read">
              <option value="read">Read only</option>
              <option value="write">Read and change, including refunds</option>
            </select>
          )}
        </Field>
        <ErrorNote error={create.error} known={["name", "can_write"]} />
        <footer>
          <button type="button" onClick={onClose}>
            Cancel
          </button>
          <button className="primary" disabled={create.isPending}>
            {create.isPending ? "Creating…" : "Create key"}
          </button>
        </footer>
      </form>
    </Dialog>
  );
}

function RevokeDialog({ apiKey, onClose, onDone }: { apiKey: ApiKey; onClose: () => void; onDone: () => void }) {
  const { slug } = useWorkspace();
  const revoke = useMutation({
    mutationFn: () =>
      unwrap(
        client.POST("/api/workspaces/{workspace_slug}/api-keys/{id}/revoke/", {
          params: { path: { workspace_slug: slug, id: apiKey.id } },
        }),
      ),
    onSuccess: onDone,
  });
  return (
    <Dialog title={`Revoke ${apiKey.name}?`} onClose={onClose}>
      <div className="stack">
        <p>Any program using this key stops working at once. This cannot be undone.</p>
        <ErrorNote error={revoke.error} />
        <div className="actions">
          <button onClick={onClose}>Cancel</button>
          <button className="destructive" onClick={() => revoke.mutate()} disabled={revoke.isPending}>
            Revoke
          </button>
        </div>
      </div>
    </Dialog>
  );
}
