"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Button, Card, Empty, ErrorNote, Loading } from "@/components/ui";
import { api } from "@/lib/api";
import { formatWhen } from "@/lib/utils";

type FileRow = { id: string; filename: string; extension: string; size_bytes: number; tags: string[]; profile_status: string; created_at: string };

export default function DocumentsPage() {
  const [rows, setRows] = useState<FileRow[] | null>(null);
  const [error, setError] = useState("");
  const [tags, setTags] = useState("operations");

  function load() { api<FileRow[]>("/api/files").then(setRows).catch((err) => setError(err.message)); }
  useEffect(load, []);

  async function upload(file: File) {
    const body = new FormData();
    body.append("file", file);
    body.append("tags", tags);
    await api("/api/files", { method: "POST", body });
    load();
  }

  if (error) return <ErrorNote message={error} />;
  if (!rows) return <Loading />;
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-medium">Data & Documents</h1>
        <p className="text-sm text-muted">Excel, CSV, PDF, DOCX, text, and imported email files. Macros are rejected.</p>
      </div>
      <Card className="flex flex-wrap items-center gap-3 p-4">
        <input className="rounded-md border border-line bg-surface px-3 py-2 text-sm" value={tags} onChange={(event) => setTags(event.target.value)} aria-label="Tags" />
        <label className="cursor-pointer"><Button variant="ghost">Upload<input className="hidden" type="file" onChange={(event) => { const file = event.target.files?.[0]; if (file) upload(file); }} /></Button></label>
      </Card>
      {rows.length === 0 ? <Empty title="No documents" body="Upload an operational workbook or an email export to give the workforce something real to read." /> : (
        <Card className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-xs uppercase tracking-wide text-muted"><tr><th className="px-4 py-2">File</th><th>Type</th><th>Tags</th><th>Profile</th><th>Added</th></tr></thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="border-t border-line">
                  <td className="px-4 py-2"><Link className="hover:underline" href={`/documents/${row.id}`}>{row.filename}</Link></td>
                  <td>{row.extension}</td>
                  <td>{(row.tags || []).join(", ") || "—"}</td>
                  <td><Badge status={row.profile_status} /></td>
                  <td className="text-muted">{formatWhen(row.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
