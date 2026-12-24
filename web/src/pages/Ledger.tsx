import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { client, unwrap, type Account, type LedgerEntry } from "../api";
import { formatDay } from "../dates";
import { formatMoney } from "../money";
import { useWorkspace } from "../session";
import { ErrorNote, Pager } from "../ui";

const ACCOUNT: Record<Account, string> = {
  receivable: "Owed by customers",
  paystack: "Paystack balance",
  outside: "Received outside Tidebill",
  customer_credit: "Owed back to customers",
  revenue: "Revenue",
  refunds: "Refunds",
  fees: "Payment fees",
};
const KIND: Record<LedgerEntry["kind"], string> = {
  invoice_issued: "Invoice issued",
  invoice_voided: "Invoice voided",
  payment_received: "Payment received",
  payment_refunded: "Payment refunded",
};

/** Debits are stored as positive amounts and credits as negative ones. */
function Sides({ amount, currency }: { amount: number; currency: string }) {
  return (
    <>
      <td className="end figure">{amount > 0 && formatMoney(amount, currency)}</td>
      <td className="end figure">{amount < 0 && formatMoney(-amount, currency)}</td>
    </>
  );
}

export function Ledger() {
  const { slug } = useWorkspace();
  const [page, setPage] = useState(1);
  const path = { workspace_slug: slug };
  const balances = useQuery({
    queryKey: ["ledger", slug, "balances"],
    queryFn: () => unwrap(client.GET("/api/workspaces/{workspace_slug}/ledger/balances/", { params: { path } })),
    staleTime: 0,
  });
  const entries = useQuery({
    queryKey: ["ledger", slug, "entries", page],
    queryFn: () =>
      unwrap(client.GET("/api/workspaces/{workspace_slug}/ledger/", { params: { path, query: { page } } })),
    placeholderData: keepPreviousData,
    staleTime: 0,
  });
  const rows = balances.data ?? [];
  const currencies = [...new Set(rows.map((row) => row.currency))];
  return (
    <>
      <header className="page">
        <h1>Ledger</h1>
      </header>
      <p className="muted">
        Every movement of money is written twice, once as a debit and once as a credit, so the two sides must always
        match. Entries are never changed or deleted.
      </p>
      <ErrorNote error={balances.error ?? entries.error} />
      {(balances.isPending || entries.isPending) && <p className="muted">Loading…</p>}
      {entries.data?.count === 0 && <p className="empty">Entries appear here when the first invoice is issued.</p>}
      {currencies.map((currency) => {
        const own = rows.filter((row) => row.currency === currency);
        const total = own.reduce((sum, row) => sum + Math.max(row.balance_minor, 0), 0);
        const credit = own.reduce((sum, row) => sum - Math.min(row.balance_minor, 0), 0);
        return (
          <section key={currency} className="scroll">
            <table>
              <caption>Balances in {currency}</caption>
              <thead>
                <tr>
                  <th>Account</th>
                  <th className="end">Debit</th>
                  <th className="end">Credit</th>
                </tr>
              </thead>
              <tbody>
                {own.map((row) => (
                  <tr key={row.account}>
                    <td>{ACCOUNT[row.account]}</td>
                    <Sides amount={row.balance_minor} currency={currency} />
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr>
                  <th scope="row">Total</th>
                  <td className="end figure">{formatMoney(total, currency)}</td>
                  <td className="end figure">{formatMoney(credit, currency)}</td>
                </tr>
              </tfoot>
            </table>
          </section>
        );
      })}
      {!!entries.data?.count && (
        <section className="scroll">
          <table>
            <caption>Entries, newest first</caption>
            <thead>
              <tr>
                <th>Date</th>
                <th>Entry</th>
                <th>Account</th>
                <th className="end">Debit</th>
                <th className="end">Credit</th>
              </tr>
            </thead>
            {entries.data.results.map((entry) => (
              <tbody key={entry.id}>
                {entry.postings.map((posting, line) => (
                  <tr key={posting.account}>
                    {line === 0 && (
                      <>
                        <td className="nowrap" rowSpan={entry.postings.length}>
                          {formatDay(entry.entry_date)}
                        </td>
                        <td rowSpan={entry.postings.length}>
                          {KIND[entry.kind]} <span className="muted block">{entry.invoice}</span>
                        </td>
                      </>
                    )}
                    <td>{ACCOUNT[posting.account]}</td>
                    <Sides amount={posting.amount_minor} currency={entry.currency} />
                  </tr>
                ))}
              </tbody>
            ))}
          </table>
        </section>
      )}
      <Pager page={page} total={entries.data?.count ?? 0} noun="entries" onChange={setPage} />
    </>
  );
}
