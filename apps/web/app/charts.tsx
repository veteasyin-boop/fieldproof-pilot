import { useState } from "react";
import {
  CalendarDays,
  Users,
  PhoneCall,
  ShieldCheck,
  ChevronDown,
} from "lucide-react";
import { Row } from "./field";
export const fmt = (n: number) =>
  n.toLocaleString("en-IN", { maximumFractionDigits: 1 });
export const sum = (a: Row[], k: string) =>
  a.reduce((n, x) => n + (x[k] || 0), 0);
export const rate = (a: number, b: number) =>
  b ? fmt((100 * a) / b) + "%" : "—";
export const date = (d: string) =>
  new Date(d).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
function path(a: number[], w: number, h: number, max: number, min = 0) {
  const step = w / Math.max(1, a.length - 1),
    y = (n: number) => h - ((n - min) * h) / (max - min || 1);
  return a
    .map((n, i) =>
      i
        ? "C" +
          (i - 0.5) * step +
          " " +
          y(a[i - 1]) +
          " " +
          (i - 0.5) * step +
          " " +
          y(n) +
          " " +
          i * step +
          " " +
          y(n)
        : "M0 " + y(n),
    )
    .join(" ");
}
export function Metrics({ rows, days }: { rows: Row[]; days: string[] }) {
  const measures = (a: Row[]) => [
    a.length,
    sum(a, "attendees"),
    (100 * sum(a, "reached")) / (sum(a, "attempted") || 1),
    sum(a, "total") / (sum(a, "sample") || 1),
  ];
  const series = days
    .slice(-14)
    .map((d) => measures(rows.filter((m) => m.date.startsWith(d))));
  return (
    <section className="metrics">
      {["Total meetings", "Total attendees", "Reach rate", "Avg. score"].map(
        (t, i) => {
          const Icon = [CalendarDays, Users, PhoneCall, ShieldCheck][i],
            color = ["#1d905f", "#537ad9", "#da901c", "#9060d5"][i],
            a = series.map((s) => s[i]),
            line = path(a, 96, 30, Math.max(...a), Math.min(...a));
          return (
            <article key={t}>
              <div className="flex">
                <span
                  className="tile"
                  style={{ background: color + "16", color }}
                >
                  <Icon size={18} />
                </span>
                {t}
              </div>
              <div className="between">
                <strong>
                  {i === 3 && sum(rows, "sample") < 3
                    ? "—"
                    : fmt(measures(rows)[i])}
                  {i === 2 ? "%" : i === 3 ? <small> /100</small> : ""}
                </strong>
                <svg
                  width="38%"
                  height="40"
                  viewBox="-1 -3 98 42"
                  preserveAspectRatio="none"
                >
                  <defs>
                    <linearGradient id={"s" + i} x2="0" y2="1">
                      <stop stopColor={color} stopOpacity=".24" />
                      <stop offset="1" stopColor={color} stopOpacity="0" />
                    </linearGradient>
                  </defs>
                  <path d={line + " L96 39 H0 Z"} fill={"url(#s" + i + ")"} />
                  <path
                    d={line}
                    stroke={color}
                    fill="none"
                    strokeWidth="2"
                    vectorEffect="non-scaling-stroke"
                  />
                </svg>
              </div>
              <small>
                {
                  [
                    new Set(rows.map((m) => m.executive)).size +
                      " field executives",
                    fmt(sum(rows, "attendees") / (rows.length || 1)) +
                      " per meeting",
                    fmt(sum(rows, "reached")) + " reached",
                    fmt(sum(rows, "sample")) + " scored calls",
                  ][i]
                }
              </small>
            </article>
          );
        },
      )}
    </section>
  );
}
export const palette = [
  "#19855d",
  "#f5b744",
  "#8b81d9",
  "#70bce4",
  "#eb846f",
  "#c7ceca",
];
export const label = (s: string) =>
  s.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
export function Charts({ rows, days }: { rows: Row[]; days: string[] }) {
  const [over, hover] = useState(-1),
    [weekly, set] = useState(false);
  const calls: Row[] = rows.flatMap((m) => m.calls || []),
    groups = days.filter((_, i) => !weekly || i % 7 === 0);
  const data = groups.map((d, i) =>
    rows
      .filter(
        (m) =>
          m.date.slice(0, 10) >= d &&
          (!groups[i + 1] || m.date.slice(0, 10) < groups[i + 1]),
      )
      .flatMap((m) => m.calls || []),
  );
  const a = data.map((x) => x.length),
    b = data.map((x) => x.filter((v) => v.outcome === "completed").length),
    max = Math.max(4, Math.ceil(Math.max(...a) / 4) * 4);
  const outcomes = [
    "completed",
    "no_answer",
    "partial",
    "busy",
    "failed",
    "other",
  ]
    .map((k, i) => ({
      name: label(k),
      n: calls.filter((x) =>
        i === 5
          ? !["completed", "no_answer", "partial", "busy", "failed"].includes(
              x.outcome,
            )
          : x.outcome === k,
      ).length,
    }))
    .filter((x) => x.n);
  let offset = 0;
  return (
    <section className="charts">
      <article>
        <div className="between">
          <h3>Call activity</h3>
          <label className="select">
            <select
              value={+weekly}
              onChange={(e) => set(!!Number(e.target.value))}
            >
              <option value="0">Daily</option>
              <option value="1">Weekly</option>
            </select>
            <ChevronDown size={14} />
          </label>
        </div>
        <div className="flex legend">
          <i />
          Calls placed
          <i />
          Completed
        </div>
        <div
          className="plot"
          onMouseLeave={() => hover(-1)}
          onMouseMove={(e) => {
            const r = e.currentTarget.getBoundingClientRect();
            hover(
              Math.round(((e.clientX - r.left) / r.width) * (a.length - 1)),
            );
          }}
        >
          {[4, 3, 2, 1, 0].map((n) => (
            <div key={n} style={{ top: (4 - n) * 25 + "%" }}>
              <span>{(max * n) / 4}</span>
            </div>
          ))}
          <svg viewBox="0 0 600 180" preserveAspectRatio="none">
            <defs>
              <linearGradient id="area" x2="0" y2="1">
                <stop stopColor="#30ac76" stopOpacity=".21" />
                <stop offset="1" stopColor="#30ac76" stopOpacity=".01" />
              </linearGradient>
            </defs>
            <path
              fill="url(#area)"
              d={path(a, 600, 180, max) + " L600 180H0Z"}
            />
            {[a, b].map((arr, i) => (
              <path
                key={i}
                d={path(arr, 600, 180, max)}
                stroke={i ? "#efac34" : "#16895d"}
                strokeWidth="2.4"
                vectorEffect="non-scaling-stroke"
                fill="none"
              />
            ))}
          </svg>
          {groups.map((d, i) =>
            i % Math.ceil(groups.length / 6) === 0 ? (
              <small
                key={d}
                style={{ left: (i * 100) / (groups.length - 1 || 1) + "%" }}
              >
                {date(d)}
              </small>
            ) : null,
          )}
          {groups[over] && (
            <b
              style={{
                left: Math.min(72, (over * 100) / (a.length - 1 || 1)) + "%",
              }}
            >
              {date(groups[over])}
              <br />
              {a[over]} calls · {b[over]} completed
            </b>
          )}
        </div>
      </article>
      <article>
        <h3>Call outcomes</h3>
        <div className="ringbox">
          <div className="ring">
            <svg viewBox="0 0 100 100">
              {outcomes.map((x, i) => {
                const f = (x.n * 100) / calls.length,
                  start = offset;
                offset += f;
                return (
                  <circle
                    key={i}
                    cx="50"
                    cy="50"
                    r="41"
                    fill="none"
                    stroke={palette[i]}
                    strokeWidth="12"
                    pathLength="100"
                    strokeDasharray={Math.max(0.2, f - 0.55) + " 100"}
                    strokeDashoffset={-start}
                  />
                );
              })}
            </svg>
            <strong>{fmt(calls.length)}</strong>
            <small>Total calls</small>
          </div>
          <div>
            {outcomes.map((x, i) => (
              <div key={i} className="flex">
                <i style={{ background: palette[i] }} />
                {x.name}
                <b>{rate(x.n, calls.length)}</b>
              </div>
            ))}
          </div>
        </div>
      </article>
    </section>
  );
}
