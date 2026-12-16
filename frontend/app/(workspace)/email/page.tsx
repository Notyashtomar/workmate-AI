"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Badge, Button, Card, Empty, ErrorNote, Loading } from "@/components/ui";
import { api } from "@/lib/api";

type Message = { message_id?: string; from?: string; subject?: string; date?: string; body?: string };
type Inbox = { connected: boolean; source: string; messages: Message[]; detail?: string; missing?: string[] };

export default function EmailPage() {
  const router = useRouter();
  const [inbox, setInbox] = useState<Inbox | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { api<Inbox>("/api/email/messages").then(setInbox).catch((err) => setError(err.message)); }, []);

  async function review() {
    const files = await api<{ id: string; tags: string[] }[]>("/api/files");
    const file_ids = files.filter((file) => (file.tags || []).includes("email")).map((file) => file.id);
    const task = await api<{ id: string }>("/api/tasks", { method: "POST", body: JSON.stringify({ instruction: "Review my pending emails, identify messages requiring a response and draft professional replies.", file_ids }) });
    router.push(`/command/${task.id}`);
  }

  if (error) return <ErrorNote message={error} />;
  if (!inbox) return <Loading />;
  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between">
        <div>
          <h1 className="text-2xl font-medium">Email Operations</h1>
          <p className="text-sm text-muted">Source: {inbox.source}. Drafts are not sent. A send requires approval and a connected mailbox.</p>
        </div>
        <Button onClick={review}>Review and draft</Button>
      </div>
      {!inbox.connected && <ErrorNote message={`${inbox.detail || "No live mailbox is connected."} ${inbox.missing?.length ? `Missing: ${inbox.missing.join(", ")}.` : ""} Imported files are shown separately and are not a live inbox.`} />}
      {inbox.messages.length === 0 ? <Empty title="No messages" body="Connect Gmail or Outlook, or upload .eml files tagged email." /> : (
        <div className="space-y-3">{inbox.messages.map((message) => (
          <Card key={message.message_id || message.subject} className="p-4">
            <div className="flex items-center justify-between"><p className="font-medium">{message.subject || "(no subject)"}</p><Badge status={inbox.connected ? "connected" : "imported"} /></div>
            <p className="text-sm text-muted">{message.from} · {message.date}</p>
            <p className="mt-2 text-sm">{message.body}</p>
          </Card>
        ))}</div>
      )}
    </div>
  );
}
