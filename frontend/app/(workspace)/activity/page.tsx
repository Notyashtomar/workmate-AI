"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Card, Empty, ErrorNote, Loading } from "@/components/ui";
import { api } from "@/lib/api";
import { formatWhen } from "@/lib/utils";

type Log = { id: string; level: string; event: string; message: string; task_id?: string; created_at: string };

export default function ActivityPage() {
  const [rows, setRows] = useState<Log[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { api<Log[]>("/api/logs").then(setRows).catch((err) => setError(err.message)); }, []);
  if (error) return <ErrorNote message={error} />;
  if (!rows) return <Loading />;
  return (
    <div className="space-y-6">
      <div><h1 className="text-2xl font-medium">Activity Logs</h1><p className="text-sm text-muted">Every queued task, tool failure, retry, and approval decision is recorded.</p></div>
      {rows.length === 0 ? <Empty title="No activity" body="Logs appear when work is queued or a tool runs." /> : (
        <Card className="divide-y divide-line">
          {rows.map((row) => (
            <div key={row.id} className="flex items-start justify-between gap-3 px-4 py-3">
              <div>
                <p className="text-sm">{row.event}</p>
                <p className="text-sm text-muted">{row.message}</p>
                {row.task_id && <Link className="text-xs underline" href={`/command/${row.task_id}`}>Open task</Link>}
              </div>
              <div className="text-right"><Badge status={row.level} /><p className="mt-1 text-xs text-muted">{formatWhen(row.created_at)}</p></div>
            </div>
          ))}
        </Card>
      )}
    </div>
  );
}
