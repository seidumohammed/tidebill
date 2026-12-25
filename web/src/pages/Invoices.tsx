import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useDeferredValue, useState } from "react";
import { client, unwrap, type Invoice, type InvoiceEmail } from "../api";
import { formatDay, formatMoment } from "../dates";
import { formatMoney } from "../money";
import { useWorkspace } from "../session";
import { Dialog, ErrorNote, Pager, StatusTabs } from "../ui";
import { Payments } from "./Payments";

function StatusBadge({ invoice }: { invoice: Invoice }) {
  if (invoice.is_overdue) return <span className="badge bad">Overdue</span>;
  if (invoice.refunded_minor > 0)
    return (
      <span className="badge warn">{invoice.refunded_minor < invoice.total_minor ? "Part refunded" : "Refunded"}</span>
    );
  if (invoice.status === "paid") return <span className="badge good">Paid</span>;
  return invoice.status === "void" ? <span className="badge">Void</span> : <span className="badge info">Open</span>;
}

export function Invoices() {
  const { slug } = useWorkspace();
  const [status, setStatus] = useState<"all" | "open" | "paid" | "void">("all");
  const [text, setText] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<Invoice | null>(null);
  const search = useDeferredValue(text.trim());
  const list = useQuery({
    queryKey: ["invoices", slug, status, search, page],
    queryFn: ({ signal }) =>
      unwrap(
        client.GET("/api/workspaces/{workspace_slug}/invoices/", {
          params: { path: { workspace_slug: slug }, query: { status, search: search || undefined, page } },
          signal,
        }),
      ),
    placeholderData: keepPreviousData,
  });
  const rows = list.data?.results ?? [];
  return (
    <>
      <header className="page">
        <h1>Invoices</h1>
        {rows.length > 0 && (
          <a
            className="button"
            href={`/api/workspaces/${slug}/invoices/export/?${new URLSearchParams({ status, search })}`}
            download
          >
            Download CSV
          </a>
        )}
      </header>
      <div className="toolbar">
        <input
          type="search"
          aria-label="Search invoices"
          placeholder="Search customer name or email"
          value={text}
          onChange={(e) => (setText(e.target.value), setPage(1))}
        />
        <StatusTabs
          value={status}
          options={["all", "open", "paid", "void"]}
          onChange={(s) => (setStatus(s), setPage(1))}
        />
      </div>
      <ErrorNote error={list.error} />
      {list.isPending && <p className="muted">Loading…</p>}
      {list.data && rows.length === 0 && (
        <p className="empty">
          {search || status !== "all"
            ? "No invoices match."
            : "There are no invoices yet. They are created when a subscription starts or renews."}
        </p>
      )}
      {rows.length > 0 && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Number</th>
                <th>Customer</th>
                <th>Issued</th>
                <th>Due</th>
                <th>Status</th>
                <th className="end">Total</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((invoice) => (
                <tr key={invoice.id}>
                  <td>
                    <button className="link" onClick={() => setOpen(invoice)}>
                      {invoice.number}
                    </button>
                  </td>
                  <td>{invoice.customer_name}</td>
                  <td className="nowrap">{formatDay(invoice.issued_on)}</td>
                  <td className="nowrap">{formatDay(invoice.due_on)}</td>
                  <td>
                    <StatusBadge invoice={invoice} />
                  </td>
                  <td className="end figure">{formatMoney(invoice.total_minor, invoice.currency)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Pager page={page} total={list.data?.count ?? 0} noun="invoices" onChange={setPage} />
      {open && <InvoiceDetails invoice={open} onChange={setOpen} onClose={() => setOpen(null)} />}
    </>
  );
}

const EMAIL_KIND: Record<InvoiceEmail["kind"], string> = {
  invoice: "Invoice",
  reminder_1: "First reminder",
  reminder_7: "Second reminder",
  reminder_14: "Final reminder",
  copy: "Copy",
  invitation: "Invitation",
  sign_up: "Sign-up link",
  reset: "Password reset",
};

function emailStatus(email: InvoiceEmail) {
  if (email.status === "sent" && email.sent_at) return `Sent ${formatMoment(email.sent_at)}`;
  if (email.status === "failed") return "Not delivered";
  if (email.status === "skipped") return "No longer needed";
  return "Waiting to send";
}

type DetailsProps = { invoice: Invoice; onChange: (invoice: Invoice) => void; onClose: () => void };

function InvoiceDetails({ invoice, onChange, onClose }: DetailsProps) {
  const { slug, canEdit } = useWorkspace();
  const queries = useQueryClient();
  const [voiding, setVoiding] = useState(false);
  const close = useMutation({
    mutationFn: (action: "paid" | "void") => {
      const params = { path: { workspace_slug: slug, id: invoice.id } };
      return action === "paid"
        ? unwrap(client.POST("/api/workspaces/{workspace_slug}/invoices/{id}/mark-paid/", { params }))
        : unwrap(client.POST("/api/workspaces/{workspace_slug}/invoices/{id}/void/", { params }));
    },
    onSuccess: () => {
      onClose();
      return Promise.all(["invoices", "overview"].map((k) => queries.invalidateQueries({ queryKey: [k, slug] })));
    },
  });
  const send = useMutation({
    mutationFn: () =>
      unwrap(
        client.POST("/api/workspaces/{workspace_slug}/invoices/{id}/send/", {
          params: { path: { workspace_slug: slug, id: invoice.id } },
        }),
      ),
    onSuccess: (updated) => {
      onChange(updated);
      return Promise.all(["invoices", "overview"].map((k) => queries.invalidateQueries({ queryKey: [k, slug] })));
    },
  });
  const waiting = invoice.emails.some((email) => email.status === "queued");
  return (
    <Dialog title={invoice.number} onClose={onClose}>
      <div className="stack">
        <p>
          <strong>{invoice.customer_name}</strong>
          <span className="muted block">{invoice.customer_email}</span>
        </p>
        <p>
          <StatusBadge invoice={invoice} /> Issued {formatDay(invoice.issued_on)}, due {formatDay(invoice.due_on)}
        </p>
        <table className="lines">
          <tbody>
            {invoice.lines.map((line) => (
              <tr key={line.id}>
                <td>{line.description}</td>
                <td className="end figure">{formatMoney(line.amount_minor, invoice.currency)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row">Total</th>
              <td className="end figure">{formatMoney(invoice.total_minor, invoice.currency)}</td>
            </tr>
          </tfoot>
        </table>
        <p>
          <a href={`/api/workspaces/${slug}/invoices/${invoice.id}/pdf/`} download>
            Download PDF
          </a>
        </p>
        <Payments invoice={invoice} onChange={onChange} />
        <section className="records">
          <h3>Emails</h3>
          {invoice.emails.length === 0 && <p className="muted">None yet.</p>}
          <ul>
            {invoice.emails.map((email) => (
              <li key={email.id}>
                <span>
                  {EMAIL_KIND[email.kind]} <span className="muted">to {email.to}</span>
                </span>
                <span className={email.status === "failed" ? "bad" : "muted"}>{emailStatus(email)}</span>
              </li>
            ))}
          </ul>
          {canEdit && invoice.status !== "void" && (
            <button disabled={waiting || send.isPending} onClick={() => send.mutate()}>
              {waiting ? "Waiting to send" : "Email a copy"}
            </button>
          )}
          <ErrorNote error={send.error} />
        </section>
        <ErrorNote error={close.error} />
        {canEdit &&
          invoice.status === "open" &&
          (voiding ? (
            <>
              <p>A void invoice no longer has to be paid. This cannot be undone.</p>
              <div className="actions">
                <button onClick={() => setVoiding(false)}>Go back</button>
                <button className="destructive" disabled={close.isPending} onClick={() => close.mutate("void")}>
                  Void invoice
                </button>
              </div>
            </>
          ) : (
            <div className="actions">
              <button onClick={() => setVoiding(true)}>Void…</button>
              <button className="primary" disabled={close.isPending} onClick={() => close.mutate("paid")}>
                Mark as paid
              </button>
            </div>
          ))}
      </div>
    </Dialog>
  );
}
