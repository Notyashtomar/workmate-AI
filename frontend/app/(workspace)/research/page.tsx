"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, Card, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";

export default function ResearchPage() {
  const router = useRouter();
  const [question, setQuestion] = useState("Research the AI automation market in India and prepare a competitor comparison of ten relevant companies.");
  const [urls, setUrls] = useState("");
  const [error, setError] = useState("");

  async function run() {
    setError("");
    const sourceNote = urls.trim() ? ` Use only these source URLs: ${urls.trim()}` : "";
    try {
      const task = await api<{ id: string }>("/api/tasks", { method: "POST", body: JSON.stringify({ instruction: `${question}${sourceNote}` }) });
      router.push(`/command/${task.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Research could not be queued.");
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-medium">Research Centre</h1>
        <p className="text-sm text-muted">Reports contain only pages that were actually retrieved. Missing companies are not invented.</p>
      </div>
      <Card className="space-y-3 p-4">
        {error && <ErrorNote message={error} />}
        <textarea className="min-h-32 w-full rounded-md border border-line bg-bg p-3 text-sm" value={question} onChange={(event) => setQuestion(event.target.value)} />
        <textarea className="min-h-20 w-full rounded-md border border-line bg-bg p-3 text-sm" value={urls} onChange={(event) => setUrls(event.target.value)} placeholder="Optional source URLs, one per line" />
        <Button onClick={run}>Start research</Button>
      </Card>
    </div>
  );
}
