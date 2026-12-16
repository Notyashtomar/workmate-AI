"use client";

import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { formatNumber } from "@/lib/utils";

type Metric = { label: string; value: unknown; unit?: string };
type Table = { title: string; columns: string[]; rows: Record<string, unknown>[]; row_count?: number; truncated?: boolean };
type Chart = { title: string; points: { label: string; value: number; series?: string }[] };
export type Result = {
  title?: string;
  narrative?: string;
  metrics?: Metric[];
  tables?: Table[];
  charts?: Chart[];
  methodology?: string[];
  assumptions?: string[];
  warnings?: string[];
  sources?: { title: string; url?: string; snippet?: string }[];
  error?: string | null;
  documents?: { id: string; filename: string; kind: string }[];
};

export function ResultView({ result }: { result?: Result | null }) {
  if (!result) return null;
  return (
    <div className="space-y-4">
      {result.narrative && <p className="whitespace-pre-wrap text-sm leading-6">{result.narrative}</p>}
      {!!result.metrics?.length && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {result.metrics.slice(0, 8).map((metric) => (
            <div key={metric.label} className="rounded-md border border-line px-3 py-2">
              <p className="text-xs text-muted">{metric.label}</p>
              <p className="tabular text-lg font-medium">{formatNumber(metric.value)}{metric.unit ? ` ${metric.unit}` : ""}</p>
            </div>
          ))}
        </div>
      )}
      {result.charts?.map((chart) => (
        <div key={chart.title} className="h-64 rounded-md border border-line p-3">
          <p className="mb-2 text-sm font-medium">{chart.title}</p>
          <ResponsiveContainer width="100%" height="85%">
            <BarChart data={chart.points}>
              <CartesianGrid vertical={false} stroke="var(--line)" />
              <XAxis dataKey="label" tick={{ fontSize: 11, fill: "var(--muted)" }} />
              <YAxis tick={{ fontSize: 11, fill: "var(--muted)" }} />
              <Tooltip />
              <Bar dataKey="value" fill="var(--accent)" radius={[3, 3, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      ))}
      {result.tables?.map((table) => (
        <div key={table.title} className="overflow-x-auto rounded-md border border-line">
          <div className="flex items-center justify-between border-b border-line px-3 py-2 text-sm">
            <span className="font-medium">{table.title}</span>
            <span className="text-xs text-muted">{table.row_count || table.rows.length} rows{table.truncated ? " · truncated in view" : ""}</span>
          </div>
          <table className="w-full text-left text-sm">
            <thead className="text-xs uppercase tracking-wide text-muted">
              <tr>{table.columns.map((column) => <th key={column} className="px-3 py-2 font-medium">{column}</th>)}</tr>
            </thead>
            <tbody>
              {table.rows.slice(0, 12).map((row, index) => (
                <tr key={index} className="border-t border-line">
                  {table.columns.map((column) => <td key={column} className="max-w-xs truncate px-3 py-2">{formatNumber(row[column])}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {!!result.sources?.length && (
        <ul className="space-y-2 text-sm">
          {result.sources.map((source) => (
            <li key={source.url || source.title}>
              {source.url ? <a className="underline" href={source.url} target="_blank" rel="noreferrer">{source.title}</a> : source.title}
              {source.snippet && <p className="text-muted">{source.snippet}</p>}
            </li>
          ))}
        </ul>
      )}
      {!!result.warnings?.length && <ul className="list-disc pl-5 text-sm text-muted">{result.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>}
      {!!result.methodology?.length && (
        <details className="text-sm text-muted">
          <summary className="cursor-pointer">Methodology and assumptions</summary>
          <ul className="mt-2 list-disc pl-5">{[...(result.methodology || []), ...(result.assumptions || [])].map((item) => <li key={item}>{item}</li>)}</ul>
        </details>
      )}
      {!!result.documents?.length && (
        <div className="flex flex-wrap gap-2">
          {result.documents.map((document) => (
            <a key={document.id} className="rounded-md border border-line px-3 py-1.5 text-sm" href={`/api/documents/${document.id}/download`}>{document.filename}</a>
          ))}
        </div>
      )}
    </div>
  );
}
