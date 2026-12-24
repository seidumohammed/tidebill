import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useDeferredValue, useState, type FormEvent } from "react";
import { client, unwrap, type Plan, type Subscription } from "../api";
import { formatDay } from "../dates";
import { formatMoney } from "../money";
import { useWorkspace } from "../session";
import { Dialog, ErrorNote, Field, fieldErrors, Pager, StatusTabs } from "../ui";

const price = (plan: Plan) => `${formatMoney(plan.amount_minor, plan.currency)} per ${plan.interval}`;

function whatHappensNext(item: Subscription): string {
  if (item.ended_on) return `Ended ${formatDay(item.ended_on)}`;
  const date = formatDay(item.current_period_end);
  if (item.cancel_at_period_end) return `Ends ${date}`;
  if (item.scheduled_plan) return `Moves to ${item.scheduled_plan.name} on ${date}`;
  return item.status === "trialing" ? `First invoice ${date}` : `Renews ${date}`;
}

function StatusBadge({ item }: { item: Subscription }) {
  if (item.status === "cancelled") return <span className="badge">Cancelled</span>;
  if (item.cancel_at_period_end) return <span className="badge warn">Cancelling</span>;
  return item.status === "trialing" ? (
    <span className="badge info">In trial</span>
  ) : (
    <span className="badge good">Active</span>
  );
}

/** Subscription changes also create invoices and activity, so all three are loaded again. */
function useRefreshBilling() {
  const { slug } = useWorkspace();
  const queries = useQueryClient();
  return () =>
    Promise.all(["subscriptions", "invoices", "overview"].map((k) => queries.invalidateQueries({ queryKey: [k, slug] })));
}

export function Subscriptions() {
  const { slug, canEdit } = useWorkspace();
  const [status, setStatus] = useState<"live" | "cancelled">("live");
  const [text, setText] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<Subscription | "new" | null>(null);
  const search = useDeferredValue(text.trim());
  const list = useQuery({
    queryKey: ["subscriptions", slug, status, search, page],
    queryFn: ({ signal }) =>
      unwrap(
        client.GET("/api/workspaces/{workspace_slug}/subscriptions/", {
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
        <h1>Subscriptions</h1>
        {canEdit && (
          <button className="primary" onClick={() => setOpen("new")}>
            Start subscription
          </button>
        )}
      </header>
      <div className="toolbar">
        <input
          type="search"
          aria-label="Search subscriptions"
          placeholder="Search customer or plan"
          value={text}
          onChange={(e) => (setText(e.target.value), setPage(1))}
        />
        <StatusTabs value={status} options={["live", "cancelled"]} onChange={(s) => (setStatus(s), setPage(1))} />
      </div>
      <ErrorNote error={list.error} />
      {list.isPending && <p className="muted">Loading…</p>}
      {list.data && rows.length === 0 && (
        <p className="empty">
          {search ? `No ${status} subscriptions match “${search}”.` : `There are no ${status} subscriptions.`}
        </p>
      )}
      {rows.length > 0 && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Customer</th>
                <th>Plan</th>
                <th>Status</th>
                <th>Next</th>
                {canEdit && status === "live" && <th className="end">Actions</th>}
              </tr>
            </thead>
            <tbody>
              {rows.map((item) => (
                <tr key={item.id}>
                  <td>
                    <strong>{item.customer.name}</strong>
                  </td>
                  <td>
                    {item.plan.name}
                    <small className="muted block">{price(item.plan)}</small>
                  </td>
                  <td>
                    <StatusBadge item={item} />
                  </td>
                  <td>{whatHappensNext(item)}</td>
                  {canEdit && status === "live" && (
                    <td className="end">
                      <button onClick={() => setOpen(item)} aria-label={`Manage ${item.customer.name}'s subscription`}>
                        Manage
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Pager page={page} total={list.data?.count ?? 0} noun="subscriptions" onChange={setPage} />
      {open === "new" && <StartForm onClose={() => setOpen(null)} />}
      {open && open !== "new" && <Manage item={open} onClose={() => setOpen(null)} />}
    </>
  );
}

function useActivePlans() {
  const { slug } = useWorkspace();
  return useQuery({
    queryKey: ["plans", slug, "choices"],
    queryFn: () =>
      unwrap(
        client.GET("/api/workspaces/{workspace_slug}/plans/", {
          params: { path: { workspace_slug: slug }, query: { status: "active", page_size: 100 } },
        }),
      ),
  });
}

function StartForm({ onClose }: { onClose: () => void }) {
  const { slug } = useWorkspace();
  const refresh = useRefreshBilling();
  const plans = useActivePlans();
  const [text, setText] = useState("");
  const [customer, setCustomer] = useState("");
  const [planId, setPlanId] = useState("");
  const search = useDeferredValue(text.trim());
  const customers = useQuery({
    queryKey: ["customers", slug, "choices", search],
    queryFn: ({ signal }) =>
      unwrap(
        client.GET("/api/workspaces/{workspace_slug}/customers/", {
          params: { path: { workspace_slug: slug }, query: { status: "active", search: search || undefined } },
          signal,
        }),
      ),
    placeholderData: keepPreviousData,
  });
  const start = useMutation({
    mutationFn: (body: { customer: string; plan: string }) =>
      unwrap(
        client.POST("/api/workspaces/{workspace_slug}/subscriptions/", {
          params: { path: { workspace_slug: slug } },
          body,
        }),
      ),
    onSuccess: () => (onClose(), refresh()),
  });
  const errors = fieldErrors(start.error);
  const matches = customers.data?.results ?? [];
  const plan = plans.data?.results.find((item) => item.id === planId);
  function submit(event: FormEvent) {
    event.preventDefault();
    start.mutate({ customer, plan: planId });
  }
  return (
    <Dialog title="Start subscription" onClose={onClose}>
      <form onSubmit={submit}>
        <Field label="Find customer">
          {(p) => (
            <input
              {...p}
              type="search"
              placeholder="Type a name or email"
              value={text}
              onChange={(e) => (setText(e.target.value), setCustomer(""))}
              onKeyDown={(e) => e.key === "Enter" && e.preventDefault()}
            />
          )}
        </Field>
        <Field
          label="Customer"
          error={errors.customer}
          hint={
            customers.data && matches.length < customers.data.count
              ? `Showing ${matches.length} of ${customers.data.count}. Type above to narrow the list.`
              : undefined
          }
        >
          {(p) => (
            <select {...p} value={customer} onChange={(e) => setCustomer(e.target.value)} required>
              <option value="">{matches.length ? "Choose a customer" : "No customers match"}</option>
              {matches.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}, {item.email}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Plan" error={errors.plan}>
          {(p) => (
            <select {...p} value={planId} onChange={(e) => setPlanId(e.target.value)} required>
              <option value="">Choose a plan</option>
              {plans.data?.results.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}, {price(item)}
                </option>
              ))}
            </select>
          )}
        </Field>
        {plan && (
          <p className="note">
            {plan.trial_days
              ? `Starts with a ${plan.trial_days}-day free trial. The first invoice is issued when it ends.`
              : `An invoice for ${formatMoney(plan.amount_minor, plan.currency)} is issued today.`}
          </p>
        )}
        <ErrorNote error={start.error ?? plans.error ?? customers.error} known={["customer", "plan"]} />
        <footer>
          <button type="button" onClick={onClose}>
            Close
          </button>
          <button className="primary" disabled={start.isPending}>
            Start subscription
          </button>
        </footer>
      </form>
    </Dialog>
  );
}

type Action = { kind: "change"; plan: string } | { kind: "cancel"; immediately: boolean } | { kind: "resume" };

function Manage({ item, onClose }: { item: Subscription; onClose: () => void }) {
  const { slug } = useWorkspace();
  const refresh = useRefreshBilling();
  const plans = useActivePlans();
  const [planId, setPlanId] = useState("");
  const [endingNow, setEndingNow] = useState(false);
  const act = useMutation({
    mutationFn: (action: Action) => {
      const params = { path: { workspace_slug: slug, id: item.id } };
      if (action.kind === "change")
        return unwrap(
          client.POST("/api/workspaces/{workspace_slug}/subscriptions/{id}/change-plan/", {
            params,
            body: { plan: action.plan },
          }),
        );
      if (action.kind === "cancel")
        return unwrap(
          client.POST("/api/workspaces/{workspace_slug}/subscriptions/{id}/cancel/", {
            params,
            body: { immediately: action.immediately },
          }),
        );
      return unwrap(client.POST("/api/workspaces/{workspace_slug}/subscriptions/{id}/resume/", { params }));
    },
    onSuccess: () => (onClose(), refresh()),
  });
  const next = item.scheduled_plan ?? item.plan;
  const choices = plans.data?.results.filter((p) => p.id !== next.id && p.currency === item.plan.currency) ?? [];
  const end = formatDay(item.current_period_end);
  return (
    <Dialog title={item.customer.name} onClose={onClose}>
      <div className="stack">
        <p>
          {item.plan.name}, {price(item.plan)}. {whatHappensNext(item)}.
        </p>
        <ErrorNote error={act.error ?? plans.error} />
        {item.cancel_at_period_end ? (
          <button className="primary" disabled={act.isPending} onClick={() => act.mutate({ kind: "resume" })}>
            Keep subscription
          </button>
        ) : (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              act.mutate({ kind: "change", plan: planId });
            }}
          >
            <Field
              label="Change plan"
              hint={
                item.status === "trialing"
                  ? "Changes now. The trial keeps its end date."
                  : `Changes on ${end}, when the current period ends.`
              }
            >
              {(p) => (
                <select {...p} value={planId} onChange={(e) => setPlanId(e.target.value)} required>
                  <option value="">Choose a plan</option>
                  {choices.map((plan) => (
                    <option key={plan.id} value={plan.id}>
                      {plan.name}, {price(plan)}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <button disabled={act.isPending || !planId}>Change plan</button>
          </form>
        )}
        <section className="danger">
          <h3>Cancel</h3>
          {endingNow ? (
            <>
              <p>
                This ends the subscription today and cannot be undone. Existing invoices are not refunded or voided.
              </p>
              <div className="actions">
                <button onClick={() => setEndingNow(false)}>Go back</button>
                <button
                  className="destructive"
                  disabled={act.isPending}
                  onClick={() => act.mutate({ kind: "cancel", immediately: true })}
                >
                  End subscription today
                </button>
              </div>
            </>
          ) : (
            <div className="actions">
              {!item.cancel_at_period_end && (
                <button disabled={act.isPending} onClick={() => act.mutate({ kind: "cancel", immediately: false })}>
                  Cancel on {end}
                </button>
              )}
              <button onClick={() => setEndingNow(true)}>Cancel today…</button>
            </div>
          )}
        </section>
      </div>
    </Dialog>
  );
}
