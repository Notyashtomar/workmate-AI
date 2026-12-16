"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Card, Empty, ErrorNote, Loading } from "@/components/ui";
import { api } from "@/lib/api";
import { formatWhen } from "@/lib/utils";

type Overview = {
  tasks_completed: number;
  tasks_running: number;
  tasks_failed: number;
  tasks_awaiting_approval: number;
  average_execution_seconds: number | null;
  pending_approvals: number;
  department_activity: { department: string; subtasks: number }[];
  agent_utilisation: { name: string; assigned: number; succeeded: number; failed: number; average_seconds: number | null }[];
  recent_tasks: { id: string; instruction: string; status: string; created_at: string }[];
};

export default function OverviewPage() {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api<Overview>("/api/analytics/overview").then(setData).catch((err) => setError(err.message));
  }, []);

  if (error) return <ErrorNote message={error} />;
  if (!data) return <Loading label="Loading workspace" />;
  const metrics = [
    ["Completed", data.tasks_completed],
    ["Running or queued", data.tasks_running],
    ["Failed", data.tasks_failed],
    ["Awaiting approval", data.tasks_awaiting_approval],
    ["Pending approvals", data.pending_approvals],
    ["Average execution", data.average_execution_seconds === null ? "—" : `${data.average_execution_seconds}s`],
  ];
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-medium">Overview</h1>
        <p className="text-sm text-muted">Counts come from recorded executions in this workspace.</p>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        {metrics.map(([label, value]) => (
          <Card key={String(label)} className="px-4 py-3">
            <p className="text-xs text-muted">{label}</p>
            <p className="tabular mt-1 text-2xl font-medium">{value}</p>
          </Card>
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card className="p-4">
          <h2 className="text-sm font-medium">Department activity</h2>
          {data.department_activity.length === 0 ? <p className="mt-3 text-sm text-muted">No specialist work has been recorded yet.</p> : (
            <ul className="mt-3 space-y-2">
              {data.department_activity.map((row) => (
                <li key={row.department} className="flex items-center justify-between text-sm">
                  <span>{row.department}</span>
                  <span className="tabular text-muted">{row.subtasks}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card className="p-4">
          <h2 className="text-sm font-medium">Recent work</h2>
          {data.recent_tasks.length === 0 ? <Empty title="No tasks yet" body="Open the command centre and delegate a piece of work." /> : (
            <ul className="mt-3 divide-y divide-line">
              {data.recent_tasks.map((task) => (
                <li key={task.id} className="flex items-start justify-between gap-3 py-2">
                  <Link href={`/command/${task.id}`} className="text-sm hover:underline">{task.instruction}</Link>
                  <div className="shrink-0 text-right">
                    <Badge status={task.status} />
                    <p className="mt-1 text-xs text-muted">{formatWhen(task.created_at)}</p>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      <Card className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="text-xs uppercase tracking-wide text-muted"><tr><th className="px-4 py-2">Employee</th><th>Assigned</th><th>Succeeded</th><th>Failed</th><th>Avg seconds</th></tr></thead>
          <tbody>
            {data.agent_utilisation.map((agent) => (
              <tr key={agent.name} className="border-t border-line">
                <td className="px-4 py-2">{agent.name}</td>
                <td className="tabular">{agent.assigned}</td>
                <td className="tabular">{agent.succeeded}</td>
                <td className="tabular">{agent.failed}</td>
                <td className="tabular">{agent.average_seconds ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
