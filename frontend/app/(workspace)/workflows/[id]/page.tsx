"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Badge, Button, Card, ErrorNote, Field, inputClass, Loading } from "@/components/ui";
import { api } from "@/lib/api";

type Node = { id: string; type: string; position?: { x: number; y: number }; data: Record<string, unknown> };
type Workflow = { id: string; name: string; description: string; trigger_type: string; cron?: string; timezone: string; definition: { nodes: Node[]; edges: { id: string; source: string; target: string; when: string }[] }; enabled: boolean; is_template: boolean };

const palette = [
  { type: "files", label: "Select files", extra: { tags: ["operations"] } },
  { type: "tool", label: "MIS report", extra: { tool: "mis.operational_report", agent: "mis", max_retries: 1 } },
  { type: "tool", label: "Expense analysis", extra: { tool: "finance.analyse_expenses", agent: "finance", max_retries: 1 } },
  { type: "tool", label: "Review figures", extra: { tool: "analyst.review", agent: "analyst" } },
  { type: "tool", label: "Management summary", extra: { tool: "manager.consolidate", agent: "orchestrator" } },
  { type: "condition", label: "Condition", extra: { source: "mis", path: "signals.top_entities.0", op: "!=", value: "" } },
];

export default function WorkflowEditorPage() {
  const params = useParams<{ id: string }>();
  const [workflow, setWorkflow] = useState<Workflow | null>(null);
  const [error, setError] = useState("");
  const [execution, setExecution] = useState<{ id: string; status: string; error?: string; node_results?: Record<string, { narrative?: string; error?: string }> } | null>(null);

  useEffect(() => {
    api<Workflow[]>("/api/workflows").then((rows) => {
      const row = rows.find((item) => item.id === params.id);
      if (!row) setError("Workflow not found.");
      else setWorkflow(row);
    }).catch((err) => setError(err.message));
  }, [params.id]);

  useEffect(() => {
    if (!execution || ["completed", "failed", "awaiting_approval"].includes(execution.status)) return;
    const timer = window.setInterval(() => {
      api<typeof execution>(`/api/workflow-executions/${execution.id}`).then(setExecution).catch(() => undefined);
    }, 2000);
    return () => window.clearInterval(timer);
  }, [execution]);

  if (error) return <ErrorNote message={error} />;
  if (!workflow) return <Loading />;
  const nodes = workflow.definition.nodes || [];

  function update(next: Partial<Workflow>) {
    setWorkflow({ ...workflow!, ...next });
  }

  function add(item: (typeof palette)[number]) {
    const id = `${item.type}-${nodes.length + 1}`;
    const previous = nodes[nodes.length - 1]?.id;
    const node: Node = { id, type: item.type, position: { x: 80, y: nodes.length * 110 }, data: { label: item.label, ...item.extra } };
    const edges = [...(workflow!.definition.edges || [])];
    if (previous) edges.push({ id: `e-${id}`, source: previous, target: id, when: "always" });
    update({ definition: { nodes: [...nodes, node], edges } });
  }

  async function save() {
    await api(`/api/workflows/${workflow!.id}`, { method: "PATCH", body: JSON.stringify(workflow) });
  }

  async function run() {
    await save();
    const created = await api<{ id: string }>(`/api/workflows/${workflow!.id}/run`, { method: "POST" });
    setExecution({ id: created.id, status: "queued" });
  }

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-medium">{workflow.name}</h1>
          <p className="text-sm text-muted">Steps run in dependency order. A condition chooses the true or false branch.</p>
        </div>
        <div className="flex gap-2"><Button variant="ghost" onClick={save}>Save</Button><Button onClick={run}>Run</Button></div>
      </div>
      <div className="grid gap-3 md:grid-cols-3">
        <Field label="Name"><input className={inputClass} value={workflow.name} onChange={(event) => update({ name: event.target.value })} /></Field>
        <Field label="Trigger"><select className={inputClass} value={workflow.trigger_type} onChange={(event) => update({ trigger_type: event.target.value })}><option value="manual">Manual</option><option value="schedule">Schedule</option></select></Field>
        <Field label="Cron"><input className={inputClass} value={workflow.cron || ""} onChange={(event) => update({ cron: event.target.value })} placeholder="0 7 1 * *" /></Field>
      </div>
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={workflow.enabled} onChange={(event) => update({ enabled: event.target.checked })} /> Enable schedule</label>
      <div className="flex flex-wrap gap-2">{palette.map((item) => <Button key={item.label} variant="ghost" onClick={() => add(item)}>{item.label}</Button>)}</div>
      <div className="space-y-3">
        {nodes.map((node, index) => (
          <div key={node.id}>
            {index > 0 && <div className="mx-auto h-6 w-px bg-line" />}
            <Card className="p-4">
              <div className="flex items-center justify-between"><p className="text-sm font-medium">{String(node.data.label || node.type)}</p><Badge status={node.type} /></div>
              <p className="mt-1 text-xs text-muted">{node.type === "tool" ? String(node.data.tool) : node.type === "files" ? `Tags: ${(node.data.tags as string[] | undefined)?.join(", ") || "none"}` : node.id}</p>
            </Card>
          </div>
        ))}
      </div>
      {execution && <Card className="p-4"><p className="text-sm">Run status: {execution.status}</p>{execution.error && <p className="mt-2 text-sm">{execution.error}</p>}{execution.node_results && <ul className="mt-2 space-y-1 text-sm text-muted">{Object.entries(execution.node_results).map(([id, result]) => <li key={id}>{id}: {result.error || result.narrative || "done"}</li>)}</ul>}</Card>}
    </div>
  );
}
