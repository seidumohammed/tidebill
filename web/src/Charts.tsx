import { useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { axisTicks, barPath } from "./chart";

const HEIGHT = 240;
const TOP = 14;
const BOTTOM = 28;
const LEFT = 56;
const RIGHT = 14;

/** Drawing at the real width keeps text and lines the same size on every screen. */
function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry!.contentRect.width)));
    observer.observe(ref.current!);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

type Row = { name: string; value: string; swatch?: "up" | "down" };

type FrameProps = {
  title: string;
  note: string;
  legend?: ReactNode;
  labels: string[];
  low: number;
  high: number;
  axis: (value: number) => string;
  /** What the pointer or the arrow keys show for one month. */
  readout: (index: number) => { heading: string; rows: Row[] };
  draw: (place: { x: (i: number) => number; y: (v: number) => number; band: number; active: number | null }) => ReactNode;
};

/** The axes, the hover readout and the keyboard control that every monthly chart shares. */
function MonthlyChart({ title, note, legend, labels, low, high, axis, readout, draw }: FrameProps) {
  const [ref, width] = useWidth();
  const [active, setActive] = useState<number | null>(null);
  const shown = active !== null && active < labels.length ? active : null;
  const ticks = axisTicks(low, high);
  const min = ticks[0]!;
  const max = ticks.at(-1)! || 1;
  const band = Math.max(width - LEFT - RIGHT, 0) / labels.length;
  const x = (i: number) => LEFT + band * (i + 0.5);
  const y = (v: number) => TOP + ((max - v) / (max - min)) * (HEIGHT - TOP - BOTTOM);
  const every = Math.ceil(44 / Math.max(band, 1));
  const move = (event: PointerEvent) => {
    const at = event.clientX - ref.current!.getBoundingClientRect().left - LEFT;
    setActive(Math.min(labels.length - 1, Math.max(0, Math.floor(at / band))));
  };
  const press = (event: KeyboardEvent) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (event.key === "Escape") setActive(null);
    if (!step) return;
    event.preventDefault();
    setActive(Math.min(labels.length - 1, Math.max(0, (shown ?? labels.length - 1) + step)));
  };
  const details = shown === null ? null : readout(shown);
  return (
    <figure className="chart">
      <figcaption>
        <h2>{title}</h2>
        <p className="muted">{note}</p>
        {legend}
      </figcaption>
      <div
        ref={ref}
        className="plot"
        style={{ height: HEIGHT }}
        tabIndex={0}
        role="group"
        aria-label={`${title}. Use the left and right arrow keys to read each month. The same figures are in the table below.`}
        onPointerMove={move}
        onPointerDown={move}
        onPointerLeave={() => setActive(null)}
        onFocus={(event) => event.currentTarget.matches(":focus-visible") && setActive(labels.length - 1)}
        onBlur={() => setActive(null)}
        onKeyDown={press}
      >
        {width > 0 && (
          <svg width={width} height={HEIGHT} aria-hidden="true">
            {ticks.map((tick) => (
              <g key={tick}>
                <line className={tick === 0 ? "zero" : "grid"} x1={LEFT} x2={width - RIGHT} y1={y(tick)} y2={y(tick)} />
                <text x={LEFT - 8} y={y(tick) + 4} textAnchor="end">
                  {axis(tick)}
                </text>
              </g>
            ))}
            {labels.map(
              (label, i) =>
                (labels.length - 1 - i) % every === 0 && (
                  <text key={i} x={x(i)} y={HEIGHT - 6} textAnchor="middle">
                    {label}
                  </text>
                ),
            )}
            {shown !== null && <line className="crosshair" x1={x(shown)} x2={x(shown)} y1={TOP} y2={HEIGHT - BOTTOM} />}
            {draw({ x, y, band, active: shown })}
          </svg>
        )}
        <div className="readout" role="status" style={shown === null ? { display: "none" } : place(x(shown), width)}>
          {details && (
            <>
              <p>{details.heading}</p>
              {details.rows.map((row) => (
                <p key={row.name}>
                  {row.swatch && <i className={row.swatch} />}
                  <strong>{row.value}</strong> {row.name}
                </p>
              ))}
            </>
          )}
        </div>
      </div>
    </figure>
  );
}

/** Beside the month, on whichever side has more room, so it does not cover the figure it describes. */
const place = (at: number, width: number) => (at > width / 2 ? { right: width - at + 12 } : { left: at + 12 });

type Common = Pick<FrameProps, "title" | "note" | "labels" | "axis" | "readout">;

export function LineChart({ values, label, ...rest }: Common & { values: number[]; label: string }) {
  return (
    <MonthlyChart
      {...rest}
      low={0}
      high={Math.max(...values)}
      draw={({ x, y, active }) => {
        const line = values.map((v, i) => `${i ? "L" : "M"}${x(i)},${y(v)}`).join(" ");
        const last = values.length - 1;
        return (
          <>
            <path className="wash" d={`${line} L${x(last)},${y(0)} L${x(0)},${y(0)} Z`} />
            <path className="line" d={line} />
            <circle className="dot" cx={x(active ?? last)} cy={y(values[active ?? last]!)} r={5} />
            {active === null && (
              <text className="value" x={x(last) + 6} y={y(values[last]!) - 12} textAnchor="end">
                {label}
              </text>
            )}
          </>
        );
      }}
    />
  );
}

/** Two bars a month from one baseline: gains go up and losses go down. */
export function GainLossChart({ gains, losses, ...rest }: Common & { gains: number[]; losses: number[] }) {
  return (
    <MonthlyChart
      {...rest}
      low={Math.min(...losses)}
      high={Math.max(...gains)}
      legend={
        <p className="legend">
          <span>
            <i className="up" /> Gained
          </span>
          <span>
            <i className="down" /> Lost
          </span>
        </p>
      }
      draw={({ x, y, band, active }) => {
        const width = Math.min(24, band * 0.6);
        return gains.map((gain, i) => (
          <g key={i} opacity={active === null || active === i ? 1 : 0.45}>
            {gain > 0 && <path className="up" d={barPath(x(i) - width / 2, width, y(0) - 1, y(gain))} />}
            {losses[i]! < 0 && <path className="down" d={barPath(x(i) - width / 2, width, y(0) + 1, y(losses[i]!))} />}
          </g>
        ));
      }}
    />
  );
}
