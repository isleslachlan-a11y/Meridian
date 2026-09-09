// Error categorization for the query-history load failure fix. Purely
// additive: ApiError extends Error, so every existing
// `err instanceof Error ? err.message : String(err)` call site elsewhere
// in this codebase keeps working identically, unchanged. New consumers
// (QueryHistoryPanel.tsx, Chat.tsx's conversation load) read `.category`
// for a specific message and a retry affordance instead of a raw string.
export type ApiErrorCategory = "network" | "auth" | "server" | "unknown";

export class ApiError extends Error {
  category: ApiErrorCategory;
  status?: number;

  constructor(message: string, category: ApiErrorCategory, status?: number) {
    super(message);
    this.name = "ApiError";
    this.category = category;
    this.status = status;
  }
}

/** Classify any caught error into a user-meaningful category.
 *
 * A native fetch() TypeError means no HTTP response was ever received at
 * all (DNS/connection failure, CORS block, mixed content) -- "network".
 * This is the exact failure class behind "TypeError: Failed to fetch": it
 * is NOT a backend-returned message, so it is never routed through
 * ApiError/extractErrorDetail (jsonFetch never gets far enough to build
 * one). An ApiError (thrown by jsonFetch for a received-but-non-ok HTTP
 * response) already carries its real category. Anything else defaults to
 * "unknown" rather than guessing from message text.
 */
export function categorizeError(err: unknown): { category: ApiErrorCategory; message: string } {
  if (err instanceof ApiError) {
    return { category: err.category, message: err.message };
  }
  if (err instanceof TypeError) {
    return { category: "network", message: err.message };
  }
  return { category: "unknown", message: err instanceof Error ? err.message : String(err) };
}

export const CATEGORY_LABEL: Record<ApiErrorCategory, string> = {
  network: "Network error",
  auth: "Authentication error",
  server: "Server error",
  unknown: "Error",
};
