"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, ErrorNote, inputClass } from "@/components/ui";
import { api } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("demo@workmate.ai");
  const [password, setPassword] = useState("ChangeMe-Workmate-19");
  const [error, setError] = useState("");

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    try {
      await api("/api/auth/login", { method: "POST", body: JSON.stringify({ email, password }) });
      router.replace("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed.");
    }
  }

  return (
    <main className="grid min-h-screen md:grid-cols-2">
      <section className="hidden flex-col justify-between bg-accent p-12 text-white dark:text-[#10211f] md:flex">
        <p className="text-sm font-medium">Workmate AI</p>
        <div>
          <h1 className="max-w-md text-4xl font-medium leading-tight">Delegate the operational work. Keep the decision.</h1>
          <p className="mt-4 max-w-md text-sm leading-6 opacity-80">Specialist employees plan, calculate, and draft. Sending, deleting, and external changes wait for approval.</p>
        </div>
        <p className="text-xs opacity-70">Local demonstration accounts are seeded on first startup.</p>
      </section>
      <section className="flex items-center justify-center px-6">
        <form onSubmit={submit} className="w-full max-w-sm space-y-4">
          <div>
            <h2 className="text-2xl font-medium">Sign in</h2>
            <p className="mt-1 text-sm text-muted">Use a workspace account.</p>
          </div>
          {error && <ErrorNote message={error} />}
          <input className={inputClass} value={email} onChange={(event) => setEmail(event.target.value)} type="email" required aria-label="Email" />
          <input className={inputClass} value={password} onChange={(event) => setPassword(event.target.value)} type="password" required aria-label="Password" />
          <Button className="w-full" type="submit">Continue</Button>
          <p className="text-sm text-muted">No account? <Link className="text-ink underline" href="/register">Create a workspace</Link></p>
          <p className="text-xs leading-5 text-muted">Seeded local accounts: demo@workmate.ai (owner), manager@workmate.ai, analyst@workmate.ai. Password: ChangeMe-Workmate-19. Change it before any shared deployment.</p>
        </form>
      </section>
    </main>
  );
}
