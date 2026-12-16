"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Badge, Button, Card, ErrorNote, Loading } from "@/components/ui";
import { api } from "@/lib/api";
import { formatWhen } from "@/lib/utils";

type Detail = { id: string; name: string; title: string; department: string; status: string; description: string; capabilities: string[]; tools: string[]; system_instructions: string; average_seconds: number | null; history: { id: string; task_id: string; description: string; status: string; tool_name: string; execution_ms: number | null; created_at: string }[] };

export default function EmployeeDetailPage() {
  const params = useParams<{ id: string }>();
  const [employee, setEmployee] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [instructions, setInstructions] = useState("");

  function load() {
    api<Detail>(`/api/employees/${params.id}`).then((row) => { setEmployee(row); setInstructions(row.system_instructions); }).catch((err) => setError(err.message));
  }
  useEffect(load, [params.id]);

  async function save(status?: string) {
    await api(`/api/employees/${params.id}`, { method: "PATCH", body: JSON.stringify({ status, system_instructions: instructions }) });
    load();
  }

  if (error) return <ErrorNote message={error} />;
  if (!employee) return <Loading />;
  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-medium">{employee.name}</h1>
          <p className="text-sm text-muted">{employee.title} · {employee.department}</p>
        </div>
        <Badge status={employee.status} />
      </div>
      <p className="max-w-3xl text-sm leading-6">{employee.description}</p>
      <div className="flex gap-2">
        <Button variant="ghost" onClick={() => save(employee.status === "active" ? "paused" : "active")}>{employee.status === "active" ? "Pause" : "Resume"}</Button>
        <Button variant="ghost" onClick={() => save()}>Save instructions</Button>
      </div>
      <Card className="p-4">
        <h2 className="text-sm font-medium">System instructions</h2>
        <textarea className="mt-3 min-h-40 w-full rounded-md border border-line bg-bg p-3 text-sm" value={instructions} onChange={(event) => setInstructions(event.target.value)} />
      </Card>
      <Card className="p-4">
        <h2 className="text-sm font-medium">Tools</h2>
        <p className="mt-2 text-sm text-muted">{employee.tools.join(", ")}</p>
        <h2 className="mt-4 text-sm font-medium">Capabilities</h2>
        <ul className="mt-2 list-disc pl-5 text-sm">{employee.capabilities.map((item) => <li key={item}>{item}</li>)}</ul>
      </Card>
      <Card className="p-4">
        <h2 className="text-sm font-medium">Recent work</h2>
        {employee.history.length === 0 ? <p className="mt-2 text-sm text-muted">No recorded work yet. Average time appears after a completed step.</p> : (
          <ul className="mt-3 divide-y divide-line">
            {employee.history.map((item) => (
              <li key={item.id} className="flex items-center justify-between gap-3 py-2 text-sm">
                <Link href={`/command/${item.task_id}`} className="hover:underline">{item.description}</Link>
                <span className="text-muted">{item.status} · {item.execution_ms ? `${(item.execution_ms / 1000).toFixed(1)}s` : "—"} · {formatWhen(item.created_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
