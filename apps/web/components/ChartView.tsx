"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { ChartPayload } from "@/lib/chart";
import { formatCell } from "@/lib/format";


const PALETTE = ["#a855f7", "#22d3ee", "#f0abfc", "#c084fc", "#67e8f9", "#e879f9", "#8b5cf6", "#06b6d4"];

export function ChartView({ chart }: { chart: ChartPayload }) {
  const height = 260;

  return (
    <figure className="space-y-2">
      {chart.title && <figcaption className="text-xs text-muted">{chart.title}</figcaption>}
      <div style={{ width: "100%", height }}>
        <ResponsiveContainer>
          {chart.type === "pie" ? (
            <PieChart>
              <Tooltip />
              <Pie data={chart.data} dataKey={chart.y_keys[0]} nameKey={chart.x_key} outerRadius={100}>
                {chart.data.map((_, i) => (
                  <Cell key={i} fill={PALETTE[i % PALETTE.length]} />
                ))}
              </Pie>
              <Legend />
            </PieChart>
          ) : chart.type === "bar" ? (
            <BarChart data={chart.data}>
              <CartesianGrid stroke="rgb(255 255 255 / 0.06)" />
              <XAxis dataKey={chart.x_key} stroke="#8f8bb0" fontSize={11} />
              <YAxis stroke="#8f8bb0" fontSize={11} />
              <Tooltip />
              {chart.y_keys.map((key, i) => (
                <Bar key={key} dataKey={key} fill={PALETTE[i % PALETTE.length]} />
              ))}
            </BarChart>
          ) : (
            <LineChart data={chart.data}>
              <CartesianGrid stroke="rgb(255 255 255 / 0.06)" />
              
              <XAxis dataKey={chart.x_key} stroke="#8f8bb0" fontSize={11} tickFormatter={(v) => formatCell(v)} />
              <YAxis stroke="#8f8bb0" fontSize={11} tickFormatter={(v) => Number(v).toLocaleString()} />
              <Tooltip />
              {chart.y_keys.map((key, i) => (
                <Line key={key} dataKey={key} stroke={PALETTE[i % PALETTE.length]} dot={false} />
              ))}
            </LineChart>
          )}
        </ResponsiveContainer>
      </div>
    </figure>
  );
}