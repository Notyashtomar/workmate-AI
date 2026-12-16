export class ApiError extends Error {
  code?: string;
  missing?: string[];
  status: number;

  constructor(message: string, status: number, code?: string, missing?: string[]) {
    super(message);
    this.status = status;
    this.code = code;
    this.missing = missing;
  }
}

export async function api<T>(path: string, init?: RequestInit, retried = false): Promise<T> {
  const headers = new Headers(init?.headers);
  headers.set("X-Workmate-Request", "1");
  if (init?.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(path, { ...init, headers, credentials: "include" });
  if (response.status === 401 && !retried && !path.startsWith("/api/auth/")) {
    const refreshed = await fetch("/api/auth/refresh", { method: "POST", credentials: "include", headers: { "X-Workmate-Request": "1" } });
    if (refreshed.ok) return api<T>(path, init, true);
    if (typeof window !== "undefined") window.location.assign("/login");
    throw new ApiError("Sign in required.", 401);
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    const detail = payload.detail;
    const message = typeof detail === "string" ? detail : detail?.message || response.statusText || "Request failed.";
    const extra = Array.isArray(detail) ? detail.map((item) => item.msg).join(" ") : message;
    throw new ApiError(extra, response.status, typeof detail === "object" ? detail?.code : undefined, typeof detail === "object" ? detail?.missing : undefined);
  }
  if (response.status === 204) return undefined as T;
  const type = response.headers.get("content-type") || "";
  if (!type.includes("application/json")) return undefined as T;
  return response.json();
}
