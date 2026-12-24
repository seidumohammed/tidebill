import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useDeferredValue, useState, type FormEvent } from "react";
import { client, unwrap, type Customer, type CustomerInput, type Status } from "../api";
import { useWorkspace } from "../session";
import { Dialog, ErrorNote, Field, fieldErrors, StatusTabs } from "../ui";

const PAGE_SIZE = 20;

export function Customers() {
  const { slug, canEdit } = useWorkspace();
  const queries = useQueryClient();
  const [status, setStatus] = useState<Status>("active");
  const [text, setText] = useState("");
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<Customer | "new" | null>(null);
  const search = useDeferredValue(text.trim());

  const list = useQuery({
    queryKey: ["customers", slug, status, search, page],
    queryFn: ({ signal }) =>
      unwrap(
        client.GET("/api/workspaces/{workspace_slug}/customers/", {
          params: { path: { workspace_slug: slug }, query: { status, search: search || undefined, page } },
          signal,
        }),
      ),
    placeholderData: keepPreviousData,
  });
  const move = useMutation({
    mutationFn: (customer: Customer) => {
      const params = { path: { workspace_slug: slug, id: customer.id } };
      return customer.archived_at
        ? unwrap(client.POST("/api/workspaces/{workspace_slug}/customers/{id}/restore/", { params }))
        : unwrap(client.POST("/api/workspaces/{workspace_slug}/customers/{id}/archive/", { params }));
    },
    onSuccess: () => {
      if (rows.length === 1 && page > 1) setPage(page - 1);
      return refresh();
    },
  });
  const refresh = () =>
    Promise.all([
      queries.invalidateQueries({ queryKey: ["customers", slug] }),
      queries.invalidateQueries({ queryKey: ["overview", slug] }),
    ]);

  const rows = list.data?.results ?? [];
  const total = list.data?.count ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <>
      <header className="page">
        <h1>Customers</h1>
        {canEdit && (
          <button className="primary" onClick={() => setEditing("new")}>
            Add customer
          </button>
        )}
      </header>
      <div className="toolbar">
        <input
          type="search"
          aria-label="Search customers"
          placeholder="Search name, email or company"
          value={text}
          onChange={(e) => (setText(e.target.value), setPage(1))}
        />
        <StatusTabs value={status} options={["active", "archived"]} onChange={(s) => (setStatus(s), setPage(1))} />
      </div>
      <ErrorNote error={list.error ?? move.error} />
      {list.isPending && <p className="muted">Loading…</p>}
      {list.data && rows.length === 0 && (
        <p className="empty">
          {search ? `No ${status} customers match “${search}”.` : `There are no ${status} customers.`}
        </p>
      )}
      {rows.length > 0 && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Email</th>
                <th>Company</th>
                {canEdit && <th className="end">Actions</th>}
              </tr>
            </thead>
            <tbody>
              {rows.map((customer) => (
                <tr key={customer.id}>
                  <td>
                    <strong>{customer.name}</strong>
                  </td>
                  <td>{customer.email}</td>
                  <td>{customer.company || <span className="muted">None</span>}</td>
                  {canEdit && (
                    <td className="end">
                      <button onClick={() => setEditing(customer)} aria-label={`Edit ${customer.name}`}>
                        Edit
                      </button>
                      <button
                        onClick={() => move.mutate(customer)}
                        disabled={move.isPending}
                        aria-label={`${customer.archived_at ? "Restore" : "Archive"} ${customer.name}`}
                      >
                        {customer.archived_at ? "Restore" : "Archive"}
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {pages > 1 && (
        <nav className="pager" aria-label="Pages">
          <button disabled={page === 1} onClick={() => setPage(page - 1)}>
            Previous
          </button>
          <span>
            Page {page} of {pages}, {total} customers
          </span>
          <button disabled={page >= pages} onClick={() => setPage(page + 1)}>
            Next
          </button>
        </nav>
      )}
      {editing && (
        <CustomerForm
          customer={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={() => (setEditing(null), refresh())}
        />
      )}
    </>
  );
}

function CustomerForm(props: { customer: Customer | null; onClose: () => void; onSaved: () => void }) {
  const { customer, onClose, onSaved } = props;
  const { slug } = useWorkspace();
  const save = useMutation({
    mutationFn: (body: CustomerInput) =>
      customer
        ? unwrap(
            client.PATCH("/api/workspaces/{workspace_slug}/customers/{id}/", {
              params: { path: { workspace_slug: slug, id: customer.id } },
              body,
            }),
          )
        : unwrap(
            client.POST("/api/workspaces/{workspace_slug}/customers/", {
              params: { path: { workspace_slug: slug } },
              body,
            }),
          ),
    onSuccess: onSaved,
  });
  const errors = fieldErrors(save.error);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const read = (name: string) => String(form.get(name) ?? "");
    save.mutate({ name: read("name"), email: read("email"), company: read("company"), notes: read("notes") });
  }
  return (
    <Dialog title={customer ? "Edit customer" : "Add customer"} onClose={onClose}>
      <form onSubmit={submit}>
        <Field label="Name" error={errors.name}>
          {(p) => <input {...p} name="name" defaultValue={customer?.name} maxLength={120} required />}
        </Field>
        <Field label="Email" error={errors.email}>
          {(p) => <input {...p} name="email" type="email" defaultValue={customer?.email} required />}
        </Field>
        <Field label="Company (optional)" error={errors.company}>
          {(p) => <input {...p} name="company" defaultValue={customer?.company} maxLength={120} />}
        </Field>
        <Field label="Notes (optional)" error={errors.notes}>
          {(p) => <textarea {...p} name="notes" defaultValue={customer?.notes} maxLength={1000} rows={3} />}
        </Field>
        <ErrorNote error={save.error} known={["name", "email", "company", "notes"]} />
        <footer>
          <button type="button" onClick={onClose}>
            Cancel
          </button>
          <button className="primary" disabled={save.isPending}>
            {customer ? "Save changes" : "Add customer"}
          </button>
        </footer>
      </form>
    </Dialog>
  );
}
