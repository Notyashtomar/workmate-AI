"use client";

import { useEffect, useState } from "react";
import { Badge, Button, Card, Empty, ErrorNote, Loading } from "@/components/ui";
import { api } from "@/lib/api";

type Approval = { id: string; title: string; action_type: string; details: Record<string, string>; consequences: string; status: string; requested_by_agent: string; self_approved: boolean; decision_note?: string };

export default function ApprovalsPage() {
  const [rows, setRows] = useState<Approval[] | null>(null);
  const [error, setError] = useState("");
  const [drafts, setDrafts] = useState<Record<string, { to?: string; subject?: string; body?: string }>>({});

  function load() { api<Approval[]>("/api/approvals").then(setRows).catch((err) => setError(err.message)); }
  useEffect(load, []);

  async function decide(id: string, decision: "approved" | "rejected") {
    setError("");
    try {
      await api(`/api/approvals/${id}/decide`, { method: "POST", body: JSON.stringify({ decision, edited_payload: drafts[id] || undefined }) });
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "The decision was not recorded.");
    }
  }

  if (!rows && !error) return <Loading />;
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-medium">Approvals</h1>
        <p className="text-sm text-muted">The backend checks the decision. Hiding a button is not the control. If another approver exists, you cannot approve your own request.</p>
      </div>
      {error && <ErrorNote message={error} />}
      {rows && rows.length === 0 && <Empty title="No approval requests" body="Sensitive actions such as sending mail or deleting a file appear here." />}
      {rows?.map((row) => (
        <Card key={row.id} className="space-y-3 p-4">
          <div className="flex items-start justify-between"><div><p className="font-medium">{row.title}</p><p className="text-sm text-muted">{row.requested_by_agent} · {row.action_type}</p></div><Badge status={row.status} /></div>
          <p className="text-sm">{row.consequences}</p>
          {row.action_type === "email.send" && row.status === "pending" ? (
            <div className="grid gap-2">
              <input className="rounded-md border border-line px-3 py-2 text-sm" defaultValue={row.details.to || ""} placeholder="One recipient" onChange={(event) => setDrafts((current) => ({ ...current, [row.id]: { ...row.details, ...current[row.id], to: event.target.value } }))} />
              <input className="rounded-md border border-line px-3 py-2 text-sm" defaultValue={row.details.subject || ""} onChange={(event) => setDrafts((current) => ({ ...current, [row.id]: { ...row.details, ...current[row.id], subject: event.target.value } }))} />
              <textarea className="min-h-28 rounded-md border border-line px-3 py-2 text-sm" defaultValue={row.details.body || ""} onChange={(event) => setDrafts((current) => ({ ...current, [row.id]: { ...row.details, ...current[row.id], body: event.target.value } }))} />
            </div>
          ) : <pre className="overflow-x-auto rounded-md bg-bg p-3 text-xs">{JSON.stringify(row.details, null, 2)}</pre>}
          {row.status === "pending" && <div className="flex gap-2"><Button onClick={() => decide(row.id, "approved")}>Approve</Button><Button variant="ghost" onClick={() => decide(row.id, "rejected")}>Reject</Button></div>}
          {row.self_approved && <p className="text-xs text-muted">Approved by the requester because no other approver exists.</p>}
        </Card>
      ))}
    </div>
  );
}
