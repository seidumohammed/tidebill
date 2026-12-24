/** Round numbers for a chart axis that covers both ends of the data and always includes zero. */
export function axisTicks(low: number, high: number, about = 4): number[] {
  const span = Math.max(high, 0) - Math.min(low, 0);
  if (span === 0) return [0];
  const rough = span / about;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((n) => n * power).find((n) => n >= rough)!;
  const first = Math.floor(Math.min(low, 0) / step);
  const last = Math.ceil(Math.max(high, 0) / step);
  return Array.from({ length: last - first + 1 }, (_, i) => (first + i) * step);
}

/** A bar with rounded corners at the data end and square ones on the baseline. Works upwards and downwards. */
export function barPath(x: number, width: number, base: number, end: number): string {
  const r = Math.min(4, width / 2, Math.abs(base - end));
  const back = end < base ? r : -r;
  return (
    `M${x},${base} V${end + back} Q${x},${end} ${x + r},${end} ` +
    `H${x + width - r} Q${x + width},${end} ${x + width},${end + back} V${base} Z`
  );
}
