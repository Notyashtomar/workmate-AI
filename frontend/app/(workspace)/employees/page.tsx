"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Card, ErrorNote, Loading } from "@/components/ui";
import { api } from "@/lib/api";

type Employee = { id: string; name: string; title: string; department: string; kind: string; description: string; status: string; capabilities: string[]; assigned: number; succeeded: number; failed: number; average_seconds: number | null };

export default function EmployeesPage() {
  const [rows, setRows] = useState<Employee[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { api<Employee[]>("/api/employees").then(setRows).catch((err) => setError(err.message)); }, []);
  if (error) return <ErrorNote message={error} />;
  if (!rows) return <Loading />;
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-medium">My AI Employees</h1>
        <p className="text-sm text-muted">The orchestrator delegates. Specialists do the work. Figures are from recorded tasks.</p>
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        {rows.map((employee) => (
          <Link key={employee.id} href={`/employees/${employee.id}`}>
            <Card className="h-full p-4 hover:bg-surface-2">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="font-medium">{employee.name}</p>
                  <p className="text-sm text-muted">{employee.title} · {employee.department}</p>
                </div>
                <Badge status={employee.status} />
              </div>
              <p className="mt-3 text-sm leading-6">{employee.description}</p>
              <p className="mt-3 text-xs text-muted tabular">{employee.assigned} assigned · {employee.succeeded} succeeded · {employee.failed} failed · avg {employee.average_seconds ?? "—"}s</p>
            </Card>
          </Link>
        ))}
      </div>
    </div>
  );
}
