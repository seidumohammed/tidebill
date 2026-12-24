import { expect, test } from "vitest";
import { axisTicks, barPath } from "./chart";

test.each([
  [0, 111298, [0, 50000, 100000, 150000]],
  [-12900, 20783, [-20000, -10000, 0, 10000, 20000, 30000]],
  [0, 0, [0]],
  [0, 3, [0, 1, 2, 3]],
])("ticks from %i to %i are round and cover the data", (low, high, expected) => {
  expect(axisTicks(low, high).map((n) => n + 0)).toEqual(expected);
});

test("a very short bar does not turn inside out", () => {
  expect(barPath(0, 20, 100, 99)).toContain("V100 Q0,99 1,99");
  expect(barPath(0, 20, 100, 101)).toContain("V100 Q0,101 1,101");
});
