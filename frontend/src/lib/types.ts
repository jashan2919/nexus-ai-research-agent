// Types mirror backend/app/schemas/api.py. Keep them in sync when the API changes.

export interface User {
  id: string;
  email: string;
  full_name: string;
  created_at: string;
  /** A temporary public-demo workspace, deleted with its data at demo_expires_at. */
  is_demo?: boolean;
  demo_expires_at?: string | null;
}

export interface SuggestedQuestion {
  label: string;
  question: string;
  mode: ResearchMode;
}

export interface DemoInfo {
  enabled: boolean;
  ttl_minutes: number;
  documents: string[];
  suggested_questions: SuggestedQuestion[];
}

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: User;
}

export interface Collection {
  id: string;
  name: string;
  description: string;
  color: string;
  created_at: string;
  document_count: number;
  indexed_count: number;
}

export type DocumentStatus = "pending" | "processing" | "indexed" | "failed";

export interface DocumentItem {
  id: string;
  collection_id: string | null;
  filename: string;
  title: string | null;
  file_type: string;
  size_bytes: number;
  status: DocumentStatus;
  error_message: string | null;
  page_count: number;
  chunk_count: number;
  token_count: number;
  flagged_chunk_count: number;
  chunk_size: number;
  chunk_overlap: number;
  embedding_model: string | null;
  processing_ms: number | null;
  created_at: string;
  updated_at: string;
  reindex_required: boolean;
}

export interface Paged<T> {
  items: T[];
  total: number;
}

export interface Chunk {
  id: string;
  chunk_index: number;
  page_start: number;
  page_end: number;
  char_start: number;
  char_end: number;
  section: string | null;
  text: string;
  token_count: number;
  injection_flag: boolean;
}

export type SearchMode = "semantic" | "keyword" | "hybrid";

export interface SearchResult {
  chunk_id: string;
  document_id: string;
  document_name: string;
  chunk_index: number;
  page_start: number;
  page_end: number;
  section: string | null;
  text: string;
  score: number;
  semantic_score: number | null;
  keyword_score: number | null;
  semantic_rank: number | null;
  keyword_rank: number | null;
  fused_score: number;
  rerank_score: number | null;
  injection_flag: boolean;
}

export interface SearchResponse {
  query: string;
  mode: string;
  reranker: string | null;
  results: SearchResult[];
  timings_ms: Record<string, number>;
  candidate_counts: Record<string, number>;
  embedding_model: string;
}

export type ResearchMode = "auto" | "answer" | "research" | "compare" | "summarize";
export type RunStatus = "queued" | "running" | "completed" | "failed" | "cancelled";
export type StepStatus = "started" | "completed" | "failed" | "info" | "retrying";

export interface AgentStep {
  seq: number;
  step_key: string;
  phase: string;
  status: StepStatus;
  title: string;
  tool: string | null;
  detail: Record<string, unknown>;
  duration_ms: number | null;
  created_at: string;
}

export interface Citation {
  ref: number;
  evidence_ref: number;
  chunk_id: string;
  document_id: string;
  document_name: string;
  page_start: number;
  page_end: number;
  char_start: number;
  char_end: number;
  chunk_index: number;
  section: string | null;
  quote: string;
  score: number;
  injection_flag: boolean;
}

export interface KeyPoint {
  statement: string;
  refs: number[];
}

export interface PlannedSubtask {
  id: string;
  question: string;
  search_query: string;
  tool: string;
  rationale: string;
  document_ids: string[];
}

export interface ResearchPlan {
  intent: string;
  question_type: string;
  subtasks: PlannedSubtask[];
  needs_comparison: boolean;
  comparison_aspects: string[];
  needs_summary: boolean;
}

export interface ComparisonPosition {
  document_id: string;
  document_name: string;
  position: string;
  refs: number[];
}

export interface ComparisonResult {
  summary: string;
  aspects: { aspect: string; positions: ComparisonPosition[]; agreement: "agree" | "differ" | "partial" | "insufficient" }[];
  contradictions: { description: string; refs: number[]; severity: "minor" | "major" }[];
}

export interface ClaimCheck {
  index: number;
  claim: string;
  refs: number[];
  lexical_support: number;
  semantic_support: number;
  support: number;
  verdict: "supported" | "partially_supported" | "unsupported" | "uncited";
  method: string;
  explanation: string | null;
}

export interface Verification {
  claims: ClaimCheck[];
  support_score: number | null;
  supported: number;
  partially_supported: number;
  unsupported: number;
  uncited: number;
  invalid_refs: number[];
}

export interface RunResult {
  plan?: ResearchPlan;
  key_points?: KeyPoint[];
  limitations?: string[];
  follow_up_questions?: string[];
  comparison?: ComparisonResult | null;
  summary?: { executive_summary: string; key_facts: KeyPoint[] } | null;
  verification?: Verification | null;
  sources?: { document_id: string; document_name: string; refs: number[] }[];
  evidence_count?: number;
  engine?: string;
  demo_mode?: boolean;
  usage?: { calls?: number; input_tokens?: number; output_tokens?: number; by_purpose?: Record<string, Record<string, number>> };
}

export interface RunSummary {
  id: string;
  conversation_id: string | null;
  question: string;
  mode: ResearchMode;
  status: RunStatus;
  provider: string;
  model: string;
  confidence: "high" | "medium" | "low" | null;
  support_score: number | null;
  latency_ms: number | null;
  input_tokens: number;
  output_tokens: number;
  created_at: string;
  finished_at: string | null;
}

export interface Run extends RunSummary {
  collection_id: string | null;
  document_ids: string[];
  options: Record<string, unknown>;
  answer_markdown: string | null;
  result: RunResult | null;
  citations: Citation[];
  error_message: string | null;
  llm_calls: number;
  tool_calls: number;
  started_at: string | null;
  steps: AgentStep[];
  report_id: string | null;
}

export interface ResearchRequest {
  question: string;
  mode: ResearchMode;
  conversation_id?: string | null;
  collection_id?: string | null;
  document_ids?: string[];
  provider?: string | null;
  model?: string | null;
}

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  run_id: string | null;
  created_at: string;
}

export interface Conversation {
  id: string;
  title: string;
  collection_id: string | null;
  created_at: string;
  updated_at: string;
  run_count: number;
  last_question: string | null;
}

export interface ConversationDetail extends Conversation {
  messages: Message[];
  runs: RunSummary[];
}

export interface ReportSummary {
  id: string;
  run_id: string | null;
  title: string;
  summary: string;
  meta: Record<string, unknown>;
  created_at: string;
}

export interface Report extends ReportSummary {
  content_markdown: string;
  citations: Citation[];
}

export interface UserSettings {
  llm_provider: string;
  llm_model: string;
  search_mode: SearchMode;
  top_k: number;
  rerank_enabled: boolean;
  compression_enabled: boolean;
  chunk_size: number;
  chunk_overlap: number;
}

export interface ServerCapabilities {
  llm_provider_default: string;
  available_models: Record<string, string[]>;
  providers_configured: Record<string, boolean>;
  demo_mode: boolean;
  embedding_model: string;
  embedding_semantic: boolean;
  reranker: string;
  vector_store: string;
  task_backend: string;
  max_upload_mb: number;
  allowed_file_types: string[];
  injection_policy: string;
}

export interface SettingsResponse {
  user: UserSettings;
  server: ServerCapabilities;
}

export interface ActivityItem {
  type: "document" | "research" | "report";
  id: string;
  title: string;
  status: string | null;
  created_at: string;
}

export interface DashboardStats {
  documents_total: number;
  documents_indexed: number;
  documents_processing: number;
  documents_failed: number;
  collections: number;
  chunks: number;
  research_sessions: number;
  research_runs: number;
  runs_completed: number;
  reports: number;
  tokens_used: number;
  avg_latency_ms: number | null;
  recent_activity: ActivityItem[];
  processing_queue: DocumentItem[];
}
