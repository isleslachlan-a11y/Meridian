// Minimal API client -- DUPLICATED (not imported) from the single function
// this app's relocated demo page actually needs out of frontend/lib/api.ts,
// per this app's "no cross-imports" constraint. frontend/lib/api.ts carries
// the whole product app's API surface (auth headers, SSE streaming,
// projects/conversations/calculators/etc.) -- none of that belongs here.
// postDemoRequest() itself was already public/no-auth in the original (see
// its own comment there), so this extraction changes no behaviour.

// Points at the FastAPI backend behind app.meridian.engineer -- this app has
// no backend of its own. Falls back to a local dev default; set
// NEXT_PUBLIC_API_BASE=https://app.meridian.engineer for production builds.
export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000";

export interface DemoRequestBody {
  name: string;
  email: string;
  firm: string;
  discipline: string;
  // Honeypot — always "" from a real submission (see DemoRequestForm.tsx's
  // hidden `website` field). A non-empty value means a bot filled every
  // input on the page; backend/app/routers/demo_request.py silently drops
  // those without storing or emailing.
  website?: string;
}

function extractErrorDetail(data: unknown): string {
  const d = data as { detail?: unknown };
  if (typeof d?.detail === "string") return d.detail;
  if (Array.isArray(d?.detail)) {
    return d.detail
      .map((e: { loc?: unknown[]; msg?: string }) => `${e.loc?.join(".") ?? "field"}: ${e.msg ?? "invalid"}`)
      .join("; ");
  }
  return JSON.stringify(data);
}

/** Public — no auth header (marketing demo request form). */
export async function postDemoRequest(body: DemoRequestBody): Promise<void> {
  const resp = await fetch(`${API_BASE}/demo-request`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    const data = await resp.json().catch(() => ({}));
    throw new Error(extractErrorDetail(data));
  }
}
