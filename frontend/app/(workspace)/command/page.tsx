"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Badge, Button, Card, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { formatWhen } from "@/lib/utils";

type FileRow = { id: string; filename: string; tags: string[] };
type TaskRow = { id: string; instruction: string; status: string; created_at: string };

const examples = [
  "Analyse the two uploaded monthly operational reports. Compare flight volumes across stations, calculate operational KPIs, identify the five stations with the largest deviations, prepare an Excel report and generate a management summary.",
  "Analyse my uploaded expense statements, categorise transactions, identify unusual spending and prepare a monthly expense report.",
  "Review my pending emails, identify messages requiring a response and draft professional replies.",
  "Research the AI automation market in India and prepare a competitor comparison of ten relevant companies.",
  "Analyse my project tracker, identify overdue activities, highlight potential delays and generate a weekly status report.",
];

export default function CommandPage() {
  const router = useRouter();
  const [instruction, setInstruction] = useState(examples[0]);
  const [files, setFiles] = useState<FileRow[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [tasks, setTasks] = useState<TaskRow[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<FileRow[]>("/api/files").then((rows) => {
      setFiles(rows);
      setSelected(rows.filter((row) => (row.tags || []).includes("operations")).map((row) => row.id));
    }).catch(() => undefined);
    api<TaskRow[]>("/api/tasks").then(setTasks).catch(() => undefined);
  }, []);

  async function run() {
    setBusy(true);
    setError("");
    try {
      const task = await api<{ id: string }>("/api/tasks", { method: "POST", body: JSON.stringify({ instruction, file_ids: selected, idempotency_key: crypto.randomUUID() }) });
      router.push(`/command/${task.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The task could not be queued.");
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-medium">Task Command Centre</h1>
        <p className="text-sm text-muted">Write the outcome. Workmate plans the specialist steps and runs them.</p>
      </div>
      <Card className="p-4">
        <textarea className="min-h-36 w-full resize-y bg-transparent text-sm leading-6 outline-none" value={instruction} onChange={(event) => setInstruction(event.target.value)} onKeyDown={(event) => { if ((event.metaKey || event.ctrlKey) && event.key === "Enter") run(); }} />
        <div className="mt-3 flex flex-wrap gap-2">
          {files.map((file) => (
            <button key={file.id} type="button" onClick={() => setSelected((current) => current.includes(file.id) ? current.filter((id) => id !== file.id) : [...current, file.id])} className={`rounded-full border px-3 py-1 text-xs ${selected.includes(file.id) ? "border-accent bg-accent-2" : "border-line"}`}>{file.filename}</button>
          ))}
        </div>
        <div className="mt-4 flex items-center justify-between">
          <p className="text-xs text-muted">{selected.length} files attached · Ctrl+Enter to run</p>
          <Button onClick={run} disabled={busy || !instruction.trim()}>{busy ? "Queuing" : "Run workforce"}</Button>
        </div>
        {error && <div className="mt-3"><ErrorNote message={error} /></div>}
      </Card>
      <div className="flex flex-wrap gap-2">
        {examples.map((example) => <button key={example} className="rounded-md border border-line px-2 py-1 text-left text-xs text-muted hover:text-ink" onClick={() => setInstruction(example)}>{example.slice(0, 72)}…</button>)}
      </div>
      <div>
        <h2 className="text-sm font-medium">Recent instructions</h2>
        <ul className="mt-2 divide-y divide-line">
          {tasks.map((task) => (
            <li key={task.id} className="flex items-center justify-between gap-3 py-2">
              <Link href={`/command/${task.id}`} className="text-sm hover:underline">{task.instruction}</Link>
              <span className="shrink-0 text-xs text-muted">{formatWhen(task.created_at)} <Badge status={task.status} /></span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
