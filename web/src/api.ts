import createClient, { type Middleware } from "openapi-fetch";
import type { components, paths } from "./schema";

export type Session = components["schemas"]["Session"];
export type Customer = components["schemas"]["Customer"];
export type Plan = components["schemas"]["Plan"];
export type Subscription = components["schemas"]["Subscription"];
export type Invoice = components["schemas"]["Invoice"];
export type InvoiceEmail = Invoice["emails"][number];
export type Payment = Invoice["payments"][number];
export type Refund = Payment["refunds"][number];
export type LedgerEntry = components["schemas"]["LedgerEntry"];
export type Account = LedgerEntry["postings"][number]["account"];
export type RevenueMonth = components["schemas"]["RevenueMonth"];
export type Member = components["schemas"]["Member"];
export type Role = Member["role"];
export type Invitation = components["schemas"]["Invitation"];
export type ApiKey = components["schemas"]["ApiKey"];
export type PlanInput = components["schemas"]["PlanRequest"];
export type CustomerInput = components["schemas"]["CustomerRequest"];
export type Status = "active" | "archived";

/** Error messages from the server, by field. General messages use the key "detail". */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly fields: Record<string, string>,
  ) {
    super(fields.detail ?? "Check the highlighted fields.");
  }
}

const csrf: Middleware = {
  onRequest({ request }) {
    if (request.method === "GET") return;
    const token = /(?:^|; )csrftoken=([^;]+)/.exec(document.cookie)?.[1];
    if (token) request.headers.set("X-CSRFToken", token);
  },
};

export const client = createClient<paths>({ baseUrl: window.location.origin });
client.use(csrf);

export function toApiError(status: number, body: unknown): ApiError {
  const fields: Record<string, string> = {};
  if (body && typeof body === "object") {
    for (const [key, value] of Object.entries(body)) {
      const text = Array.isArray(value) ? value.join(" ") : String(value);
      fields[key === "non_field_errors" ? "detail" : key] = text;
    }
  }
  if (!Object.keys(fields).length) fields.detail = "The server could not complete this. Try again.";
  return new ApiError(status, fields);
}

/** Turns a failed response into an exception, which is what TanStack Query expects. */
export async function unwrap<T>(call: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const { data, error, response } = await call;
  if (!response.ok) throw toApiError(response.status, error);
  return data as T;
}
