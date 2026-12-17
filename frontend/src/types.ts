export interface DocumentSummary {
  id: number;
  title: string;
  source_type: string;
  created_at: string;
  updated_at: string;
  version_count: number;
  latest_excerpt: string | null;
}

export interface DocumentDetail {
  id: number;
  title: string;
  source_type: string;
  created_at: string;
  updated_at: string;
  content: string;
  versions: {
    id: number;
    version_type: string;
    content: string;
    word_count: number;
    char_count: number;
    created_at: string;
  }[];
}

export interface PlagiarismMatch {
  reference_id: number | null;
  title: string;
  similarity_percent: number;
  overlap_words: number;
  excerpt: string;
  matched_sentences: { sentence: string; overlap_percent: number }[];
  matched_passages: { passage: string; length_chars: number }[];
}

export interface PlagiarismReport {
  local_only: boolean;
  disclaimer: string;
  word_count: number;
  sentence_count: number;
  checked_references: number;
  coverage_percent: number;
  matches: PlagiarismMatch[];
  repeated_phrases: { phrase: string; count: number }[];
  notes: string[];
}

export interface DetectorPatternMatch {
  start: number;
  end: number;
  text: string;
}

export interface DetectorPatternGroup {
  id: string;
  name: string;
  hint: string;
  weight: "strong" | "normal" | "weak";
  count: number;
  matches: DetectorPatternMatch[];
}

export interface StyleSignalSentence {
  index: number;
  start: number;
  end: number;
  text: string;
  raw_score: number;
  pattern_share: number;
  tells: string[];
  calibrated: boolean;
}

export interface StyleSignalWindow {
  start: number;
  end: number;
  words: number;
  raw_score: number;
  p_ai: number | null;
}

export interface StyleSignal {
  p_ai: number | null;
  p_human: number | null;
  confidence: number;
  uncertainty_band: {
    low: number | null;
    high: number | null;
    width: number;
    level: "high" | "medium" | "low" | string;
    method: string;
    calibration_n?: number;
    extrapolated?: boolean;
  };
  per_sentence: StyleSignalSentence[];
  model_version: string;
  calibrated: boolean;
  raw_score: number | null;
  windows: StyleSignalWindow[];
  aggregation: string;
  headline: string;
  note: string;
  reasons: string[];
}

export interface DetectorReport {
  disclaimer: string;
  word_count: number;
  total_matches: number;
  patterns: DetectorPatternGroup[];
  style_signal: StyleSignal;
}

export interface Reference {
  id: number;
  title: string;
  word_count: number;
  created_at: string;
}

export interface FactWarning {
  code: string;
  detail: string;
  severity: "soft" | "hard";
}

export interface DiffSegment {
  type: "equal" | "changed";
  text?: string;
  original: string;
  rewritten: string;
  risk: "none" | "meaning" | "number";
  low_change?: boolean;
  sentence_start?: boolean;
  sentence_end?: boolean;
  sentence_space?: boolean;
  warnings?: string[];
}

export interface SentenceRecord {
  source_ids: number[];
  source: string;
  text: string;
  rules: string[];
  similarity: number;
  status: "restructured" | "lexical" | "unchanged";
  restructured: boolean;
  flags: string[];
  allowed_drop?: boolean;
  operation?: string;
  operation_label?: string;
  validator?: string;
  meaning_score?: number;
  remaining_flags?: string[];
  fact_issues?: string[];
  warnings?: FactWarning[];
  index?: number;
}

export interface StyleCheck {
  sentences_restructured: number;
  sentences_total: number;
  words_changed_pct: number;
}

export interface HumanizePayload {
  text: string;
  tone: string;
  strength: string;
  variation: number;
  clean_invisible: boolean;
  replace_dashes: boolean;
  straight_quotes: boolean;
  intensity?: string;
  purpose?: string;
  locked_keywords?: string[];
  /** Explicit edit level 1-10; replaces the legacy strength names. */
  level?: number;
}

export interface EditLevel {
  level: number;
  label: string;
  description: string;
  max_sentences_restructured_pct: number;
  lexical_substitution_rate: number;
  clause_reordering: "none" | "limited" | "allowed";
  burstiness_target_cv: number;
  shipped: boolean;
}

export interface JobEvent {
  id: number;
  type: "queued" | "progress" | "partial" | "retry" | "done" | "error" | "cancelled" | "cancelling" | string;
  data: Record<string, unknown>;
  created_at?: number;
}

export interface ValidationSummary {
  meaning_preserved: boolean;
  hard_violations: (FactWarning & { sentence?: number })[];
  hard_issue_codes: string[];
  warning_count: number;
  sentences_reviewed: number;
}

export interface HumanizeMeta {
  // Legacy engine label: the backend sends "offline" even for Groq runs.
  // The actual provider for a result is `ai_mode` ("groq" | "rule").
  mode: string;
  rounds: number;
  rounds_requested?: number;
  kept_chunks?: number;
  density_before: number;
  density_after: number;
  fallback_used?: boolean;
  fallback_reason?: string;
  proxy_before?: unknown;
  proxy_after?: unknown;
  surviving_tells?: string[];
  errors?: { provider?: string; error: string; status?: number | null }[];
  noop_alarm?: boolean;
  few_edits_safe?: boolean;
  warning?: string;
  noop_reasons?: string[];
  ai_mode?: "groq" | "offline_ml" | "rule" | string;
  engine_mode?: string;
  ai_note?: string;
  engine_model?: string;
  groq_model?: string;
  groq_models?: string[];
  offline_model?: string;
  offline_models?: string[];
  purpose?: string;
  register?: string;
  strength?: string;
  validation?: ValidationSummary;
  changed_coverage?: {
    eligible: number;
    changed: number;
    protected_spans: number;
    unchanged: string[];
    fake_changes: string[];
    hard_violations: string[];
    fluency_breaks: string[];
    retries: number;
    passed: boolean;
  };
}

export interface AppSettings {
  mode: "basic" | "aggressive" | "enhanced" | "ninja";
  tone: string;
  purpose?: string;
  purposes?: string[];
  variation_mode: "fixed" | "new";
  seed: number;
  target_score: number;
  max_rounds: number;
  skip_extra_rounds_if_clean: boolean;
  keep_unchanged_percent: number;
  locked_keywords: string[];
  groq_key_set: boolean;
  engine_mode?: "auto" | "api" | "offline" | "rule" | string;
  offline_ml_enabled?: boolean;
  offline_ml_url?: string;
  offline_ml_model?: string;
  modes: string[];
  tones: string[];
  config_path: string;
}

export interface JobStatus {
  job_id: string;
  status: "queued" | "running" | "done" | "error" | "cancelled";
  stage: string;
  current: number;
  total: number;
  message: string;
  error: string | null;
  code: string;
  attempts?: number;
  max_attempts?: number;
  /** Paragraph-level output streamed while the job runs. */
  partial?: string;
  result?: HumanizeResult;
}

export interface AuthUser {
  id: string;
  email: string | null;
  provider: string;
  plan: string;
  is_admin: boolean;
  training_consent: boolean;
  auth_mode: string;
}

export interface AuthMe {
  user: AuthUser;
  subscription: {
    provider: string;
    status: string;
    plan: string;
    current_period_end: number | null;
  };
}

export interface PlanInfo {
  name: string;
  label: string;
  daily_words: number;
  monthly_words: number;
  max_words_per_request: number;
  purchasable: boolean;
}

export interface SubscriptionInfo {
  plan: PlanInfo;
  status: string;
  customer_id: string;
  subscription_id: string;
  current_period_end: number | null;
  usage: { used_day: number; used_month: number; reset_day_at: string; reset_month_at: string };
}

export interface PrivacyInfo {
  retention_days: number;
  training_consent: boolean;
  training_default: string;
  data_categories: string[];
  provider_processing: string;
  deletion: string;
}

export interface OpsMetrics {
  window_hours: number;
  requests_total: number;
  error_rate: number;
  latency_ms: { p50: number | null; p95: number | null; mean: number | null };
  queue_depth: number;
  jobs_by_status: Record<string, number>;
  jobs_finished: number;
  fallback_rate: number | null;
  violation_rate: number | null;
  cost: {
    priced_requests: number;
    total_usd: number | null;
    per_request_usd: number | null;
    pricing_configured: boolean;
  };
  tracing_enabled: boolean;
  alerts_fired?: unknown[];
}

export interface SentenceResult {
  text: string;
  report: SkillReport;
  meta: HumanizeMeta;
}

export interface AlternativeQuality {
  meaning_score: number;
  grammar_score: number;
  naturalness_score: number;
  structure_score: number;
  style_fit_score: number;
  ai_pattern_score: number;
  over_edit_score: number;
}

export interface SentenceAlternative {
  text: string;
  provider: "ai" | "local";
  intent: "conservative" | "natural" | "concise";
  quality: AlternativeQuality;
  score: number;
  change_ratio: number;
  length_ratio: number;
}

export interface SentenceAlternatives {
  intent: "conservative" | "natural" | "concise";
  count: number;
  alternatives: SentenceAlternative[];
}

export interface SkillSectionReport {
  section: number;
  name: string;
  found: number;
  fixed: number;
  survived: number;
  review: number;
}

export interface SkillReviewItem {
  id: string;
  section: number;
  name: string;
  snippet: string;
  hint: string;
  span: [number, number];
  tier: "A" | "B" | "C";
}

export interface SkillReport {
  found: number;
  fixed: number;
  survived: number;
  sections: SkillSectionReport[];
  review: SkillReviewItem[];
  dropped_by_rule: { section: number; id: string; snippet: string }[];
  reason: string;
}

export interface SkillAuditTell {
  id: string;
  section: number;
  name: string;
  snippet: string;
  span: [number, number];
}

export interface SkillAuditSentence {
  source_ids: number[];
  source: string;
  first: string;
  final: string;
  surviving_tells: SkillAuditTell[];
}

export interface SkillAudit {
  first_rewrite: string;
  final: string;
  held: boolean;
  next_round_targets: SkillAuditTell[];
  next_round_sentences: number[];
  second_round_changes: string[];
  sentences: SkillAuditSentence[];
}

export interface HumanizeResult {
  rewritten: string;
  sentences: SentenceRecord[];
  diff: { segments: DiffSegment[]; changed: number; review: number };
  style_check: StyleCheck;
  report: SkillReport;
  audit: SkillAudit;
  meta: HumanizeMeta;
  document_id: number;
  version_id: number;
}
