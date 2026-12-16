"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useTheme } from "next-themes";
import { useEffect, useState } from "react";
import {
  Activity,
  BarChart3,
  Bell,
  CheckCheck,
  Files,
  LayoutDashboard,
  Mail,
  Moon,
  Plug,
  Search,
  Settings,
  Sun,
  Users,
  Workflow,
} from "lucide-react";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

const items = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/employees", label: "My AI Employees", icon: Users },
  { href: "/command", label: "Task Command Centre", icon: CheckCheck },
  { href: "/workflows", label: "Workflow Automation", icon: Workflow },
  { href: "/documents", label: "Data & Documents", icon: Files },
  { href: "/email", label: "Email Operations", icon: Mail },
  { href: "/research", label: "Research Centre", icon: Search },
  { href: "/reports", label: "Reports & Analytics", icon: BarChart3 },
  { href: "/approvals", label: "Approvals", icon: CheckCheck },
  { href: "/activity", label: "Activity Logs", icon: Activity },
  { href: "/integrations", label: "Integrations", icon: Plug },
  { href: "/settings", label: "Settings", icon: Settings },
];

type Me = { full_name: string; email: string; organisation?: { name: string; role: string } };
type Note = { id: string; title: string; body: string; link?: string; read_at?: string | null };

export function Shell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { theme, setTheme } = useTheme();
  const [me, setMe] = useState<Me | null>(null);
  const [notes, setNotes] = useState<Note[]>([]);
  const [open, setOpen] = useState(false);
  const [fallback, setFallback] = useState(false);

  useEffect(() => {
    api<Me>("/api/auth/me").then(setMe).catch(() => router.replace("/login"));
    api<Note[]>("/api/notifications").then(setNotes).catch(() => undefined);
    api<{ database_fallback: boolean }>("/api/system/status").then((status) => setFallback(status.database_fallback)).catch(() => undefined);
  }, [router]);

  async function logout() {
    await api("/api/auth/logout", { method: "POST" });
    router.replace("/login");
  }

  return (
    <div className="min-h-screen md:grid md:grid-cols-[240px_1fr]">
      <aside className="border-b border-line bg-surface md:sticky md:top-0 md:h-screen md:border-b-0 md:border-r">
        <div className="flex h-16 items-center gap-3 px-4">
          <span className="grid h-8 w-8 place-items-center rounded-md bg-accent text-sm font-semibold text-white dark:text-[#10211f]">W</span>
          <div>
            <p className="text-sm font-semibold tracking-tight">Workmate</p>
            <p className="text-xs text-muted">AI workforce</p>
          </div>
        </div>
        <nav className="flex gap-1 overflow-x-auto px-2 pb-3 md:block md:space-y-0.5 md:px-3">
          {items.map((item) => {
            const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            const Icon = item.icon;
            return (
              <Link key={item.href} href={item.href} className={cn("flex shrink-0 items-center gap-2 rounded-md px-2.5 py-2 text-sm", active ? "bg-accent-2 text-ink" : "text-muted hover:bg-surface-2 hover:text-ink")}>
                <Icon className="h-4 w-4" />
                {item.label}
              </Link>
            );
          })}
        </nav>
      </aside>
      <div className="min-w-0">
        <header className="flex h-16 items-center justify-between border-b border-line px-4 md:px-8">
          <p className="truncate text-sm text-muted">{me?.organisation?.name || "Workspace"} · {me?.organisation?.role}</p>
          <div className="flex items-center gap-2">
            <button className="relative rounded-md border border-line p-2" onClick={() => setOpen((value) => !value)} aria-label="Notifications">
              <Bell className="h-4 w-4" />
              {notes.some((note) => !note.read_at) && <span className="absolute right-1 top-1 h-1.5 w-1.5 rounded-full bg-accent" />}
            </button>
            <button className="rounded-md border border-line p-2" onClick={() => setTheme(theme === "dark" ? "light" : "dark")} aria-label="Toggle theme">
              {theme === "light" ? <Moon className="h-4 w-4" /> : <Sun className="h-4 w-4" />}
            </button>
            <button className="text-sm text-muted" onClick={logout}>Sign out</button>
          </div>
        </header>
        {open && (
          <div className="border-b border-line bg-surface px-4 py-3 md:px-8">
            {notes.length === 0 && <p className="text-sm text-muted">No notifications.</p>}
            {notes.slice(0, 5).map((note) => (
              <Link key={note.id} href={note.link || "/activity"} className="block py-1 text-sm" onClick={() => api(`/api/notifications/${note.id}/read`, { method: "POST" })}>
                <span className="font-medium">{note.title}</span>
                <span className="ml-2 text-muted">{note.body}</span>
              </Link>
            ))}
          </div>
        )}
        {fallback && <p className="border-b border-line bg-accent-2 px-4 py-2 text-sm md:px-8">PostgreSQL is not reachable, so this workspace is using the local SQLite database. Start Docker Compose for the PostgreSQL deployment.</p>}
        <main className="mx-auto max-w-6xl px-4 py-6 md:px-8 md:py-8">{children}</main>
      </div>
    </div>
  );
}
