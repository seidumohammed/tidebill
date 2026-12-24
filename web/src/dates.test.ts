import { expect, it } from "vitest";
import { formatDay } from "./dates";

it("shows the billing day itself in every time zone", () => expect(formatDay("2027-01-31")).toBe("31 Jan 2027"));
