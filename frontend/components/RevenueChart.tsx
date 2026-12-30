"use client";
import { useRef, useState } from "react";
import { lakh, rupees, shortDate } from "@/lib/format";
import type { Case, Day } from "@/lib/types";

const W = 900, H = 250, LEFT = 66, RIGHT = 12, TOP = 30, BOTTOM = 28;

/** Daily net revenue, with the average before and after the change. */
export function RevenueChart({ info, days }: { info: Case; days: Day[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const svg = useRef<SVGSVGElement>(null);
  const values = days.map((d) => Number(d.net_revenue));
  const split = days.findIndex((d) => d.day === info.after_start);
  const raw = Math.max(...values);
  const step = [0.5, 1, 2, 5, 10].map((s) => s * 100_000).find((s) => raw / s <= 5) ?? 2_000_000;
  const top = Math.ceil(raw / step) * step;
  const x = (i: number) => LEFT + (i / (days.length - 1)) * (W - LEFT - RIGHT);
  const y = (v: number) => H - BOTTOM - (Math.max(v, 0) / top) * (H - TOP - BOTTOM);
  const mean = (part: number[]) => part.reduce((a, b) => a + b, 0) / part.length;
  const before = mean(values.slice(0, split)), after = mean(values.slice(split));
  const border = (x(split - 1) + x(split)) / 2;

  const move = (clientX: number) => {
    const box = svg.current!.getBoundingClientRect();
    const i = Math.round((((clientX - box.left) / box.width) * W - LEFT) / (W - LEFT - RIGHT) * (days.length - 1));
    setHover(Math.min(days.length - 1, Math.max(0, i)));
  };
  const onKey = (e: React.KeyboardEvent) => {
    const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (by) { e.preventDefault(); setHover((h) => Math.min(days.length - 1, Math.max(0, (h ?? split) + by))); }
  };

  return (
    <figure className="chart">
      <figcaption>Net revenue per day{info.scope.state ? `, customers in ${info.scope.state}` : ""}</figcaption>
      <div className="wide"><div className="plot">
        <svg ref={svg} viewBox={`0 0 ${W} ${H}`} role="img" tabIndex={0} onKeyDown={onKey} onBlur={() => setHover(null)}
          aria-label={`Average daily net revenue was ${rupees(before)} before ${shortDate(info.after_start)} and ${rupees(after)} after. Use the arrow keys to read each day.`}
          onPointerMove={(e) => move(e.clientX)} onPointerDown={(e) => move(e.clientX)} onPointerLeave={() => setHover(null)}>
          <rect className="after-zone" x={border} y={TOP - 22} width={W - RIGHT - border} height={H - TOP - BOTTOM + 22} />
          {Array.from({ length: top / step + 1 }, (_, i) => i * step).map((v) => (
            <g key={v}>
              <line className="grid" x1={LEFT} x2={W - RIGHT} y1={y(v)} y2={y(v)} />
              <text className="tick" x={LEFT - 8} y={y(v) + 4} textAnchor="end">{v ? lakh(v) : "0"}</text>
            </g>
          ))}
          {[0, split, days.length - 1].map((i) => (
            <text key={i} className="tick" x={x(i)} y={H - 8} textAnchor={i === 0 ? "start" : i === split ? "middle" : "end"}>{shortDate(days[i].day)}</text>
          ))}
          <polyline className="line" points={values.map((v, i) => `${x(i)},${y(v)}`).join(" ")} />
          <line className="mean" x1={LEFT} x2={border} y1={y(before)} y2={y(before)} />
          <line className="mean" x1={border} x2={W - RIGHT} y1={y(after)} y2={y(after)} />
          <text className="zone" x={LEFT + 6} y={TOP - 8}>Before: {lakh(before)} a day</text>
          <text className="zone" x={border + 8} y={TOP - 8}>After: {lakh(after)} a day</text>
          {hover !== null && (
            <g>
              <line className="cross" x1={x(hover)} x2={x(hover)} y1={TOP} y2={H - BOTTOM} />
              <circle className="dot" cx={x(hover)} cy={y(values[hover])} r={5} />
            </g>
          )}
        </svg>
        {hover !== null && (
          <div className="tip" style={{ left: `${(x(hover) / W) * 100}%`, transform: `translateX(${hover > days.length * 0.75 ? "-105%" : "8px"})` }} aria-live="polite">
            <strong>{rupees(values[hover])}</strong>
            <span>{shortDate(days[hover].day)}, {days[hover].orders} orders</span>
          </div>
        )}
      </div></div>
      <details className="as-table">
        <summary>Show as a table</summary>
        <div className="scroll">
          <table>
            <thead><tr><th>Day</th><th className="num">Orders</th><th className="num">Net revenue</th></tr></thead>
            <tbody>{days.map((d, i) => <tr key={d.day}><td>{shortDate(d.day)}</td><td className="num">{d.orders}</td><td className="num">{rupees(values[i])}</td></tr>)}</tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
