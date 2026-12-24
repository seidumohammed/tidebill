const day = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeZone: "UTC" });

/** Formats "2027-01-31". Billing dates have no time, so they must not shift with the viewer's time zone. */
export const formatDay = (value: string) => day.format(new Date(`${value}T00:00:00Z`));

const moment = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short" });

/** Formats a date with a time, in the viewer's own time zone. */
export const formatMoment = (value: string) => moment.format(new Date(value));

const months = {
  long: new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric", timeZone: "UTC" }),
  short: new Intl.DateTimeFormat("en-GB", { month: "short", timeZone: "UTC" }),
};

/** Formats the first day of a month, "2027-01-01", as "January 2027" or "Jan". */
export const formatMonth = (value: string, style: keyof typeof months = "long") =>
  months[style].format(new Date(`${value}T00:00:00Z`));
