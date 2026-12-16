"use client";

import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Badge, Button, Card, ErrorNote, Loading } from "@/components/ui";
import { api } from "@/lib/api";

type FileDetail = { id: string; filename: string; extension: string; size_bytes: number; tags: string[]; profile_status: string; profile?: { sheets?: { name: string; profile: { rows: number; duplicate_rows: number; columns: { name: string; missing: number }[] }; warnings: string[] }[] }; profile_error?: string };

export default function DocumentDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [file, setFile] = useState<FileDetail | null>(null);
  const [question, setQuestion] = useState("What does this document contain?");
  const [error, setError] = useState("");
  useEffect(() => { api<FileDetail>(`/api/files/${params.id}`).then(setFile).catch((err) => setError(err.message)); }, [params.id]);

  async function ask() {
    const task = await api<{ id: string }>("/api/files/ask", { method: "POST", body: JSON.stringify({ question, file_ids: [params.id] }) });
    router.push(`/command/${task.id}`);
  }
  async function remove() {
    await api(`/api/files/${params.id}/delete-request`, { method: "POST" });
    router.push("/approvals");
  }
  if (error) return <ErrorNote message={error} />;
  if (!file) return <Loading />;
  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between"><div><h1 className="text-2xl font-medium">{file.filename}</h1><p className="text-sm text-muted">{file.extension} · {file.size_bytes} bytes · {(file.tags || []).join(", ") || "no tags"}</p></div><Badge status={file.profile_status} /></div>
      <div className="flex gap-2"><a className="rounded-md border border-line px-3 py-2 text-sm" href={`/api/files/${file.id}/download`}>Download</a><Button variant="danger" onClick={remove}>Request deletion</Button></div>
      {file.profile_error && <ErrorNote message={file.profile_error} />}
      {file.profile?.sheets?.map((sheet) => (
        <Card key={sheet.name} className="p-4">
          <p className="font-medium">{sheet.name}</p>
          <p className="text-sm text-muted">{sheet.profile.rows} rows · {sheet.profile.duplicate_rows} duplicate rows</p>
          <ul className="mt-2 text-sm">{sheet.profile.columns.map((column) => <li key={column.name}>{column.name} · {column.missing} missing</li>)}</ul>
          {sheet.warnings?.map((warning) => <p key={warning} className="mt-2 text-sm text-muted">{warning}</p>)}
        </Card>
      ))}
      <Card className="p-4">
        <h2 className="text-sm font-medium">Ask this document</h2>
        <textarea className="mt-3 min-h-24 w-full rounded-md border border-line bg-bg p-3 text-sm" value={question} onChange={(event) => setQuestion(event.target.value)} />
        <Button className="mt-3" onClick={ask}>Ask</Button>
      </Card>
    </div>
  );
}
