import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { ApiError, client, unwrap } from "../api";
import { formatDay } from "../dates";
import { formatMoney } from "../money";
import { ErrorNote } from "../ui";

const CHECKS = 3; // Paystack can need a few seconds to confirm a payment.

/** Where a customer pays an invoice. It needs no account, so nothing here may use the session. */
export function Pay() {
  const { token = "" } = useParams();
  const [search] = useSearchParams();
  const queries = useQueryClient();
  const returned = search.has("reference");
  const [checks, setChecks] = useState(0);
  const params = { path: { token } };
  const key = ["pay", token];
  const invoice = useQuery({
    queryKey: key,
    queryFn: () => unwrap(client.GET("/api/pay/{token}/", { params })),
  });
  const check = useMutation({
    mutationFn: () => unwrap(client.POST("/api/pay/{token}/check/", { params })),
    onSuccess: (updated) => queries.setQueryData(key, updated),
    onSettled: () => setChecks((done) => done + 1),
  });
  const pay = useMutation({
    mutationFn: () => unwrap(client.POST("/api/pay/{token}/checkout/", { params })),
    onSuccess: ({ url }) => window.location.assign(url),
    onError: () => invoice.refetch(),
  });
  const data = invoice.data;
  const checking = returned && data?.status === "open" && checks < CHECKS;
  const { mutate } = check;
  useEffect(() => {
    if (!checking) return;
    const timer = setTimeout(mutate, checks === 0 ? 0 : 3000);
    return () => clearTimeout(timer);
  }, [checking, checks, mutate]);

  if (invoice.isPending) return <p className="center muted">Loading…</p>;
  if (!data) {
    const missing = invoice.error instanceof ApiError && invoice.error.status === 404;
    return (
      <div className="center">
        {missing ? <p>This payment link is not valid. Check that you copied all of it.</p> : <ErrorNote error={invoice.error} />}
      </div>
    );
  }
  return (
    <main className="pay">
      <header>
        <p className="muted">{data.seller}</p>
        <h1>Invoice {data.number}</h1>
        <p>For {data.customer_name}</p>
      </header>
      <table className="lines">
        <tbody>
          {data.lines.map((line) => (
            <tr key={line.id}>
              <td>{line.description}</td>
              <td className="end figure">{formatMoney(line.amount_minor, data.currency)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row">Total</th>
            <td className="end figure">{formatMoney(data.total_minor, data.currency)}</td>
          </tr>
        </tfoot>
      </table>
      <div role="status">
        {data.status === "paid" && <p className="note success">This invoice is paid. Thank you.</p>}
        {data.status === "void" && <p className="note">This invoice was cancelled. There is nothing to pay.</p>}
        {checking && <p className="note">Checking your payment…</p>}
        {returned && data.status === "open" && !checking && (
          <p className="note">
            We have not received a payment yet. If you have paid, it will show here soon, so please do not pay again.
          </p>
        )}
      </div>
      <ErrorNote error={pay.error} />
      {data.status === "open" && !checking && (
        <>
          <p>Due {formatDay(data.due_on)}</p>
          {data.can_pay ? (
            <>
              <button className="primary large" disabled={pay.isPending || pay.isSuccess} onClick={() => pay.mutate()}>
                Pay {formatMoney(data.total_minor, data.currency)}
              </button>
              <p className="muted">You pay on Paystack's page. This is a test project, so no real money moves.</p>
            </>
          ) : (
            <p className="note">This invoice cannot be paid online. Please contact {data.seller}.</p>
          )}
        </>
      )}
    </main>
  );
}
