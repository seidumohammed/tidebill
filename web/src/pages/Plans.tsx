import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { client, unwrap, type Plan, type PlanInput, type Status } from "../api";
import { formatMoney, parseMoney } from "../money";
import { useWorkspace } from "../session";
import { Dialog, ErrorNote, Field, fieldErrors, StatusTabs } from "../ui";

const CURRENCIES: PlanInput["currency"][] = ["USD", "EUR", "GBP", "GHS", "NGN", "KES"];

export function Plans() {
  const { slug, canEdit } = useWorkspace();
  const queries = useQueryClient();
  const [status, setStatus] = useState<Status>("active");
  const [page, setPage] = useState(1);
  const [creating, setCreating] = useState(false);
  const list = useQuery({
    queryKey: ["plans", slug, status, page],
    queryFn: () =>
      unwrap(
        client.GET("/api/workspaces/{workspace_slug}/plans/", {
          params: { path: { workspace_slug: slug }, query: { status, page } },
        }),
      ),
  });
  const refresh = () =>
    Promise.all([
      queries.invalidateQueries({ queryKey: ["plans", slug] }),
      queries.invalidateQueries({ queryKey: ["overview", slug] }),
    ]);
  const move = useMutation({
    mutationFn: (plan: Plan) => {
      const params = { path: { workspace_slug: slug, id: plan.id } };
      return plan.archived_at
        ? unwrap(client.POST("/api/workspaces/{workspace_slug}/plans/{id}/restore/", { params }))
        : unwrap(client.POST("/api/workspaces/{workspace_slug}/plans/{id}/archive/", { params }));
    },
    onSuccess: () => {
      if (list.data?.results.length === 1 && page > 1) setPage(page - 1);
      return refresh();
    },
  });
  return (
    <>
      <header className="page">
        <h1>Plans</h1>
        {canEdit && (
          <button className="primary" onClick={() => setCreating(true)}>
            Create plan
          </button>
        )}
      </header>
      <div className="toolbar">
        <p className="muted">Prices are fixed once a plan exists. To change one, archive it and create a new plan.</p>
        <StatusTabs value={status} options={["active", "archived"]} onChange={(s) => (setStatus(s), setPage(1))} />
      </div>
      <ErrorNote
        error={list.error ?? move.error}
      />
      {list.isPending && <p className="muted">Loading…</p>}
      {list.data?.results.length === 0 && <p className="empty">There are no {status} plans.</p>}
      <ul className="plans">
        {list.data?.results.map((plan) => (
          <li key={plan.id}>
            <h2>{plan.name}</h2>
            <p className="price">
              {formatMoney(plan.amount_minor, plan.currency)} <small>per {plan.interval}</small>
            </p>
            <p>{plan.description}</p>
            <p className="muted">{plan.trial_days ? `${plan.trial_days}-day free trial` : "No free trial"}</p>
            {canEdit && (
              <button
                onClick={() => move.mutate(plan)}
                disabled={move.isPending}
                aria-label={`${plan.archived_at ? "Restore" : "Archive"} ${plan.name}`}
              >
                {plan.archived_at ? "Restore" : "Archive"}
              </button>
            )}
          </li>
        ))}
      </ul>
      {list.data && (page > 1 || list.data.next) && (
        <nav className="pager" aria-label="Pages">
          <button disabled={page === 1} onClick={() => setPage(page - 1)}>
            Previous
          </button>
          <span>Page {page}</span>
          <button disabled={!list.data.next} onClick={() => setPage(page + 1)}>
            Next
          </button>
        </nav>
      )}
      {creating && (
        <PlanForm onClose={() => setCreating(false)} onSaved={() => (setCreating(false), refresh())} />
      )}
    </>
  );
}

function PlanForm({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const { slug } = useWorkspace();
  const [priceError, setPriceError] = useState<string>();
  const save = useMutation({
    mutationFn: (body: PlanInput) =>
      unwrap(
        client.POST("/api/workspaces/{workspace_slug}/plans/", { params: { path: { workspace_slug: slug } }, body }),
      ),
    onSuccess: onSaved,
  });
  const errors = fieldErrors(save.error);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const read = (name: string) => String(form.get(name) ?? "");
    const amount = parseMoney(read("price"));
    setPriceError(amount === null ? "Enter a price above zero, such as 49 or 49.90." : undefined);
    if (amount === null) return;
    save.mutate({
      name: read("name"),
      description: read("description"),
      amount_minor: amount,
      currency: read("currency") as PlanInput["currency"],
      interval: read("interval") as PlanInput["interval"],
      trial_days: Number(read("trial_days")),
    });
  }
  return (
    <Dialog title="Create plan" onClose={onClose}>
      <form onSubmit={submit}>
        <Field label="Name" error={errors.name}>
          {(p) => <input {...p} name="name" maxLength={80} required />}
        </Field>
        <Field label="Description (optional)" error={errors.description}>
          {(p) => <input {...p} name="description" maxLength={200} />}
        </Field>
        <div className="row">
          <Field label="Price" error={priceError ?? errors.amount_minor}>
            {(p) => <input {...p} name="price" inputMode="decimal" placeholder="49.00" required />}
          </Field>
          <Field label="Currency" error={errors.currency}>
            {(p) => (
              <select {...p} name="currency">
                {CURRENCIES.map((code) => (
                  <option key={code}>{code}</option>
                ))}
              </select>
            )}
          </Field>
        </div>
        <div className="row">
          <Field label="Billed" error={errors.interval}>
            {(p) => (
              <select {...p} name="interval">
                <option value="month">Monthly</option>
                <option value="year">Yearly</option>
              </select>
            )}
          </Field>
          <Field label="Free trial (days)" error={errors.trial_days}>
            {(p) => <input {...p} name="trial_days" type="number" min={0} max={90} defaultValue={0} required />}
          </Field>
        </div>
        <ErrorNote
          error={save.error}
          known={["name", "description", "amount_minor", "currency", "interval", "trial_days"]}
        />
        <footer>
          <button type="button" onClick={onClose}>
            Cancel
          </button>
          <button className="primary" disabled={save.isPending}>
            Create plan
          </button>
        </footer>
      </form>
    </Dialog>
  );
}
