import { describe, expect, it } from "vitest";
import { formatMoney, parseMoney } from "./money";

describe("parseMoney", () => {
  it.each([
    ["49", 4900],
    ["49.9", 4990],
    ["0.29", 29],
    ["1.15", 115],
    ["1,049.90", 104990],
    [" 19.00 ", 1900],
  ])("reads %s", (text, expected) => expect(parseMoney(text)).toBe(expected));

  it.each(["", "0", "-5", "4.999", "1,2", "abc", "1e3", "99999999999999999"])("rejects %s", (text) =>
    expect(parseMoney(text)).toBeNull(),
  );
});

it("formats the smallest unit as a price", () => expect(formatMoney(4900, "USD")).toBe("$49.00"));
