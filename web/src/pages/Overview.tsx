import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { client, unwrap } from "../api";
import { formatMoney } from "../money";
import { useWorkspace } from "../session";
import { ErrorNote } from "../ui";

const when = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short" });

/** "customer.created" becomes "created customer". */
const describe = (action: string) => action.split(".").reverse().join(" ").replaceAll("_", " ");

export function Overview() {
  const { slug, name, canEdit } = useWorkspace();
  const overview = useQuery({
    queryKey: ["overview", slug],
    queryFn: () =>
      unwrap(client.GET("/api/workspaces/{workspace_slug}/overview/", { params: { path: { workspace_slug: slug } } })),
  });
  const data = overview.data;
  return (
    <>
      <header className="page">
        <h1>{name}</h1>
      </header>
      <ErrorNote error={overview.error} />
      {overview.isPending && <p className="muted">Loading…</p>}
      {data && (
        <>
          <dl className="figures">
            <div>
              <dt>Active customers</dt>
              <dd>{data.active_customers}</dd>
            </div>
            <div>
              <dt>Live subscriptions</dt>
              <dd>{data.live_subscriptions}</dd>
            </div>
            <div>
              <dt>Active plans</dt>
              <dd>{data.active_plans}</dd>
            </div>
            {data.amounts_due.length === 0 && (
              <div>
                <dt>Waiting to be paid</dt>
                <dd>None</dd>
              </div>
            )}
            {data.amounts_due.map((due) => (
              <div key={due.currency}>
                <dt>
                  Waiting to be paid, {due.invoices} {due.invoices === 1 ? "invoice" : "invoices"}
                </dt>
                <dd>{formatMoney(due.total_minor, due.currency)}</dd>
              </div>
            ))}
          </dl>
          {canEdit && data.active_plans === 0 && (
            <p className="note">
              Start by <Link to="plans">creating your first plan</Link>.
            </p>
          )}
          <h2>Recent activity</h2>
          <ol className="activity">
            {data.recent_activity.map((entry) => (
              <li key={entry.id}>
                <span>
                  {entry.actor_name} {describe(entry.action)} <strong>{entry.subject}</strong>
                </span>
                <time dateTime={entry.created_at}>{when.format(new Date(entry.created_at))}</time>
              </li>
            ))}
          </ol>
        </>
      )}
    </>
  );
}
