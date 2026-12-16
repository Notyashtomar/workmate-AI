"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, ErrorNote, Field, inputClass } from "@/components/ui";
import { api } from "@/lib/api";

export default function RegisterPage() {
  const router = useRouter();
  const [form, setForm] = useState({ full_name: "", email: "", password: "", organisation_name: "" });
  const [error, setError] = useState("");

  function set(key: string, value: string) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    try {
      await api("/api/auth/register", { method: "POST", body: JSON.stringify(form) });
      router.replace("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create the workspace.");
    }
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-6">
      <h1 className="text-2xl font-medium">Create a workspace</h1>
      <p className="mt-1 text-sm text-muted">You will be the owner. A new organisation does not see another organisation’s files.</p>
      <form onSubmit={submit} className="mt-6 space-y-3">
        {error && <ErrorNote message={error} />}
        <Field label="Your name"><input className={inputClass} value={form.full_name} onChange={(event) => set("full_name", event.target.value)} required /></Field>
        <Field label="Work email"><input className={inputClass} type="email" value={form.email} onChange={(event) => set("email", event.target.value)} required /></Field>
        <Field label="Organisation"><input className={inputClass} value={form.organisation_name} onChange={(event) => set("organisation_name", event.target.value)} required /></Field>
        <Field label="Password"><input className={inputClass} type="password" value={form.password} onChange={(event) => set("password", event.target.value)} required /></Field>
        <Button type="submit">Create workspace</Button>
      </form>
      <Link className="mt-4 text-sm underline" href="/login">Back to sign in</Link>
    </main>
  );
}
