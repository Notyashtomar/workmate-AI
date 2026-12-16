"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Button, Card, ErrorNote, Loading } from "@/components/ui";
import { api } from "@/lib/api";

type Workflow = { id: string; name: string; description: string; trigger_type: string; cron?: string; is_template: boolean; enabled: boolean };

export default function WorkflowsPage() {
  const [rows, setRows] = useState<Workflow[] | null>(null);
  const [error, setError] = useState("");
  function load() { api<Workflow[]>("/api/workflows").then(setRows).catch((err) => setError(err.message)); }
  useEffect(load, []);
  async function useTemplate(id: string) {
    const copy = await api<{ id: string }>(`/api/workflows/${id}/clone`, { method: "POST" });
    window.location.assign(`/workflows/${copy.id}`);
  }
  if (error) return <ErrorNote message={error} />;
  if (!rows) return <Loading />;
  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-medium">Workflow Automation</h1>
          <p className="text-sm text-muted">Templates are not scheduled until you copy one and enable it.</p>
        </div>
        <Button onClick={async () => { const row = await api<{ id: string }>("/api/workflows", { method: "POST", body: JSON.stringify({ name: "New workflow", description: "", trigger_type: "manual", definition: { nodes: [{ id: "trigger", type: "trigger", position: { x: 80, y: 0 }, data: { label: "Manual trigger" } }], edges: [] } }) }); window.location.assign(`/workflows/${row.id}`); }}>New workflow</Button>
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        {rows.map((row) => (
          <Card key={row.id} className="p-4">
            <div className="flex items-start justify-between"><div><p className="font-medium">{row.name}</p><p className="text-sm text-muted">{row.description}</p></div>{row.is_template ? <Badge status="template" /> : <Badge status={row.enabled ? "active" : "paused"} />}</div>
            <p className="mt-2 text-xs text-muted">{row.trigger_type}{row.cron ? ` · ${row.cron}` : ""}</p>
            <div className="mt-3">{row.is_template ? <Button variant="ghost" onClick={() => useTemplate(row.id)}>Use template</Button> : <Link href={`/workflows/${row.id}`} className="text-sm underline">Open</Link>}</div>
          </Card>
        ))}
      </div>
    </div>
  );
}
