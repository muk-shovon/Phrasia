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

export interface DetectorReport {
  disclaimer: string;
  word_count: number;
  total_matches: number;
  patterns: DetectorPatternGroup[];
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
  ai_mode?: "groq" | "rule" | string;
  ai_note?: string;
  groq_model?: string;
  groq_models?: string[];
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
  modes: string[];
  tones: string[];
  config_path: string;
}

export interface JobStatus {
  job_id: string;
  status: "queued" | "running" | "done" | "error";
  stage: string;
  current: number;
  total: number;
  message: string;
  error: string | null;
  code: string;
  result?: HumanizeResult;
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
