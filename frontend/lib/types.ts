// Mirrors backend/app/routers/query.py QueryRequest and the SSE event
// payloads emitted by backend/app/query_logic.py / backend/app/sse.py.

export type ResponseMode = "concise" | "standard" | "detailed";
export type ForceRoute = "auto" | "agent" | "fast_path" | "multi_doc";

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface ProjectInfo {
  project_name?: string;
  project_number?: string;
  building_class?: string;
  disciplines?: string[];
  location?: string;
  jurisdiction?: string;
}

export interface QueryRequestBody {
  query: string;
  mode: ResponseMode;
  history: ChatMessage[];
  force_route?: ForceRoute;
  project_info?: ProjectInfo | null;
  session_id?: string | null;
  conversation_id?: string | null;
  // Workspace project reconciliation (Phase 4) -- NOT the same thing as
  // project_info above (free-text LLM context). project_id is the real
  // public.projects FK; passing it attaches the resulting conversation to
  // that project on creation only, persistence-side, never read by
  // retrieval/routing/the LLM. See backend/app/routers/query.py and
  // tests/test_project_id_inertness.py for the full boundary. No current
  // frontend caller sets this yet -- Workspace's own conversation UI uses
  // the separate project-scoped flat-JSON store (conversations_store.py),
  // not this endpoint's Postgres persistence path.
  project_id?: string | null;
}

export interface MetaEventData {
  route: string;
  route_confidence: number | null;
  route_reason: string | null;
  detected_standards: string[];
  is_calculation_request: boolean;
  // The real, per-request corpus_gate.bind_corpus() output (RequestContext.
  // corpus_watermark) -- the answer-scoped trust signal. Never hover-gated,
  // never dismissible once rendered; see AnswerCorpusWatermark.tsx.
  corpus_watermark: boolean;
}

// Mirrors backend/app/query_logic.py's _build_sources_payload() output --
// the exact final chunk set that informed the synthesized answer (Prompt 29
// Phase 2), not raw search hits. is_normative/normative_uncertain are
// null/undefined when the source chunk came from the generic (non-parser)
// pipeline, which never sets either field -- the UI must render this the
// same as normative_uncertain=true ("unconfirmed"), never default to
// normative or guidance without evidence (hard constraint #3).
export interface SourceItem {
  chunk_id: string | null;
  document_id: string;
  clause_id: string;
  clause_title: string;
  section_title: string;
  is_normative: boolean | null;
  normative_uncertain: boolean | null;
  is_commentary: boolean;
  is_table: boolean;
  page_number: number;
  /** Normalised clause-header bbox [x0, top, x1, bottom] in 0-1 space, top-left
   *  origin.  null for chunks parsed before Prompt 35 or when header could not
   *  be located in pdfplumber word objects. */
  bbox: [number, number, number, number] | null;
  score: number | null;
  text_snippet: string;
}

export interface SourcesEventData {
  sources: SourceItem[];
}

export interface DoneEventData {
  query_id: string;
  route: string;
  elapsed_ms: number;
  first_token_ms: number | null;
  error: string | null;
  // Both null when their respective write-path persist failed (silent
  // failure audit) -- the backend still streamed the answer successfully.
  // See dual_logging.py's log_completed_query().
  log_id?: string | null;
  conversation_id?: string | null;
}

export type SSEEventName =
  | "query_id"
  | "meta"
  | "stage"
  | "token"
  | "correction"
  | "sources"
  | "calculation"
  | "calc_extraction"
  | "calc_offer"
  | "precedent"
  | "decisions"
  | "done"
  | "error";

// Response animation (backed by real SSE stage events). Mirrors
// agent/stage_events.py's StageEvent + backend/app/query_logic.py's
// "stage" SSEEvent payload exactly. STAGE_IDS there is the closed,
// fail-loud enumeration this type's `stage` field is drawn from -- an
// unrecognised value cannot reach the client (query_logic.py raises at
// StageEvent construction time), so this stays a plain `string` rather
// than a literal union that would need to be kept in lockstep with a
// Python frozenset by hand. "failed" (Decision Retrieval) is likewise
// real on the Python side only for stage="decision_lookup" -- not
// re-validated here for the identical reason.
export interface StageEventData {
  stage: string;
  transition: "started" | "completed" | "failed";
  ts_ms: number;
}

// Mirrors backend/app/query_logic.py's "calculation" SSE event -- one entry
// per calculator tool call the agent route actually made (Prompt 29 Phase 3).
// fast_path/multi_doc never call tools, so this is always [] on those routes.
export interface CalculationItem {
  tool_name: string;
  inputs: Record<string, unknown>;
  result: Record<string, unknown>;
}

export interface CalculationEventData {
  calculations: CalculationItem[];
}

// calc_extraction event — emitted on the calc_imperative route only.
// Mirrors services/calc_extraction.py ExtractionResult.to_dict().
// Each field carries the full ParamSpec guidance so the confirmation card
// can render labels, unit selectors and range hints — never fabricated
// client-side (hard constraint: DO NOT compute or convert in the client).
export interface CalcFieldResult {
  name: string;
  // Extraction provenance
  value: unknown;               // stated: {value, unit} obj or scalar; default: scalar; missing: null
  unit: string | null;          // stated unit for dimensional fields (or null)
  normalised_value: number | string | null;
  source: "stated" | "default" | "missing";
  needs_confirmation: boolean;
  // ParamSpec guidance for card rendering
  description: string;
  python_type: string;          // "float" | "int" | "str" | "bool" | "dict" | "list"
  required: boolean;
  target_unit: string | null;   // canonical target unit; null = dimensionless/enum
  unit_options: string[];       // [target_unit, ...accepted_units]; empty for non-dimensional
  allowed_values: string[] | null;  // enum choices; null for non-enum
  min_value: number | null;
  max_value: number | null;
  default_value: unknown;       // Python fn-signature default, if any
}

export interface CalcAmbiguousField {
  field: string;
  reason: string;
}

export interface CalcExtractionResult {
  calculator_id: string | null;
  display_name: string | null;
  confidence: number;
  extractable: boolean;
  requires_confirmation: boolean;
  missing_required: string[];
  ambiguous: CalcAmbiguousField[];
  fields: CalcFieldResult[];
}

export interface CalcExtractionEventData {
  extraction: CalcExtractionResult;
}

// calc_offer event — emitted after the standards answer on calc_advisory routes.
// Inert: the frontend renders an affordance; calling /calculators/extract is the
// user's action, not the backend's.
export interface CalcOfferEventData {
  suggest_calculation: boolean;
  turn_text: string;
}

export interface SSEMessage {
  event: SSEEventName;
  data: Record<string, unknown>;
}

export interface FeedbackRequestBody {
  query_id: string;
  log_id: string;
  rating: "positive" | "negative";
  query: string;
  response: string;
  notes?: string;
}

// Mirrors backend/app/client_store.py's record shape -- Workspace project
// reconciliation Phase 4 (GET/POST/PATCH /clients). Standalone client CRUD,
// independent of any one project -- ProjectRecord.client_id/client_name
// below are this same row, surfaced inline via a JOIN for convenience.
export interface ClientRecord {
  id: string;
  tenant_id: string;
  name: string;
  created_at: string;
}

// Mirrors backend/app/projects_store.py's record shape -- Postgres-backed
// as of the Workspace project reconciliation (public.projects/
// public.clients, supabase/migrations/0013_projects_clients.sql), replacing
// the original flat-JSON store (Prompt 29 D2). `client`/`building_classification`
// remain as backward-compatible convenience fields (derived server-side from
// client_id/ncc_building_classes[0]) so existing components render unchanged;
// client_id/client_name/ncc_building_classes/job_number/climate_zone/status
// are the real underlying columns.
export interface ProjectRecord {
  id: string;
  name: string;
  client: string;
  client_id: string | null;
  client_name: string | null;
  discipline: "hydraulic" | "mechanical" | "both";
  jurisdiction: string;
  building_classification: string;
  ncc_building_classes: string[];
  climate_zone: string | null;
  job_number: string | null;
  location: string;
  notes: string;
  status: "active" | "archived";
  tenant_id: string;
  created_at: string;
  updated_at: string;
}

export interface ProjectCreateBody {
  name: string;
  client?: string;
  discipline?: string;
  jurisdiction?: string;
  building_classification?: string;
  location?: string;
  notes?: string;
  job_number?: string;
}

export interface ProjectUpdateBody extends Partial<ProjectCreateBody> {
  climate_zone?: string;
  status?: string;
}

// Mirrors backend/app/decisions_store.py's record shape (Prompt 29 D4).
export interface DecisionRecord {
  id: string;
  project_id: string;
  query_id: string;
  title: string;
  rationale: string;
  citations: string[];
  tenant_id: string;
  created_at: string;
}

export interface DecisionCreateBody {
  title: string;
  rationale: string;
  query_id?: string;
  citations?: string[];
}

// Decision records -- clause-anchored firm decisions (backend/app/
// decision_record_store.py, routers/decision_records.py, /decision-records).
// Deliberately named DecisionRecord* throughout, never reusing "Decision"/
// "DecisionRecord" bare (both already taken above by the older, unrelated
// project-scoped decision-capture feature) -- see 0018_decision_records.sql's
// own migration header for the full naming-collision history with that
// feature AND with the separate Firm Precedent Register (PrecedentRecord
// below, public.decisions).
export type DecisionRecordSourceKind =
  | "manual"
  | "chat_answer"
  | "review_comment"
  | "calc_snapshot";

export interface DecisionRecordAnchorInput {
  document_id: string;
  clause_ref: string;
}

export interface DecisionRecordAnchor {
  id: string;
  decision_id: string;
  corpus_document_id: string;
  document_id: string;
  clause_ref: string;
  standard_version: string;
  created_at: string;
}

export interface DecisionRecordCreateBody {
  project_id?: string | null;
  question: string;
  decision: string;
  rationale: string;
  source_kind?: DecisionRecordSourceKind;
  source_ref?: string | null;
  drafted_by_model?: boolean;
  anchors?: DecisionRecordAnchorInput[];
}

export interface DecisionRecordUpdateBody {
  question?: string;
  decision?: string;
  rationale?: string;
}

// Promotion gate (card_gate.py) -- the closed 6-value status machine. Kept
// here, not re-derived, since DecisionRecordSummary.status is typed against
// it directly.
export type CardStatus =
  | "candidate"
  | "reviewed"
  | "canonical"
  | "needs_review"
  | "superseded"
  | "rejected";

export interface DecisionRecordSummary {
  id: string;
  tenant_id: string;
  project_id: string | null;
  question: string;
  decision: string;
  rationale: string;
  author_id: string | null;
  trust_tier: string;
  source_origin: string;
  status: CardStatus;
  source_kind: DecisionRecordSourceKind;
  source_ref: string | null;
  drafted_by_model: boolean;
  superseded_by: string | null;
  created_at: string;
  // Whether the CURRENT caller authored this record -- drives "can I edit"
  // in the frontend, same shape as pg_store's is_owner for conversations.
  is_author: boolean;
}

export interface DecisionRecordDetail extends DecisionRecordSummary {
  anchors: DecisionRecordAnchor[];
}

// Promotion gate -- card_gate.py / routers/cards.py / routers/tenant_members.py
// (Phase 4). Named CardTransition*/TenantMember* throughout -- no collision
// risk with the DecisionRecord*/Decision* names above, different concern
// entirely (status transitions and capabilities, not the card content itself).

export type CardKind = "decision" | "calc_snapshot";
export type ActorKind = "user" | "system";

export interface CardTransitionRequest {
  to_status: CardStatus;
  note?: string | null;
  // Required for, and only for, to_status === "superseded".
  successor_card_id?: string | null;
}

export interface CardTransitionResult {
  card: DecisionRecordDetail;
  transition_id: string;
  from_status: CardStatus;
  to_status: CardStatus;
}

export interface TransitionHistoryItem {
  id: string;
  tenant_id: string;
  card_kind: CardKind;
  card_id: string;
  from_status: CardStatus;
  to_status: CardStatus;
  actor_kind: ActorKind;
  actor_id: string | null;
  note: string | null;
  created_at: string;
}

// GET /review-queue's shape -- DecisionRecordDetail (anchors included) plus
// batch-resolved author display info, so the review queue UI never needs a
// per-card follow-up fetch.
export interface ReviewQueueItem extends DecisionRecordDetail {
  author_display_name: string | null;
  author_initials: string | null;
}

export interface TenantMember {
  user_id: string;
  tenant_id: string;
  role: string;
  can_review: boolean;
  can_approve: boolean;
  display_name: string | null;
  initials: string | null;
}

export interface TenantMemberCapabilityUpdate {
  can_review?: boolean;
  can_approve?: boolean;
}

// Mirrors backend/app/conversations_store.py's record shape (Prompt 29
// Phase 4 -- project-scoped conversation history).
export interface MessageRecord {
  id: string;
  project_id: string;
  role: "user" | "assistant";
  content: string;
  query_id: string;
  log_id: string;
  route: string;
  detected_standards: string[];
  is_calculation_request: boolean;
  sources: SourceItem[];
  calculations: CalculationItem[];
  // Answer-scoped corpus trust signal -- see AnswerCorpusWatermark.tsx.
  // Optional: a message persisted before this field existed has no key at
  // all in the flat JSON store, not a real `false` -- treat as unknown
  // (never assume verified) rather than crashing on the missing key.
  corpus_watermark?: boolean;
  tenant_id: string;
  created_at: string;
}

export interface MessageCreateBody {
  role: "user" | "assistant";
  content: string;
  query_id?: string;
  log_id?: string;
  route?: string;
  detected_standards?: string[];
  is_calculation_request?: boolean;
  sources?: SourceItem[];
  calculations?: CalculationItem[];
  corpus_watermark?: boolean;
}

// Mirrors backend/app/drawings_store.py's record shape (Drawing Library
// Phase B). Tenant-axis only -- never corpus content, never touches
// corpus_gate. tier/validation_status are always present so the UI never
// has to infer verification from omission (Phase B response contract).
export type DrawingTier = "standard_detail" | "project_precedent";
export type DrawingDiscipline = "hydraulic" | "mechanical";
export type DrawingValidationStatus = "unverified" | "validated";

export interface DrawingRecord {
  id: string;
  tenant_id: string;
  tier: DrawingTier;
  validation_status: DrawingValidationStatus;
  discipline: DrawingDiscipline;
  drawing_no: string;
  revision: string | null;
  title: string;
  project: string | null;
  drawn_by: string | null;
  checked_by: string | null;
  approved_by: string | null;
  // Free text exactly as captured from the title block -- never coerced to
  // a date type server-side (see 0003_drawings.sql). Render as-is.
  drawing_date: string;
  referenced_standards: string[];
  superseded_edition: string | null;
  note: string | null;
  source_ref: string | null;
  created_at: string;
}

export interface DrawingSearchParams {
  q?: string;
  tier?: DrawingTier;
  discipline?: DrawingDiscipline;
  limit?: number;
  offset?: number;
}

// Mirrors backend/app/pg_store.py's tenant-scoped conversation store (Prompt
// 33 Phase 2), surfaced via backend/app/routers/conversations_pg.py. Distinct
// from MessageRecord/ProjectRecord above, which are the project-scoped,
// client-driven store (conversations_store.py) -- the two persistence
// layers are intentionally separate (see CLAUDE.md's "Conversation
// Persistence" section), not two views onto the same data.
// Conversation ownership and visibility (Phase 4).
export type ConversationVisibility = "private" | "tenant";

export interface ConversationSummary {
  id: string;
  title: string;
  // Always null today -- the conversations.primary_standard column is read
  // everywhere but never written by pg_store.persist_query(). Render
  // conditionally; never fabricate a value when absent.
  primary_standard: string | null;
  // Workspace project reconciliation (Phase 3): read now, but null for
  // every existing conversation -- nothing writes a real value yet (that's
  // Phase 4). Render conditionally; never fabricate a value when absent.
  project_id: string | null;
  // Conversation ownership and visibility (Phase 4). created_by is null for
  // a grandfathered, pre-attribution conversation -- see
  // author_display_name below, never inferred from this field alone.
  created_by: string | null;
  visibility: ConversationVisibility;
  // Whether the CURRENT caller may write to / change the visibility of
  // this thread -- mirrors backend/app/pg_store.py's
  // assert_conversation_owner() permission rule exactly (true for the real
  // owner, and for a grandfathered created_by-null row any tenant member
  // may act on). Drives read-only rendering: no composer when false.
  is_owner: boolean;
  // Both null for a thread with no recorded author -- never fabricate a
  // name/initials when absent; render as "unattributed" instead.
  author_display_name: string | null;
  author_initials: string | null;
  created_at: string;
  updated_at: string;
}

// Mirrors the "payload" jsonb dual_logging.py writes for the assistant
// message only -- user messages are persisted with an empty/default payload.
export interface ConversationMessagePayload {
  sources?: SourceItem[];
  calculations?: CalculationItem[];
  route?: string;
  route_confidence?: number | null;
  detected_standards?: string[];
  binding_mode?: string;
  corpus_watermark?: boolean;
  query_id?: string;
}

export interface ConversationMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  payload: ConversationMessagePayload;
  created_at: string;
}

export interface ConversationDetail extends ConversationSummary {
  messages: ConversationMessage[];
}

// Firm Precedent Register (demo-tier, Prompt "Decision Register"). Mirrors
// backend/app/precedent_store.py's _SELECT_COLUMNS shape. NAMING NOTE: this
// is unrelated to DecisionRecord/DecisionCreateBody above, which is the
// pre-existing project-scoped decision-capture feature -- see CLAUDE.md's
// "Firm Precedent Register" section for the full distinction. Named
// "Precedent*" throughout the frontend, never "Decision*", to keep the two
// visually apart in code even though both concepts share the word
// "decision" in the product/backend.
export type PrecedentStatus = "verified" | "superseded" | "demo";

export interface PrecedentRecord {
  id: string;
  project_name: string;
  building_type: string;
  jurisdiction: string;
  decision_date: string; // "YYYY-MM-DD"
  clause_refs: string[]; // "{document_id}::{clause_id}" pairs
  decision_statement: string;
  rationale: string;
  equipment_spec: string | null;
  author: string;
  status: PrecedentStatus;
  // Non-null means THIS row has been superseded by the row with this id --
  // independent of `status`, see CLAUDE.md. Never surfaced by the automatic
  // Standards Specialist lookup, but shown (marked) on the /precedents
  // register view, which lists full history.
  superseded_by: string | null;
  created_at: string;
}

export interface PrecedentSearchParams {
  q?: string;
  building_type?: string;
  jurisdiction?: string;
  limit?: number;
  offset?: number;
}

export interface PrecedentCreateBody {
  project_name: string;
  building_type: string;
  jurisdiction: string;
  decision_date: string;
  clause_refs: string[];
  decision_statement: string;
  rationale: string;
  equipment_spec?: string | null;
  author: string;
}

// Mirrors the "precedent" SSE event's data shape (backend/app/query_logic.py).
export interface PrecedentEventData {
  precedents: PrecedentRecord[];
}

// Decision Retrieval -- mirrors the "decisions" SSE event's data shape
// (backend/app/decision_retrieval_store.py's build_decisions_payload()).
// A DIFFERENT feature from PrecedentRecord/PrecedentEventData above
// (public.decisions, the Firm Precedent Register) -- this is
// public.decision_records, the clause-anchored, card_gate-reviewed
// entity. Four buckets, never flattened into one list: only `synthesis`
// is what the model could actually cite inline (a subset the answer
// itself already carries as [decision:<id>] markers); the other three are
// side-panel-only and were NEVER shown to the model at all.
export interface DecisionRetrievalAnchor {
  document_id: string;
  clause_ref: string;
  standard_version: string;
}

export interface DecisionRetrievalItem {
  id: string;
  project_id: string | null;
  question: string;
  decision: string;
  rationale: string;
  status: CardStatus;
  created_at: string;
  author_display_name: string | null;
  author_initials: string | null;
  // Null for a card that has never been through a reviewed->canonical
  // transition with a real user actor (should not happen for a genuinely
  // 'canonical' row, but IS expected for a 'needs_review' row shown in
  // the side panel that hasn't cycled back yet).
  approver_display_name: string | null;
  approver_initials: string | null;
  anchors: DecisionRetrievalAnchor[];
}

export interface DecisionsEventData {
  decisions: {
    synthesis: DecisionRetrievalItem[];
    additional: DecisionRetrievalItem[];
    earlier_edition: DecisionRetrievalItem[];
    needs_review: DecisionRetrievalItem[];
  };
}

// Knowledge Hub (Next.js read path). Mirrors
// backend/app/knowledge_hub_store.py's _SELECT_COLUMNS -- the REAL card
// shape only. Deliberately has NO type discriminator, NO status, NO
// clause_refs -- that's a different, deferred architecture (typed-card /
// status-gate / card_gate / boards), not this. See CLAUDE.md's "Knowledge
// Hub" section.
// Firm trust tier, Phase 3. 'precedent' exists in the domain but has no
// real rows yet -- nothing in this codebase's capture path sets it (no
// capture-UI/ingestion changes are in this prompt's scope); every existing
// card resolves to 'firm_precedent' (the column's own default). 'normative'
// is NOT a legal value here -- see backend/app/knowledge_hub_store.py and
// supabase/migrations/0011_knowledge_cards_trust_tier.sql's own comments
// for why (nothing populates this table from the corpus pipeline).
export type KnowledgeCardTrustTier = "precedent" | "firm_precedent";
export type KnowledgeCardSourceOrigin = "licensed_corpus" | "tenant_authored";

export interface KnowledgeCard {
  id: string;
  title: string;
  topic: string;
  discipline: string;
  tags: string[];
  summary: string;
  content: string;
  source: string;
  source_page: string;
  pinned: boolean;
  ai_generated: boolean;
  colour: string | null;
  icon: string | null;
  trust_tier: KnowledgeCardTrustTier;
  source_origin: KnowledgeCardSourceOrigin;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeCardSearchParams {
  q?: string;
  discipline?: string;
  topic?: string;
  tags?: string[];
  pinned?: boolean;
  ai_generated?: boolean;
  limit?: number;
  offset?: number;
}

export interface KnowledgeFacets {
  discipline: Record<string, number>;
  topic: Record<string, number>;
  tag: Record<string, number>;
}

// Calculation Chain (calc_snapshot). Mirrors backend/app/calc_chain_store.py's
// _CHAIN_COLUMNS/_STEP_COLUMNS. trust_tier is structural, never client-set --
// the server decides it from clause resolution / step_type, never trusted
// from the request.
export type CalcChainStatus = "draft" | "finalized";
export type CalcStepType = "input" | "compute" | "decision";
export type CalcTrustTier = "normative" | "precedent";

export interface CalcChain {
  id: string;
  tenant_id: string;
  // Workspace project reconciliation (Phase 3) -- null for every existing
  // chain; set at insert only when created via a project-scoped flow (none
  // does yet, see CLAUDE.md). Never mutated by _fork_if_finalized(), which
  // carries it forward unchanged on fork.
  project_id: string | null;
  corpus_id: string;
  title: string;
  status: CalcChainStatus;
  version: number;
  superseded_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface CalcStep {
  id: string;
  chain_id: string;
  ordinal: number;
  step_type: CalcStepType;
  trust_tier: CalcTrustTier;
  value: string | null;
  unit: string | null;
  narrative: string | null;
  document_id: string | null;
  clause_id: string | null;
  page: number | null;
  bbox: [number, number, number, number] | null;
  unverified_reference: boolean;
  calculator_id: string | null;
  execution_id: string | null;
  execution_result: { inputs: Record<string, unknown>; result: Record<string, unknown> } | null;
  created_at: string;
}

export interface CalcChainWithSteps extends CalcChain {
  steps: CalcStep[];
}

export interface CalcStepCreateBody {
  ordinal: number;
  step_type: CalcStepType;
  value?: string | null;
  unit?: string | null;
  document_id?: string | null;
  clause_id?: string | null;
  calculator_id?: string | null;
  inputs?: Record<string, unknown> | null;
  narrative?: string | null;
}

// Review Capture -- reviewer persistence on calc chains (backend/app/
// calc_review_store.py, routers/calc_reviews.py). "Snapshot" = a specific,
// finalized CalcChain.id -- no distinct backend entity, see CLAUDE.md's
// "Review Capture" section. Deliberately separate names from CardTransition*
// above -- a calc review's verdict/promotion is not a card_gate status
// transition; card_gate governs the PROMOTED decision_records row once it
// exists (status='candidate' at creation, unchanged by this feature), never
// the review itself.
export type CalcReviewVerdict = "accept" | "request_changes" | "comment";

export interface CalcReview {
  id: string;
  tenant_id: string;
  snapshot_id: string;
  step_ref: string | null;
  reviewer_id: string | null;
  verdict: CalcReviewVerdict;
  comment: string | null;
  // Set once a comment has been promoted into a decision_records row --
  // never re-set, never cleared (see 0020_calc_reviews.sql's own append-only
  // trigger). Null until then.
  promoted_decision_id: string | null;
  created_at: string;
  reviewer_display_name: string | null;
  reviewer_initials: string | null;
}

export interface CalcReviewCreateBody {
  verdict: CalcReviewVerdict;
  comment?: string | null;
  step_ref?: string | null;
}

// POST /calc-reviews/{id}/draft-decision's response -- a DRAFT only, nothing
// is persisted by this call. Always render with a "Draft — check before
// saving" label; never treat as saved until the reviewer explicitly promotes
// it (POST /calc-reviews/{id}/promote).
export interface CalcReviewDraftDecision {
  question: string;
  decision: string;
  rationale: string;
}

// document_id/clause_id, NOT document_id/clause_ref -- deliberately matching
// CalcStep's own field naming (clause_id), since these anchors are always
// drawn from a snapshot's own resolved input steps, not free-typed text.
// The backend converts to DecisionRecordAnchorInput's clause_ref naming
// internally; the frontend never needs to know that.
export interface CalcReviewPromoteAnchor {
  document_id: string;
  clause_id: string;
}

export interface CalcReviewPromoteBody {
  question: string;
  decision: string;
  rationale: string;
  anchors: CalcReviewPromoteAnchor[];
  drafted_by_model?: boolean;
}

export interface CalcReviewPromoteResult extends CalcReview {
  decision: DecisionRecordDetail;
}

// GET /chains/calculator-specs -- schema only, no extraction/LLM involved.
// has_default/default_value come from plain Python introspection of the
// calculator function's own signature (see backend/app/routers/
// calc_chains.py), used to mirror the stated/default/missing badge
// language the extraction confirmation UI (ExtractionCard.tsx) already
// established, without an extraction step.
export interface CalcParamSpec {
  name: string;
  python_type: "int" | "float" | "str" | "bool" | "dict" | "list";
  description: string;
  required: boolean;
  unit: string | null;
  accepted_units: string[];
  allowed_values: string[] | null;
  min_value: number | null;
  max_value: number | null;
  has_default: boolean;
  default_value: unknown;
}

export interface CalculatorSpecMeta {
  calculator_id: string;
  display_name: string;
  standard: string;
  method: string;
  params: CalcParamSpec[];
}

// Tenant Document Intake Queue. Mirrors backend/app/routers/document_intake.py's
// _to_response() exactly -- the row's stored columns plus the resolved,
// caller-facing state fields. NEVER display `state` directly once
// corpus_id/corpus_document_id are set -- always resolved_state. See
// document_intake_store.py's resolve_submission_state() for the
// no-parallel-status-authority invariant this shape implements.
export type PreCorpusState = "submitted" | "received" | "rejected";

// Document intake source-type tagging -- the closed seven-value set from
// backend/app/document_intake_store.py's SOURCE_TYPE_TIER_MAP (the single
// source of truth; this type mirrors its keys, never redefines the mapping
// itself -- see frontend/lib/documentIntake.ts for the UI-facing copy).
export type SourceType =
  | "licensed_standard"
  | "client_guideline"
  | "design_guide"
  | "standard_detail"
  | "project_report"
  | "rfi_response"
  | "correspondence";

// The tier values a REAL submission row can ever carry. 'client_requirement'
// (client_guideline's mapped tier) is deliberately excluded -- the API
// rejects that source_type before a row is ever created, so no real
// resolved_trust_tier value can be it. See SourceTypeTierBadge.tsx, which
// throws (both at compile time via this type and at runtime) if it ever is.
export type DocumentIntakeTrustTier = "normative" | "firm_precedent";

export interface DocumentSubmission {
  id: string;
  tenant_id: string;
  uploader_user_id: string | null;
  original_filename: string;
  storage_key: string;
  content_hash: string;
  // Required for licensed_standard only, null for every other source_type
  // -- see 0014_document_submissions_source_type.sql's conditional CHECK.
  declared_standard: string | null;
  source_type: SourceType;
  project_id: string | null;
  submitted_at: string;
  // Stored pre-corpus state -- do not render this directly, see above.
  state: PreCorpusState;
  corpus_id: string | null;
  corpus_document_id: string | null;
  rejection_reason: string | null;
  // The caller-facing value to actually display.
  resolved_state: string;
  resolved_via: "submission_record" | "corpus_gate";
  // Non-null only when resolved_via === "corpus_gate" -- the whole linked
  // corpus's status (corpus_gate has no per-document granularity, see
  // CLAUDE.md's "Tenant Document Intake Queue" section).
  corpus_status: string | null;
  // Always derived live from source_type server-side (resolve_tier()) --
  // there is no stored tier column anywhere. Render via SourceTypeTierBadge.
  resolved_trust_tier: DocumentIntakeTrustTier;
  resolved_origin_marker: "licensed_corpus" | "tenant_authored";
  resolved_axis: "corpus" | "tenant";
}
