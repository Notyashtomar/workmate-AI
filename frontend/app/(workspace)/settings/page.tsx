"use client";

import { useEffect, useState } from "react";
import { Button, Card, ErrorNote, Field, inputClass, Loading } from "@/components/ui";
import { api } from "@/lib/api";

type Me = { full_name: string; email: string; organisation?: { id: string; name: string; role: string; permissions: string[] } };
type Member = { user_id: string; email: string; full_name: string; role: string };
type Memory = { id: string; scope: string; key: string; content: string; agent_slug?: string };
type Status = { openai: boolean; openai_model?: string; search: string; encryption: boolean; database_dialect: string; database_fallback: boolean; redis: boolean };

export default function SettingsPage() {
  const [me, setMe] = useState<Me | null>(null);
  const [status, setStatus] = useState<Status | null>(null);
  const [members, setMembers] = useState<Member[]>([]);
  const [memory, setMemory] = useState<Memory[]>([]);
  const [orgName, setOrgName] = useState("");
  const [member, setMember] = useState({ email: "", full_name: "", role: "analyst", password: "" });
  const [note, setNote] = useState({ scope: "organisation", key: "", content: "" });
  const [error, setError] = useState("");

  function load() {
    api<Me>("/api/auth/me").then((row) => { setMe(row); setOrgName(row.organisation?.name || ""); });
    api<Status>("/api/system/status").then(setStatus).catch(() => undefined);
    api<Member[]>("/api/members").then(setMembers).catch(() => undefined);
    api<Memory[]>("/api/memory").then(setMemory).catch(() => undefined);
  }
  useEffect(load, []);

  if (!me) return <Loading />;
  return (
    <div className="space-y-6">
      <div><h1 className="text-2xl font-medium">Settings</h1><p className="text-sm text-muted">{me.full_name} · {me.email} · {me.organisation?.role}</p></div>
      {error && <ErrorNote message={error} />}
      <Card className="space-y-2 p-4 text-sm">
        <p>Database: {status?.database_dialect}{status?.database_fallback ? " (local fallback)" : ""}</p>
        <p>Redis: {status?.redis ? "connected" : "not connected, limits stay in this process"}</p>
        <p>Language model: {status?.openai ? status.openai_model : "not configured — plans and summaries use the local rules"}</p>
        <p>Search: {status?.search === "tavily" ? "Tavily" : "best-effort public search; failures are reported"}</p>
        <p>Token encryption: {status?.encryption ? "configured" : "not configured — OAuth cannot be stored"}</p>
      </Card>
      <Card className="space-y-3 p-4">
        <Field label="Organisation name"><input className={inputClass} value={orgName} onChange={(event) => setOrgName(event.target.value)} /></Field>
        <Button variant="ghost" onClick={async () => { try { await api("/api/organisation", { method: "PATCH", body: JSON.stringify({ name: orgName }) }); load(); } catch (err) { setError(err instanceof Error ? err.message : "Could not rename."); } }}>Save organisation</Button>
      </Card>
      <Card className="space-y-3 p-4">
        <h2 className="font-medium">Members</h2>
        <ul className="text-sm">{members.map((person) => <li key={person.user_id}>{person.full_name} · {person.email} · {person.role}</li>)}</ul>
        <div className="grid gap-2 md:grid-cols-2">
          <input className={inputClass} placeholder="Name" value={member.full_name} onChange={(event) => setMember({ ...member, full_name: event.target.value })} />
          <input className={inputClass} placeholder="Email" value={member.email} onChange={(event) => setMember({ ...member, email: event.target.value })} />
          <input className={inputClass} placeholder="Temporary password" value={member.password} onChange={(event) => setMember({ ...member, password: event.target.value })} />
          <select className={inputClass} value={member.role} onChange={(event) => setMember({ ...member, role: event.target.value })}><option>admin</option><option>manager</option><option>analyst</option><option>member</option></select>
        </div>
        <Button variant="ghost" onClick={async () => { try { await api("/api/members", { method: "POST", body: JSON.stringify(member) }); setMember({ email: "", full_name: "", role: "analyst", password: "" }); load(); } catch (err) { setError(err instanceof Error ? err.message : "Could not add the member."); } }}>Add member</Button>
      </Card>
      <Card className="space-y-3 p-4">
        <h2 className="font-medium">Organisational memory</h2>
        <p className="text-sm text-muted">KPI definitions live at kpi.definitions. The primary operational measure lives at mis.primary_metric.</p>
        <ul className="space-y-2 text-sm">{memory.map((item) => <li key={item.id} className="flex items-start justify-between gap-3"><span><strong>{item.scope}:{item.key}</strong> — {item.content.slice(0, 180)}</span><button className="text-xs text-muted" onClick={async () => { await api(`/api/memory/${item.id}`, { method: "DELETE" }); load(); }}>Remove</button></li>)}</ul>
        <div className="grid gap-2">
          <select className={inputClass} value={note.scope} onChange={(event) => setNote({ ...note, scope: event.target.value })}><option>organisation</option><option>user</option><option>agent</option></select>
          <input className={inputClass} placeholder="Key" value={note.key} onChange={(event) => setNote({ ...note, key: event.target.value })} />
          <textarea className="min-h-24 rounded-md border border-line px-3 py-2 text-sm" placeholder="Content" value={note.content} onChange={(event) => setNote({ ...note, content: event.target.value })} />
        </div>
        <Button variant="ghost" onClick={async () => { try { await api("/api/memory", { method: "POST", body: JSON.stringify(note) }); setNote({ scope: "organisation", key: "", content: "" }); load(); } catch (err) { setError(err instanceof Error ? err.message : "Could not save memory."); } }}>Save memory</Button>
      </Card>
    </div>
  );
}
