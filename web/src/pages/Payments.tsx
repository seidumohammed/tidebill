import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { client, unwrap, type Invoice, type Payment, type Refund } from "../api";
import { formatMoment } from "../dates";
import { formatMoney, parseMoney } from "../money";
import { useWorkspace } from "../session";
import { ErrorNote, Field, fieldErrors } from "../ui";

const REFUND: Record<Refund["status"], string> = {
  pending: "On its way",
  attention: "Needs help in Paystack",
  processed: "Refunded",
  failed: "Failed, nothing was sent",
};

function paymentStatus(payment: Payment) {
  if (payment.paid_at) return `Received ${formatMoment(payment.paid_at)}`;
  if (payment.status === "review") return "Does not match, check it in Paystack";
  return payment.status === "failed" ? "Not completed" : "Started, not finished";
}

type Props = { invoice: Invoice; onChange: (invoice: Invoice) => void };

/** The payments section of an invoice, with refunds and the link to send to the customer. */
export function Payments({ invoice, onChange }: Props) {
  const { canEdit } = useWorkspace();
  const [refunding, setRefunding] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const { pay_url: link, currency } = invoice;
  return (
    <section className="records">
      <h3>Payments</h3>
      {invoice.payments.length === 0 && <p className="muted">None yet.</p>}
      <ul>
        {invoice.payments.map((payment) => (
          <li key={payment.id}>
            <span>
              {formatMoney(payment.amount_minor, currency)}{" "}
              <span className="muted">{payment.method === "paystack" ? "with Paystack" : "recorded by hand"}</span>
            </span>
            <span className={payment.status === "review" ? "bad" : "muted"}>{paymentStatus(payment)}</span>
            {payment.is_extra && (
              <span className="bad wide">Extra payment. The invoice was already closed, so this is owed back.</span>
            )}
            {payment.refunds.map((refund) => (
              <span key={refund.id} className="refund">
                <span>
                  Refund of {formatMoney(refund.amount_minor, currency)} <span className="muted">{refund.reason}</span>
                </span>
                <span className={["failed", "attention"].includes(refund.status) ? "bad" : "muted"}>
                  {REFUND[refund.status]}
                </span>
              </span>
            ))}
            {canEdit && payment.refundable_minor > 0 && refunding !== payment.id && (
              <button onClick={() => setRefunding(payment.id)}>Refund…</button>
            )}
            {refunding === payment.id && (
              <RefundForm
                invoice={invoice}
                payment={payment}
                onCancel={() => setRefunding(null)}
                onSaved={(updated) => (setRefunding(null), onChange(updated))}
              />
            )}
          </li>
        ))}
      </ul>
      {link && (
        <p className="actions start">
          <button onClick={() => navigator.clipboard.writeText(link).then(() => setCopied(true))}>
            {copied ? "Payment link copied" : "Copy payment link"}
          </button>
          <a href={link} target="_blank" rel="noreferrer">
            Open payment page
          </a>
        </p>
      )}
    </section>
  );
}

type FormProps = {
  invoice: Invoice;
  payment: Payment;
  onCancel: () => void;
  onSaved: (invoice: Invoice) => void;
};

function RefundForm({ invoice, payment, onCancel, onSaved }: FormProps) {
  const { slug } = useWorkspace();
  const queries = useQueryClient();
  // One id for this form, so pressing the button again after a lost connection cannot refund twice.
  const [requestId] = useState(() => crypto.randomUUID());
  const [amountError, setAmountError] = useState<string>();
  const left = formatMoney(payment.refundable_minor, invoice.currency);
  const save = useMutation({
    mutationFn: (values: { amount_minor: number; reason: string }) =>
      unwrap(
        client.POST("/api/workspaces/{workspace_slug}/invoices/{id}/refund/", {
          params: { path: { workspace_slug: slug, id: invoice.id } },
          body: { ...values, payment: payment.id, request_id: requestId },
        }),
      ),
    onSuccess: (updated) => {
      onSaved(updated);
      return Promise.all(["invoices", "overview"].map((k) => queries.invalidateQueries({ queryKey: [k, slug] })));
    },
  });
  const errors = fieldErrors(save.error);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const amount = parseMoney(String(form.get("amount")));
    const allowed = amount !== null && amount <= payment.refundable_minor;
    setAmountError(allowed ? undefined : `Enter an amount up to ${left}.`);
    if (allowed) save.mutate({ amount_minor: amount, reason: String(form.get("reason")) });
  }
  return (
    <form className="wide" onSubmit={submit}>
      <Field label="Amount to refund" error={amountError ?? errors.amount_minor} hint={`Up to ${left}.`}>
        {(p) => (
          <input
            {...p}
            name="amount"
            inputMode="decimal"
            defaultValue={(payment.refundable_minor / 100).toFixed(2)}
            required
          />
        )}
      </Field>
      <Field label="Reason" error={errors.reason} hint="Kept in your records and shown in Paystack.">
        {(p) => <input {...p} name="reason" maxLength={200} required />}
      </Field>
      <ErrorNote error={save.error} known={["amount_minor", "reason"]} />
      <div className="actions">
        <button type="button" onClick={onCancel}>
          Go back
        </button>
        <button className="destructive" disabled={save.isPending}>
          Send refund
        </button>
      </div>
    </form>
  );
}
