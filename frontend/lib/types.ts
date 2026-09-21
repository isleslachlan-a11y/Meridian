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
}

export interface MetaEventData {
  route: string;
  route_confidence: number | null;
  route_reason: string | null;
  detected_standards: string[];
  is_calculation_request: boolean;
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
  | "done"
  | "error";

// Response animation (backed by real SSE stage events). Mirrors
// agent/stage_events.py's StageEvent + backend/app/query_logic.py's
// "stage" SSEEvent payload exactly. STAGE_IDS there is the closed,
// fail-loud enumeration this type's `stage` field is drawn from -- an
// unrecognised value cannot reach the client (query_logic.py raises at
// StageEvent construction time), so this stays a plain `string` rather
// than a literal union that would need to be kept in lockstep with a
// Python frozenset by hand.
export interface StageEventData {
  stage: string;
  transition: "started" | "completed";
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

// Mirrors backend/app/projects_store.py's record shape (Prompt 29 D2).
export interface ProjectRecord {
  id: string;
  name: string;
  client: string;
  discipline: "hydraulic" | "mechanical" | "both";
  jurisdiction: string;
  building_classification: string;
  location: string;
  notes: string;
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
}

export type ProjectUpdateBody = Partial<ProjectCreateBody>;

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
export interface ConversationSummary {
  id: string;
  title: string;
  // Always null today -- the conversations.primary_standard column is read
  // everywhere but never written by pg_store.persist_query(). Render
  // conditionally; never fabricate a value when absent.
  primary_standard: string | null;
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

// Knowledge Hub (Next.js read path). Mirrors
// backend/app/knowledge_hub_store.py's _SELECT_COLUMNS -- the REAL card
// shape only. Deliberately has NO type discriminator, NO status, NO
// clause_refs -- that's a different, deferred architecture (typed-card /
// status-gate / card_gate / boards), not this. See CLAUDE.md's "Knowledge
// Hub" section.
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
