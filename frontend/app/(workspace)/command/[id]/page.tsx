"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Badge, Button, Card, ErrorNote, Loading } from "@/components/ui";
import { ResultView, type Result } from "@/components/result";
import { api } from "@/lib/api";

type Subtask = { id: string; key: string; description: string; agent_slug: string; tool_name: string; status: string; retry_count: number; execution_ms: number | null; error?: string | null; depends_on: string[]; output?: Result | null };
type Task = { id: string; instruction: string; objective?: string; status: string; planner?: string; narrative_source?: string; error?: string; interpretation?: { objective?: string; intents?: string[]; clarifying_question?: string }; result?: Result | null; subtasks: Subtask[]; documents: { id: string; filename: string; kind: string }[] };

export default function CommandDetailPage() {
  const params = useParams<{ id: string }>();
  const [task, setTask] = useState<Task | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    let stop = false;
    async function load() {
      try {
        const next = await api<Task>(`/api/tasks/${params.id}`);
        if (!stop) setTask(next);
      } catch (err) {
        if (!stop) setError(err instanceof Error ? err.message : "Could not load the task.");
      }
    }
    load();
    const timer = window.setInterval(load, 2000);
    return () => { stop = true; window.clearInterval(timer); };
  }, [params.id]);

  if (error) return <ErrorNote message={error} />;
  if (!task) return <Loading label="Loading execution" />;
  const terminal = ["completed", "completed_with_exceptions", "failed", "cancelled", "needs_input"].includes(task.status);
  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-medium">Execution</h1>
          <p className="mt-1 max-w-3xl text-sm text-muted">{task.instruction}</p>
        </div>
        <Badge status={task.status} />
      </div>
      {!terminal && <Button variant="ghost" onClick={() => api(`/api/tasks/${task.id}/cancel`, { method: "POST" })}>Cancel</Button>}
      <ol className="space-y-4">
        <li><Card className="p-4"><p className="text-xs uppercase tracking-wide text-muted">1 · Understanding</p><p className="mt-2 text-sm">{task.interpretation?.clarifying_question || task.objective || task.interpretation?.objective || "Reading the instruction."}</p><p className="mt-2 text-xs text-muted">Planner: {task.planner || "pending"}{task.narrative_source ? ` · summary: ${task.narrative_source}` : ""}</p></Card></li>
        <li><Card className="p-4"><p className="text-xs uppercase tracking-wide text-muted">2 · Execution plan</p><ul className="mt-3 space-y-2">{task.subtasks.map((step, index) => <li key={step.id} className="text-sm"><span className="text-muted">Task {index + 1}.</span> {step.description} <span className="text-muted">Assigned to {step.agent_slug}. Depends on {step.depends_on.join(", ") || "nothing"}.</span></li>)}{task.subtasks.length === 0 && <li className="text-sm text-muted">The plan has not been written yet.</li>}</ul></Card></li>
        <li><Card className="p-4"><p className="text-xs uppercase tracking-wide text-muted">3 · Live execution</p><div className="mt-3 space-y-2">{task.subtasks.map((step) => (
          <button key={step.id} className="w-full rounded-md border border-line p-3 text-left" onClick={() => setOpen(open === step.id ? null : step.id)}>
            <div className="flex items-center justify-between gap-3"><span className="text-sm">{step.agent_slug} · {step.tool_name}</span><Badge status={step.status} /></div>
            <p className="mt-1 text-xs text-muted">{step.execution_ms ? `${(step.execution_ms / 1000).toFixed(1)}s` : "Not finished"}{step.retry_count ? ` · ${step.retry_count} retries` : ""}{step.error ? ` · ${step.error}` : ""}</p>
            {open === step.id && <div className="mt-3"><ResultView result={step.output} /></div>}
          </button>
        ))}</div></Card></li>
        <li><Card className="p-4"><p className="text-xs uppercase tracking-wide text-muted">4 · Quality control</p><p className="mt-2 text-sm text-muted">The analyst recomputes specialist tables. A model summary is kept only when every number already appears in those calculations. Planner recorded: {task.planner || "—"}.</p>{task.error && <p className="mt-2 text-sm">{task.error}</p>}</Card></li>
        <li><Card className="p-4"><p className="text-xs uppercase tracking-wide text-muted">5 · Final results</p><div className="mt-3"><ResultView result={{ ...task.result, documents: task.documents }} /></div></Card></li>
      </ol>
    </div>
  );
}
