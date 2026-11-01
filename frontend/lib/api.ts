import type {
  CalcChain,
  CalcChainWithSteps,
  CalcReview,
  CalcReviewCreateBody,
  CalcReviewDraftDecision,
  CalcReviewPromoteBody,
  CalcReviewPromoteResult,
  CalcStepCreateBody,
  CalculatorSpecMeta,
  CardKind,
  CardTransitionRequest,
  CardTransitionResult,
  ClientRecord,
  ConversationDetail,
  ConversationSummary,
  ConversationVisibility,
  DecisionCreateBody,
  DecisionRecord,
  DecisionRecordCreateBody,
  DecisionRecordDetail,
  DecisionRecordSummary,
  DecisionRecordUpdateBody,
  DocumentSubmission,
  DrawingRecord,
  DrawingSearchParams,
  FeedbackRequestBody,
  KnowledgeCard,
  KnowledgeCardSearchParams,
  KnowledgeFacets,
  MessageCreateBody,
  MessageRecord,
  PrecedentCreateBody,
  PrecedentRecord,
  PrecedentSearchParams,
  ProjectCreateBody,
  ProjectRecord,
  ProjectUpdateBody,
  QueryRequestBody,
  ReviewQueueItem,
  SourceType,
  TenantMember,
  TenantMemberCapabilityUpdate,
  TransitionHistoryItem,
} from "./types";
import { createClient } from "./supabase/browser";
import { streamSSE } from "./sse";
import { ApiError, type ApiErrorCategory } from "./apiErrors";

export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000";

// Query-history "Network error" diagnosis (second pass), Phase 3: warn at
// app startup, not at first failure, if the resolved API base origin
// differs from the page's own origin.
//
// Gated to non-development builds only -- local dev's frontend (:3000) and
// backend (:8000) are DIFFERENT origins by design (CORS-mediated, see
// CLAUDE.md's port-pinning note), so this would fire on every single local
// dev session otherwise, training developers to ignore it. The single-
// origin production deployment (Caddy fronting both under one hostname,
// see DEPLOY.md) is the one place same-origin is actually required --
// there, a mismatch here means NEXT_PUBLIC_API_BASE was baked into the
// production bundle wrong at build time (see frontend/Dockerfile's own
// build-arg comment), and would otherwise only surface later as a
// misleading "Network error"/CORS-looking failure on whichever endpoint a
// user happens to hit first -- exactly the failure class this whole
// diagnosis pass was chasing.
if (typeof window !== "undefined" && process.env.NODE_ENV !== "development") {
  try {
    const apiOrigin = new URL(API_BASE).origin;
    if (apiOrigin !== window.location.origin) {
      console.warn(
        `[api.ts] API base origin (${apiOrigin}) differs from the page origin (${window.location.origin}). ` +
          `In this app's single-origin production deployment these must match -- NEXT_PUBLIC_API_BASE was ` +
          `almost certainly baked into this build with the wrong value. Every API call will fail (typically ` +
          `surfacing as a CORS-looking "Network error", not an obviously-configuration error) until this is ` +
          `fixed and the frontend is rebuilt.`,
      );
    }
  } catch {
    // API_BASE isn't a valid absolute URL at all -- an even more direct
    // misconfiguration than an origin mismatch. Fail loud, not silent.
    console.error(`[api.ts] NEXT_PUBLIC_API_BASE ("${API_BASE}") is not a valid URL.`);
  }
}

/** Returns { Authorization: "Bearer <token>" } for the current session,
 *  or {} if there is no active session. The FastAPI backend will 401 in the
 *  latter case, which the proxy will catch and redirect to /login. */
async function authHeaders(): Promise<Record<string, string>> {
  const { data } = await createClient().auth.getSession();
  const token = data.session?.access_token;
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function* streamQuery(body: QueryRequestBody, signal?: AbortSignal) {
  const headers = await authHeaders();
  yield* streamSSE(`${API_BASE}/query`, body, signal, headers);
}

export async function postFeedback(body: FeedbackRequestBody): Promise<void> {
  const ah = await authHeaders();
  const resp = await fetch(`${API_BASE}/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...ah },
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    throw new Error(`Feedback failed (${resp.status}): ${await resp.text()}`);
  }
}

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

async function jsonFetch<TResult>(path: string, init?: RequestInit): Promise<TResult> {
  const ah = await authHeaders();
  const url = `${API_BASE}${path}`;
  // A native fetch() failure (no HTTP response at all -- DNS/connection
  // refused, CORS block, mixed content) throws its own TypeError here,
  // unmodified -- deliberately not caught/wrapped as far as categorizeError()
  // is concerned; the try/catch below only adds a console diagnostic before
  // rethrowing the SAME error object, it never changes what's thrown or
  // what category it resolves to.
  //
  // Query-history "Network error" diagnosis (second pass): the real root
  // cause that prompted this logging turned out to be a backend crash
  // (pg_store.py's own DB connection failing), not a frontend/CORS issue at
  // all -- but "No Access-Control-Allow-Origin header" and a raw TypeError
  // here are indistinguishable from a genuine network failure at this
  // layer, and always will be for some future, different backend bug. This
  // logging exists so the NEXT occurrence -- whatever its actual cause --
  // identifies itself immediately in the console (attempted URL, page
  // origin, status or its absence) instead of requiring this same
  // from-the-wire investigation again. The user-facing message
  // (HistorySection.tsx's CATEGORY_LABEL/ERROR_HINT) is completely
  // unaffected -- this is console-only.
  let resp: Response;
  try {
    resp = await fetch(url, {
      ...init,
      headers: { "Content-Type": "application/json", ...ah },
    });
  } catch (err) {
    console.error(
      `[jsonFetch] No response received for ${url} (page origin: ${window.location.origin}). ` +
        `Likely causes: backend unreachable/down, a CORS block, or -- as diagnosed for the query-history ` +
        `"Network error" issue -- an unhandled backend exception, which Starlette returns without CORS ` +
        `headers, which the browser then reports as a CORS failure regardless of the real cause. Check the ` +
        `backend process's own terminal/logs for a traceback before assuming this is a frontend problem.`,
      err,
    );
    throw err;
  }
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    console.error(
      `[jsonFetch] ${url} responded ${resp.status} ${resp.statusText} (page origin: ${window.location.origin}).`,
    );
    const category: ApiErrorCategory =
      resp.status === 401 || resp.status === 403 ? "auth" : resp.status >= 500 ? "server" : "unknown";
    throw new ApiError(extractErrorDetail(data), category, resp.status);
  }
  return data as TResult;
}

export function listProjects(): Promise<ProjectRecord[]> {
  return jsonFetch<ProjectRecord[]>("/projects");
}

export function createProject(body: ProjectCreateBody): Promise<ProjectRecord> {
  return jsonFetch<ProjectRecord>("/projects", { method: "POST", body: JSON.stringify(body) });
}

export function getProject(id: string): Promise<ProjectRecord> {
  return jsonFetch<ProjectRecord>(`/projects/${id}`);
}

export function updateProject(id: string, body: ProjectUpdateBody): Promise<ProjectRecord> {
  return jsonFetch<ProjectRecord>(`/projects/${id}`, { method: "PATCH", body: JSON.stringify(body) });
}

// Workspace project reconciliation (Phase 4) -- standalone client CRUD.
// Named createClientRecord/getClientRecord/updateClientRecord (not the bare
// "createClient"/"getClient") to avoid colliding with the pre-existing
// createClient() imported from ./supabase/browser (a Supabase auth client
// factory, an unrelated concept that happens to share the word "client").
export function listClients(): Promise<ClientRecord[]> {
  return jsonFetch<ClientRecord[]>("/clients");
}

export function createClientRecord(name: string): Promise<ClientRecord> {
  return jsonFetch<ClientRecord>("/clients", { method: "POST", body: JSON.stringify({ name }) });
}

export function getClientRecord(id: string): Promise<ClientRecord> {
  return jsonFetch<ClientRecord>(`/clients/${id}`);
}

export function updateClientRecord(id: string, name: string): Promise<ClientRecord> {
  return jsonFetch<ClientRecord>(`/clients/${id}`, { method: "PATCH", body: JSON.stringify({ name }) });
}

export function listDecisions(projectId: string, q = ""): Promise<DecisionRecord[]> {
  const qs = q ? `?q=${encodeURIComponent(q)}` : "";
  return jsonFetch<DecisionRecord[]>(`/projects/${projectId}/decisions${qs}`);
}

export function createDecision(projectId: string, body: DecisionCreateBody): Promise<DecisionRecord> {
  return jsonFetch<DecisionRecord>(`/projects/${projectId}/decisions`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

// Decision records -- clause-anchored firm decisions. Distinct endpoint
// space from listDecisions()/createDecision() above (the older, unrelated
// project-scoped decision-capture feature) -- see DecisionRecord* types'
// own header comment in lib/types.ts for the naming-collision history.
export function createDecisionRecord(body: DecisionRecordCreateBody): Promise<DecisionRecordDetail> {
  return jsonFetch<DecisionRecordDetail>("/decision-records", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function getDecisionRecord(id: string): Promise<DecisionRecordDetail> {
  return jsonFetch<DecisionRecordDetail>(`/decision-records/${id}`);
}

export function listDecisionRecords(params: {
  project_id?: string;
  document_id?: string;
  clause_ref?: string;
} = {}): Promise<DecisionRecordSummary[]> {
  const qs = new URLSearchParams();
  if (params.project_id) qs.set("project_id", params.project_id);
  if (params.document_id) qs.set("document_id", params.document_id);
  if (params.clause_ref) qs.set("clause_ref", params.clause_ref);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return jsonFetch<DecisionRecordSummary[]>(`/decision-records${suffix}`);
}

export function updateDecisionRecordContent(
  id: string,
  body: DecisionRecordUpdateBody,
): Promise<DecisionRecordDetail> {
  return jsonFetch<DecisionRecordDetail>(`/decision-records/${id}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

// Promotion gate (card_gate.py) -- status transitions, transition history,
// the review queue, and tenant-admin capability management. actor_kind is
// NEVER sent from the client -- the backend hardcodes it to 'user' and
// CardTransitionRequest has no field for it at all; see routers/cards.py's
// own comment for why (a client-supplied actor_kind could otherwise claim
// to be the 'system' actor and skip capability checks).
export function transitionCard(
  kind: CardKind,
  cardId: string,
  body: CardTransitionRequest,
): Promise<CardTransitionResult> {
  return jsonFetch<CardTransitionResult>(`/cards/${kind}/${cardId}/transition`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function getCardTransitionHistory(
  kind: CardKind,
  cardId: string,
): Promise<TransitionHistoryItem[]> {
  return jsonFetch<TransitionHistoryItem[]>(`/cards/${kind}/${cardId}/transitions`);
}

export function getReviewQueue(): Promise<ReviewQueueItem[]> {
  return jsonFetch<ReviewQueueItem[]>("/review-queue");
}

// Tenant-admin only (backend enforces ctx.role === 'admin', 403 otherwise) --
// the first tenant-scoped member-management surface in this codebase.
export function listTenantMembers(): Promise<TenantMember[]> {
  return jsonFetch<TenantMember[]>("/me/tenant-members");
}

export function updateTenantMemberCapabilities(
  userId: string,
  body: TenantMemberCapabilityUpdate,
): Promise<TenantMember> {
  return jsonFetch<TenantMember>(`/me/tenant-members/${userId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

// Workspace project reconciliation (Phase 3) -- distinct from listMessages()/
// listDecisions() above (the pre-existing project-scoped flat-JSON stores).
// These read the Postgres-backed conversations/calc_chains tables' project_id
// column, both of which are null for every existing row today -- nothing
// writes them yet. See CLAUDE.md's "Workspace Project Reconciliation" section.
export function listProjectConversations(projectId: string): Promise<ConversationSummary[]> {
  return jsonFetch<ConversationSummary[]>(`/projects/${projectId}/conversations`);
}

export function listProjectCalcChains(projectId: string): Promise<CalcChain[]> {
  return jsonFetch<CalcChain[]>(`/projects/${projectId}/calc-chains`);
}

export function listMessages(projectId: string): Promise<MessageRecord[]> {
  return jsonFetch<MessageRecord[]>(`/projects/${projectId}/messages`);
}

export function createMessage(projectId: string, body: MessageCreateBody): Promise<MessageRecord> {
  return jsonFetch<MessageRecord>(`/projects/${projectId}/messages`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export interface CorpusInfo {
  corpus_id: string;
  status: "draft" | "validated" | "production" | "unknown";
  watermark: boolean;
}

export function getMeCorpora(): Promise<CorpusInfo[]> {
  return jsonFetch<CorpusInfo[]>("/me/corpora");
}

export interface MeInfo {
  tenant_id: string;
  tenant_name: string;
  corpus_id: string;
  binding_mode: "production" | "validation";
}

// Account & Settings Chrome Rework, Phase 1/2. Field shapes mirror
// backend/app/routers/me.py's ProfileInfo/DisciplineOption exactly.
//
// terms_accepted_version/terms_current_version: Answer surface chrome,
// Phase 2. terms_accepted_version is null for a user who has never
// accepted any version -- normal for every existing user before this
// feature shipped. Compare the two client-side (never hardcode the
// "current" value) to decide whether TermsGate must block.
export interface ProfileInfo {
  email: string;
  display_name: string | null;
  organisation_name: string;
  initials: string | null;
  discipline: string | null;
  role: string;
  terms_accepted_version: string | null;
  terms_current_version: string;
}

export function getProfile(): Promise<ProfileInfo> {
  return jsonFetch<ProfileInfo>("/me/profile");
}

/** Records acceptance of the CURRENT terms version for the authenticated
 * user -- there is no parameter, since there is nothing to accept except
 * "the terms as they exist right now" (see backend/app/routers/me.py's
 * accept_terms()). */
export function acceptTerms(): Promise<void> {
  return jsonFetch<void>("/me/profile/accept-terms", { method: "POST" });
}

export interface DisciplineOption {
  value: string;
  label: string;
}

/** The canonical discipline registry -- never hardcode these values in a
 * component; always fetch them here. See backend/app/profile_store.py's
 * DISCIPLINE_OPTIONS, the single source both this list and the write
 * endpoint's validation come from. */
export function getProfileOptions(): Promise<DisciplineOption[]> {
  return jsonFetch<DisciplineOption[]>("/me/profile/options");
}

/** null clears the field. An unrecognised value 422s -- surfaced as a
 * thrown Error by jsonFetch, same as every other endpoint's failure path;
 * this function is not expected to ever be called with anything other
 * than a value that came from getProfileOptions() or null. */
export function updateDiscipline(discipline: string | null): Promise<void> {
  return jsonFetch<void>("/me/profile/discipline", {
    method: "PUT",
    body: JSON.stringify({ discipline }),
  });
}

export function getMe(): Promise<MeInfo> {
  return jsonFetch<MeInfo>("/me");
}

// Tenant-scoped conversation history (Prompt 32 Phase 2 -- Standards-only
// query-history panel). Backed by backend/app/routers/conversations_pg.py /
// pg_store.py, which already existed with no frontend consumer before this.
export function listConversations(): Promise<ConversationSummary[]> {
  return jsonFetch<ConversationSummary[]>("/conversations");
}

export function getConversation(id: string): Promise<ConversationDetail> {
  return jsonFetch<ConversationDetail>(`/conversations/${id}`);
}

// Conversation ownership and visibility (Phase 4) -- owner-only. Backend
// rejects (403) if the caller isn't the owner (or the conversation isn't a
// grandfathered created_by-null row); this function does not pre-check
// is_owner itself -- callers should already be gating the control on it.
export function setConversationVisibility(
  id: string,
  visibility: ConversationVisibility,
): Promise<ConversationSummary> {
  return jsonFetch<ConversationSummary>(`/conversations/${id}/visibility`, {
    method: "PATCH",
    body: JSON.stringify({ visibility }),
  });
}

// Firm Precedent Register (demo-tier) -- bare /decisions, NOT
// /projects/{id}/decisions (that's the unrelated existing decision-capture
// feature). See lib/types.ts's PrecedentRecord docstring.
export function listPrecedents(params: PrecedentSearchParams = {}): Promise<PrecedentRecord[]> {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.building_type) qs.set("building_type", params.building_type);
  if (params.jurisdiction) qs.set("jurisdiction", params.jurisdiction);
  if (params.limit) qs.set("limit", String(params.limit));
  if (params.offset) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return jsonFetch<PrecedentRecord[]>(`/decisions${suffix}`);
}

export function createPrecedent(body: PrecedentCreateBody): Promise<PrecedentRecord> {
  return jsonFetch<PrecedentRecord>("/decisions", { method: "POST", body: JSON.stringify(body) });
}

export interface DocumentPageResult {
  /** PNG blob — caller should URL.createObjectURL(blob) and revoke on cleanup. */
  blob: Blob;
  /** Total pages in this document, from X-Document-Page-Count header. */
  pageCount: number;
  /** True when the corpus is non-production; caller should show watermark notice. */
  watermark: boolean;
}

/**
 * Fetch a single PDF page as a PNG blob.
 * Entitlement-gated — throws on 401/403/404/400 with a message containing the
 * status code for the caller to surface the appropriate unavailable state.
 */
export async function getDocumentPage(
  documentId: string,
  page: number,
): Promise<DocumentPageResult> {
  const ah = await authHeaders();
  const qs = new URLSearchParams({ document_id: documentId, page: String(page) });
  const resp = await fetch(`${API_BASE}/documents/page?${qs}`, { headers: ah });
  if (!resp.ok) {
    throw new Error(`Document page fetch failed (${resp.status})`);
  }
  const blob = await resp.blob();
  const pageCount = parseInt(resp.headers.get("X-Document-Page-Count") ?? "0", 10);
  const watermark = resp.headers.get("X-Corpus-Watermark") === "true";
  return { blob, pageCount, watermark };
}

/**
 * Fire-and-forget citation-click telemetry. Errors are swallowed silently —
 * a logging failure must never interrupt the citation-click UX.
 */
export function postCitationClick(body: {
  query_id: string;
  document_id: string;
  clause_id: string;
  outcome: "ok" | "no_position" | "not_in_sources";
}): void {
  void authHeaders().then((ah) =>
    fetch(`${API_BASE}/citation-click`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...ah },
      body: JSON.stringify(body),
    }).catch(() => undefined),
  );
}

/** POST /calculators/execute — run a calculator from confirmed extraction inputs.
 *  `inputs` uses the same {value, unit} object format the extraction service
 *  returns; normalisation is always server-side. */
export function executeCalculator(
  calculatorId: string,
  inputs: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  return jsonFetch<Record<string, unknown>>("/calculators/execute", {
    method: "POST",
    body: JSON.stringify({ calculator_id: calculatorId, inputs }),
  });
}

// Drawing Library (Phase C) -- plain fetch, no SSE. Note the /api prefix,
// unlike /projects, /decisions etc. -- matches the Phase B router's mount
// path (backend/app/routers/drawings.py, prefix="/api/drawings").
export function searchDrawings(params: DrawingSearchParams = {}): Promise<DrawingRecord[]> {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.tier) qs.set("tier", params.tier);
  if (params.discipline) qs.set("discipline", params.discipline);
  if (params.limit) qs.set("limit", String(params.limit));
  if (params.offset) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return jsonFetch<DrawingRecord[]>(`/api/drawings/search${suffix}`);
}

export function getDrawing(id: string): Promise<DrawingRecord> {
  return jsonFetch<DrawingRecord>(`/api/drawings/${id}`);
}

export async function postCalculator<TResult = Record<string, unknown>>(
  path: string,
  body: unknown,
): Promise<TResult> {
  const ah = await authHeaders();
  const resp = await fetch(`${API_BASE}/calculators/${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...ah },
    body: JSON.stringify(body),
  });
  const data = await resp.json();
  if (!resp.ok) {
    let detail: string;
    if (typeof data?.detail === "string") {
      detail = data.detail;
    } else if (Array.isArray(data?.detail)) {
      detail = data.detail.map((e: { loc?: unknown[]; msg?: string }) => `${e.loc?.join(".") ?? "field"}: ${e.msg ?? "invalid"}`).join("; ");
    } else {
      detail = JSON.stringify(data);
    }
    throw new Error(detail);
  }
  return data as TResult;
}

// Knowledge Hub (Next.js read path, Phase 4). Read-only over
// backend/app/routers/knowledge.py -- Streamlit remains the sole write-path
// (see CLAUDE.md's "Knowledge Hub" section). KNOWLEDGE_HUB_URL now points
// AppRail.tsx's "Manage in Streamlit" affordance only -- the rail's own
// Knowledge Hub entry was retargeted to the internal /knowledge route in
// this phase, same NEXT_PUBLIC_API_BASE-with-localhost-fallback convention
// as everywhere else this pattern is used.
export const KNOWLEDGE_HUB_URL =
  process.env.NEXT_PUBLIC_KNOWLEDGE_HUB_URL ?? "http://localhost:8501";

export function listKnowledgeCards(params: KnowledgeCardSearchParams = {}): Promise<KnowledgeCard[]> {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.discipline) qs.set("discipline", params.discipline);
  if (params.topic) qs.set("topic", params.topic);
  if (params.tags) for (const t of params.tags) qs.append("tags", t);
  if (params.pinned !== undefined) qs.set("pinned", String(params.pinned));
  if (params.ai_generated !== undefined) qs.set("ai_generated", String(params.ai_generated));
  if (params.limit) qs.set("limit", String(params.limit));
  if (params.offset) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return jsonFetch<KnowledgeCard[]>(`/knowledge/cards${suffix}`);
}

export function getKnowledgeFacets(params: { q?: string; pinned?: boolean; ai_generated?: boolean } = {}): Promise<KnowledgeFacets> {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.pinned !== undefined) qs.set("pinned", String(params.pinned));
  if (params.ai_generated !== undefined) qs.set("ai_generated", String(params.ai_generated));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return jsonFetch<KnowledgeFacets>(`/knowledge/facets${suffix}`);
}

// Calculation Chain (Phases 2-4). Additive -- does not touch
// postCalculator()/executeCalculator() above.
export function getCalculatorSpecs(): Promise<CalculatorSpecMeta[]> {
  return jsonFetch<CalculatorSpecMeta[]>("/chains/calculator-specs");
}

export function createChain(title: string, projectId?: string | null): Promise<CalcChain> {
  return jsonFetch<CalcChain>("/chains", {
    method: "POST",
    body: JSON.stringify({ title, project_id: projectId ?? null }),
  });
}

export function getChain(chainId: string): Promise<CalcChainWithSteps> {
  return jsonFetch<CalcChainWithSteps>(`/chains/${chainId}`);
}

export function addChainStep(chainId: string, body: CalcStepCreateBody): Promise<CalcChainWithSteps["steps"][number]> {
  return jsonFetch(`/chains/${chainId}/steps`, { method: "POST", body: JSON.stringify(body) });
}

export function finalizeChain(chainId: string): Promise<CalcChainWithSteps> {
  return jsonFetch<CalcChainWithSteps>(`/chains/${chainId}/finalize`, { method: "POST" });
}

// Review Capture. "Snapshot" = a specific, finalized chain id -- see
// lib/types.ts's own CalcReview* header comment.
export function createCalcReview(snapshotId: string, body: CalcReviewCreateBody): Promise<CalcReview> {
  return jsonFetch<CalcReview>(`/calc-snapshots/${snapshotId}/reviews`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function listCalcReviews(snapshotId: string): Promise<CalcReview[]> {
  return jsonFetch<CalcReview[]>(`/calc-snapshots/${snapshotId}/reviews`);
}

// Returns a DRAFT only -- nothing is persisted by this call.
export function draftCalcReviewDecision(reviewId: string): Promise<CalcReviewDraftDecision> {
  return jsonFetch<CalcReviewDraftDecision>(`/calc-reviews/${reviewId}/draft-decision`, { method: "POST" });
}

export function promoteCalcReview(reviewId: string, body: CalcReviewPromoteBody): Promise<CalcReviewPromoteResult> {
  return jsonFetch<CalcReviewPromoteResult>(`/calc-reviews/${reviewId}/promote`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

// Tenant Document Intake Queue. list/create are the only tenant-facing
// (firm-admin) surface built here -- the platform-staff transition/reject/
// link endpoints have no frontend caller by design (out of Phase 3 scope,
// see CLAUDE.md's "Tenant Document Intake Queue" section: staff act through
// the API directly for now, no platform-staff frontend).
export function listDocumentSubmissions(): Promise<DocumentSubmission[]> {
  return jsonFetch<DocumentSubmission[]>("/document-submissions");
}

/** POST /document-submissions -- multipart, NOT jsonFetch(): the body is a
 *  file plus form fields, not JSON. Deliberately does not set Content-Type
 *  itself -- the browser sets the multipart boundary automatically from the
 *  FormData body; setting it manually would omit that boundary and break
 *  parsing server-side.
 *
 *  declaredStandard/projectId are optional and conditional on sourceType
 *  (see backend/app/routers/document_intake.py's own validation) -- passing
 *  one that the type doesn't want is a 422 from the server, not silently
 *  dropped here; this function sends exactly what the caller gives it. */
export async function createDocumentSubmission(
  file: File,
  sourceType: SourceType,
  declaredStandard?: string,
  projectId?: string,
): Promise<DocumentSubmission> {
  const ah = await authHeaders();
  const form = new FormData();
  form.append("file", file);
  form.append("source_type", sourceType);
  if (declaredStandard) form.append("declared_standard", declaredStandard);
  if (projectId) form.append("project_id", projectId);
  const resp = await fetch(`${API_BASE}/document-submissions`, {
    method: "POST",
    headers: ah,
    body: form,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(extractErrorDetail(data));
  }
  return data as DocumentSubmission;
}
