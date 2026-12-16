"use client";

import { cn } from "@/lib/utils";
import { LoaderCircle } from "lucide-react";

export function Button({ className, variant = "primary", ...props }: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "danger" }) {
  const styles = {
    primary: "bg-accent text-white dark:text-[#10211f] hover:opacity-90",
    ghost: "border border-line bg-surface hover:bg-surface-2",
    danger: "bg-[var(--danger)] text-white",
  };
  return <button className={cn("inline-flex h-9 items-center justify-center gap-2 rounded-md px-3 text-sm font-medium transition disabled:opacity-50", styles[variant], className)} {...props} />;
}

export function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block space-y-1.5 text-sm">
      <span className="text-muted">{label}</span>
      {children}
    </label>
  );
}

export const inputClass = "w-full rounded-md border border-line bg-surface px-3 py-2 text-sm outline-none focus:border-accent";

export function Badge({ status }: { status: string }) {
  const tone =
    status === "completed" || status === "connected" || status === "active" || status === "approved"
      ? "text-[var(--ok)] bg-[color-mix(in_srgb,var(--ok)_12%,transparent)]"
      : status === "failed" || status === "rejected" || status === "error"
        ? "text-[var(--danger)] bg-[color-mix(in_srgb,var(--danger)_12%,transparent)]"
        : status === "awaiting_approval" || status === "completed_with_exceptions" || status === "paused" || status === "not_configured" || status === "best_effort"
          ? "text-[var(--warn)] bg-[color-mix(in_srgb,var(--warn)_14%,transparent)]"
          : "text-accent bg-accent-2";
  return <span className={cn("inline-flex rounded px-2 py-0.5 text-xs font-medium capitalize", tone)}>{status.replaceAll("_", " ")}</span>;
}

export function Card({ className, children }: { className?: string; children: React.ReactNode }) {
  return <section className={cn("rounded-lg border border-line bg-surface shadow-card", className)}>{children}</section>;
}

export function Empty({ title, body }: { title: string; body: string }) {
  return (
    <div className="rounded-lg border border-dashed border-line px-6 py-10 text-center">
      <p className="font-medium">{title}</p>
      <p className="mx-auto mt-1 max-w-md text-sm text-muted">{body}</p>
    </div>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 text-sm text-muted">
      <LoaderCircle className="h-4 w-4 animate-spin" />
      {label}
    </div>
  );
}

export function ErrorNote({ message }: { message: string }) {
  return <p className="rounded-md border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] bg-[color-mix(in_srgb,var(--danger)_8%,transparent)] px-3 py-2 text-sm">{message}</p>;
}
