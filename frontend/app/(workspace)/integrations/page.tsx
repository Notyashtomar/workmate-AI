"use client";

import { useEffect, useState } from "react";
import { Badge, Button, Card, ErrorNote, Loading } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { formatWhen } from "@/lib/utils";

type Integration = { provider: string; name: string; group: string; capabilities: string[]; status: string; missing: string[]; scopes: string[]; account?: string; last_sync_at?: string; last_error?: string; target?: string };

export default function IntegrationsPage() {
  const [rows, setRows] = useState<Integration[] | null>(null);
  const [error, setError] = useState("");
  const [connection, setConnection] = useState("");
  const [sql, setSql] = useState("SELECT 1");
  const [queryRows, setQueryRows] = useState<Record<string, unknown>[] | null>(null);

  function load() { api<Integration[]>("/api/integrations").then(setRows).catch((err) => setError(err.message)); }
  useEffect(load, []);

  async function connect(provider: string) {
    setError("");
    try {
      const result = await api<{ authorization_url: string }>(`/api/integrations/${provider}/connect`, { method: "POST" });
      window.location.assign(result.authorization_url);
    } catch (err) {
      const missing = err instanceof ApiError && err.missing?.length ? ` Missing: ${err.missing.join(", ")}.` : "";
      setError(`${err instanceof Error ? err.message : "Connection failed."}${missing}`);
    }
  }

  if (!rows && !error) return <Loading />;
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-medium">Integrations</h1>
        <p className="text-sm text-muted">OAuth tokens stay on the server. Passwords are never collected. Unconfigured providers stay disconnected.</p>
      </div>
      {error && <ErrorNote message={error} />}
      <div className="grid gap-3 md:grid-cols-2">
        {rows?.map((row) => (
          <Card key={row.provider} className="space-y-2 p-4">
            <div className="flex items-start justify-between"><div><p className="font-medium">{row.name}</p><p className="text-xs text-muted">{row.group}</p></div><Badge status={row.status} /></div>
            <ul className="text-sm text-muted">{row.capabilities.map((item) => <li key={item}>{item}</li>)}</ul>
            {row.account && <p className="text-sm">Account: {row.account}</p>}
            {row.target && <p className="text-sm">Target: {row.target}</p>}
            <p className="text-xs text-muted">Last sync: {formatWhen(row.last_sync_at)}{row.scopes?.length ? ` · ${row.scopes.join(", ")}` : ""}</p>
            {row.missing?.length > 0 && row.status !== "connected" && <p className="text-xs">Needs configuration: {row.missing.join(", ")}</p>}
            <div className="flex gap-2">
              {["google", "microsoft", "slack"].includes(row.provider) && row.status !== "connected" && <Button variant="ghost" onClick={() => connect(row.provider)}>Connect</Button>}
              {row.status === "connected" && <Button variant="ghost" onClick={async () => { await api(`/api/integrations/${row.provider}/disconnect`, { method: "POST" }); load(); }}>Disconnect</Button>}
            </div>
          </Card>
        ))}
      </div>
      <Card className="space-y-3 p-4">
        <h2 className="font-medium">External PostgreSQL</h2>
        <p className="text-sm text-muted">The connection string is encrypted. Only a single read-only SELECT is accepted.</p>
        <input className="w-full rounded-md border border-line px-3 py-2 text-sm" value={connection} onChange={(event) => setConnection(event.target.value)} placeholder="postgresql://user:password@host:5432/database" />
        <Button variant="ghost" onClick={async () => { try { await api("/api/integrations/postgresql", { method: "POST", body: JSON.stringify({ connection_url: connection }) }); setConnection(""); load(); } catch (err) { setError(err instanceof Error ? err.message : "Connection failed."); } }}>Test and save</Button>
        <textarea className="min-h-20 w-full rounded-md border border-line px-3 py-2 font-mono text-sm" value={sql} onChange={(event) => setSql(event.target.value)} />
        <Button variant="ghost" onClick={async () => { try { const result = await api<{ rows: Record<string, unknown>[] }>("/api/integrations/postgresql/query", { method: "POST", body: JSON.stringify({ sql }) }); setQueryRows(result.rows); } catch (err) { setError(err instanceof Error ? err.message : "Query failed."); } }}>Run saved query</Button>
        {queryRows && <pre className="overflow-x-auto rounded-md bg-bg p-3 text-xs">{JSON.stringify(queryRows, null, 2)}</pre>}
      </Card>
    </div>
  );
}
