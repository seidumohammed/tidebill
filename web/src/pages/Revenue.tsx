import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { client, unwrap, type RevenueMonth } from "../api";
import { GainLossChart, LineChart } from "../Charts";
import { formatMonth } from "../dates";
import { formatMoney, formatShortMoney } from "../money";
import { useWorkspace } from "../session";
import { ErrorNote, StatusTabs } from "../ui";

const RANGES = ["6 months", "12 months", "24 months"] as const;
const COLUMNS = [
  ["Start", "opening_minor"],
  ["New", "new_minor"],
  ["Returned", "returning_minor"],
  ["Upgrades", "increased_minor"],
  ["Downgrades", "decreased_minor"],
  ["Lost", "lost_minor"],
  ["End", "closing_minor"],
] as const;

const people = (count: number) => `${count} ${count === 1 ? "customer" : "customers"}`;
const gained = (month: RevenueMonth) => month.new_minor + month.returning_minor + month.increased_minor;
const lost = (month: RevenueMonth) => month.decreased_minor + month.lost_minor;

export function Revenue() {
  const { slug } = useWorkspace();
  const [range, setRange] = useState<(typeof RANGES)[number]>("12 months");
  const [chosen, setChosen] = useState("");
  const months = parseInt(range) as 6 | 12 | 24;
  const revenue = useQuery({
    queryKey: ["revenue", slug, months],
    queryFn: () =>
      unwrap(
        client.GET("/api/workspaces/{workspace_slug}/revenue/", {
          params: { path: { workspace_slug: slug }, query: { months } },
        }),
      ),
    placeholderData: keepPreviousData,
    staleTime: 0,
  });
  const sections = revenue.data?.currencies ?? [];
  const section = sections.find((item) => item.currency === chosen) ?? sections[0];
  return (
    <>
      <header className="page">
        <h1>Revenue</h1>
        {section && (
          <a className="button" href={`/api/workspaces/${slug}/revenue/export/?months=${months}`} download>
            Download CSV
          </a>
        )}
      </header>
      <ErrorNote error={revenue.error} />
      {revenue.isPending && <p className="muted">Loading…</p>}
      {revenue.data && !section && (
        <p className="empty">Figures appear here once the first customer starts paying for a plan.</p>
      )}
      {section && (
        <>
          <div className="toolbar">
            <StatusTabs value={range} options={RANGES} onChange={setRange} />
            {sections.length > 1 && (
              <StatusTabs
                value={section.currency}
                options={sections.map((item) => item.currency)}
                onChange={setChosen}
              />
            )}
          </div>
          <div className="stack wide" style={revenue.isPlaceholderData ? { opacity: 0.55 } : undefined}>
            <Figures months={section.months} currency={section.currency} />
            <Plans plans={section.plans} currency={section.currency} />
            <Table months={section.months} currency={section.currency} />
          </div>
        </>
      )}
    </>
  );
}

function Figures({ months, currency }: { months: RevenueMonth[]; currency: string }) {
  const money = (minor: number) => formatMoney(minor, currency);
  const now = months.at(-1)!;
  const heading = (i: number) => formatMonth(months[i]!.month) + (i === months.length - 1 ? ", so far" : "");
  const change = now.closing_minor - now.opening_minor;
  const common = {
    labels: months.map((month) => formatMonth(month.month, "short")),
    axis: (minor: number) => formatShortMoney(minor, currency),
  };
  return (
    <>
      <dl className="figures">
        <div>
          <dt>
            Monthly recurring revenue{change !== 0 && `, ${change > 0 ? "up" : "down"} ${money(Math.abs(change))} this month`}
          </dt>
          <dd>{money(now.closing_minor)}</dd>
        </div>
        <div>
          <dt>Paying customers</dt>
          <dd>{now.customers_closing}</dd>
        </div>
        <div>
          <dt>
            Customers lost this month
            {!!now.lost_percent && `, ${now.lost_percent}%`}
          </dt>
          <dd>{now.customers_lost}</dd>
        </div>
        <div>
          <dt>Received this month, after refunds</dt>
          <dd>{money(now.received_minor)}</dd>
        </div>
      </dl>
      <div className="charts">
        <LineChart
          {...common}
          title="Monthly recurring revenue"
          note="At the end of each month. A yearly price counts as one twelfth."
          values={months.map((month) => month.closing_minor)}
          label={money(now.closing_minor)}
          readout={(i) => ({
            heading: heading(i),
            rows: [
              { value: money(months[i]!.closing_minor), name: "a month" },
              { value: people(months[i]!.customers_closing), name: "" },
            ],
          })}
        />
        <GainLossChart
          {...common}
          title="What changed"
          note="New, returning and upgraded customers above the line. Cancelled and downgraded below."
          gains={months.map(gained)}
          losses={months.map(lost)}
          readout={(i) => ({
            heading: heading(i),
            rows: [
              { value: money(gained(months[i]!)), name: "gained", swatch: "up" },
              { value: money(-lost(months[i]!)), name: "lost", swatch: "down" },
              { value: people(months[i]!.customers_lost), name: "left" },
            ],
          })}
        />
      </div>
    </>
  );
}

type PlanRow = { plan: string; customers: number; monthly_minor: number };

function Plans({ plans, currency }: { plans: PlanRow[]; currency: string }) {
  const most = Math.max(...plans.map((plan) => plan.monthly_minor), 1);
  return (
    <section className="chart">
      <h2>Monthly revenue by plan, today</h2>
      {plans.length === 0 && <p className="muted">Nobody is paying at the moment.</p>}
      <ul className="bars">
        {plans.map((plan, index) => (
          <li key={index}>
            <span>
              {plan.plan} <small className="muted">{people(plan.customers)}</small>
            </span>
            <span className="track">
              <i className="up" style={{ width: `${(100 * plan.monthly_minor) / most}%` }} />
              <strong>{formatMoney(plan.monthly_minor, currency)}</strong>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Table({ months, currency }: { months: RevenueMonth[]; currency: string }) {
  return (
    <section className="scroll">
      <table>
        <caption>Every month in {currency}, newest first</caption>
        <thead>
          <tr>
            <th>Month</th>
            {COLUMNS.map(([name]) => (
              <th key={name} className="end">
                {name}
              </th>
            ))}
            <th className="end">Customers lost</th>
            <th className="end">Received</th>
          </tr>
        </thead>
        <tbody>
          {months.toReversed().map((month) => (
            <tr key={month.month}>
              <th scope="row" className="nowrap">
                {formatMonth(month.month)}
              </th>
              {COLUMNS.map(([name, key]) => (
                <td key={name} className="end figure">
                  {month[key] ? formatMoney(month[key], currency) : <span className="muted">0</span>}
                </td>
              ))}
              <td className="end figure">
                {month.customers_lost} of {month.customers_opening}
                {!!month.lost_percent && `, ${month.lost_percent}%`}
              </td>
              <td className="end figure">{formatMoney(month.received_minor, currency)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
