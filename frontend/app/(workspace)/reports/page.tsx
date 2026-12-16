"use client";

import { useEffect, useState } from "react";
import { Card, Empty, ErrorNote, Loading } from "@/components/ui";
import { api } from "@/lib/api";
import { formatWhen } from "@/lib/utils";

type Document = { id: string; filename: string; kind: string; task_id?: string; created_by_agent?: string; size_bytes: number; created_at: string };

export default function ReportsPage() {
  const [rows, setRows] = useState<Document[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { api<Document[]>("/api/documents").then(setRows).catch((err) => setError(err.message)); }, []);
  if (error) return <ErrorNote message={error} />;
  if (!rows) return <Loading />;
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-medium">Reports & Analytics</h1>
        <p className="text-sm text-muted">Files produced by completed work. Nothing here is a sample download.</p>
      </div>
      {rows.length === 0 ? <Empty title="No reports yet" body="Run an operational, finance, or project instruction. Excel and PDF files will appear here." /> : (
        <Card className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-xs uppercase tracking-wide text-muted"><tr><th className="px-4 py-2">Report</th><th>Agent</th><th>Size</th><th>Created</th></tr></thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="border-t border-line">
                  <td className="px-4 py-2"><a className="hover:underline" href={`/api/documents/${row.id}/download`}>{row.filename}</a></td>
                  <td>{row.created_by_agent || "—"}</td>
                  <td className="tabular">{row.size_bytes}</td>
                  <td className="text-muted">{formatWhen(row.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
