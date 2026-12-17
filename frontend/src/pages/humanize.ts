import { api, errorMessage, streamJob } from "../api";
import type {
  DiffSegment, EditLevel, HumanizeMeta, HumanizeResult, SentenceAlternative, SkillReviewItem,
} from "../types";
import {
  button, card, clear, el, fieldWrap, getToggle, groqStatusPill, mlStatusPill, pageHead, select,
  setButtonLoading, setDraft, takeDraft, textarea, toast, toggle, wordCount,
} from "../ui";

const MAX_WORDS = 5000;
const REGISTERS = ["neutral", "formal", "conversational", "friendly", "concise", "direct", "warm"];
const PURPOSES = ["general", "academic", "blog", "business", "email", "technical", "personal", "storytelling", "marketing", "readme", "design_doc", "code_comment", "slack"];
const PURPOSE_LABELS: Record<string, string> = {
  readme: "README", design_doc: "Design document", code_comment: "Code comment", slack: "Slack/message",
};
// Fallback catalogue if /api/levels is unavailable; the API is authoritative.
const FALLBACK_LEVELS: EditLevel[] = [
  { level: 1, label: "Minimal", description: "Keep every sentence and word; only safe cleanup and punctuation normalization.", max_sentences_restructured_pct: 0, lexical_substitution_rate: 0.01, clause_reordering: "none", burstiness_target_cv: 0.15, shipped: true },
  { level: 2, label: "Light copyedit", description: "Tighten wording and remove obvious filler, without rebuilding sentences.", max_sentences_restructured_pct: 10, lexical_substitution_rate: 0.03, clause_reordering: "none", burstiness_target_cv: 0.18, shipped: true },
  { level: 3, label: "Clear", description: "Remove stock openers and mechanical tells; structure stays mostly stable.", max_sentences_restructured_pct: 25, lexical_substitution_rate: 0.05, clause_reordering: "none", burstiness_target_cv: 0.22, shipped: true },
  { level: 4, label: "Natural", description: "Vary openings and fix awkward phrasing while keeping the paragraph plan.", max_sentences_restructured_pct: 40, lexical_substitution_rate: 0.08, clause_reordering: "limited", burstiness_target_cv: 0.26, shipped: true },
  { level: 5, label: "Standard", description: "The default rewrite: rework wording and rhythm, keep every fact.", max_sentences_restructured_pct: 55, lexical_substitution_rate: 0.10, clause_reordering: "limited", burstiness_target_cv: 0.30, shipped: true },
  { level: 6, label: "Rewrite", description: "Rebuild clauses and split clumsy sentences; still no merging of separate facts.", max_sentences_restructured_pct: 70, lexical_substitution_rate: 0.14, clause_reordering: "limited", burstiness_target_cv: 0.34, shipped: true },
  { level: 7, label: "Strong", description: "Aggressive restructuring with clause reordering; facts still gate every edit.", max_sentences_restructured_pct: 80, lexical_substitution_rate: 0.18, clause_reordering: "allowed", burstiness_target_cv: 0.38, shipped: true },
  { level: 8, label: "Deep", description: "Merge and split where the meaning survives; the deepest shipped rewrite.", max_sentences_restructured_pct: 90, lexical_substitution_rate: 0.22, clause_reordering: "allowed", burstiness_target_cv: 0.42, shipped: true },
];

function strengthForLevel(level: number): string {
  if (level <= 3) return "light";
  if (level <= 6) return "standard";
  return "deep";
}

function levelForMode(mode: string | undefined, fallback = 5): number {
  const value = (mode ?? "").trim().toLowerCase();
  if (value === "light" || value === "basic") return 2;
  if (value === "deep" || value === "enhanced" || value === "ninja" || value === "heavy") return 8;
  if (value === "standard" || value === "medium" || value === "aggressive") return 5;
  return fallback;
}

function levelNote(spec: EditLevel | undefined): string {
  if (!spec) return "";
  const pct = Math.round(spec.lexical_substitution_rate * 100);
  return `${spec.description} Up to ${spec.max_sentences_restructured_pct}% of sentences restructured, ~${pct}% lexical substitution, clause reordering: ${spec.clause_reordering}.`;
}

function registerForTone(tone: string | undefined): string {
  const value = (tone ?? "").trim().toLowerCase();
  if (REGISTERS.includes(value)) return value;
  const legacy: Record<string, string> = {
    casual: "conversational",
    professional: "formal",
    academic: "formal",
    marketing: "direct",
    storytelling: "warm",
  };
  return legacy[value] ?? "neutral";
}

function purposeFor(value: string | undefined): string {
  const text = (value ?? "").trim().toLowerCase();
  return PURPOSES.includes(text) ? text : "general";
}

function appendText(parent: HTMLElement, text: string): void {
  parent.append(document.createTextNode(text));
}

interface IndexedReview extends SkillReviewItem { index: number }

function appendReviewedText(
  parent: HTMLElement,
  text: string,
  _start: number,
  _reviews: IndexedReview[],
  _badged: Set<number>,
): void {
  // No review tag, no underline, no element inside a word or hyphenated word.
  appendText(parent, text);
}

function renderSegment(
  parent: HTMLElement,
  segment: DiffSegment,
  showOriginal: boolean,
  output: string,
  outputCursor: { value: number },
  reviews: IndexedReview[],
  badged: Set<number>,
): void {
  const displayed = segment.type === "equal"
    ? (segment.text ?? segment.rewritten ?? "")
    : (segment.rewritten || "");
  const found = displayed ? output.indexOf(displayed, outputCursor.value) : outputCursor.value;
  const start = found >= 0 ? found : outputCursor.value;
  if (segment.type === "equal") {
    appendReviewedText(parent, displayed, start, reviews, badged);
    outputCursor.value = start + displayed.length;
    return;
  }
  // Only changed text is highlighted yellow; unchanged text is plain. Nothing is inserted inside a word.
  const span = el("span", "rounded bg-yellow-200 px-0.5 text-[var(--color-text)] hover:bg-yellow-300 cursor-pointer");
  span.title = segment.original ? `Original: ${segment.original}` : "Changed";
  span.dataset.original = segment.original || "";
  span.dataset.rewritten = displayed;
  span.role = "button";
  span.tabIndex = 0;
  if (showOriginal && segment.original) {
    span.title = `Original: ${segment.original} · Rewritten: ${displayed}`;
  }
  const neu = document.createElement("span");
  appendReviewedText(neu, displayed, start, reviews, badged);
  span.append(neu);
  // hover shows original; click toggles original text in place; revert also exists per sentence.
  span.addEventListener("click", () => {
    const original = span.dataset.original || "";
    const rewritten = span.dataset.rewritten || "";
    if (!original) return;
    const showingOriginal = span.dataset.showingOriginal === "true";
    span.dataset.showingOriginal = showingOriginal ? "false" : "true";
    span.textContent = showingOriginal ? rewritten : original;
    span.title = showingOriginal ? `Original: ${original}` : `Original: ${original} · Click to restore rewritten`;
  });
  parent.append(span);
  outputCursor.value = start + displayed.length;
}

function renderHighlighted(
  host: HTMLElement,
  segments: DiffSegment[],
  showOriginal: boolean,
  output: string,
  reviewItems: SkillReviewItem[],
): void {
  clear(host);
  const reviews: IndexedReview[] = reviewItems.map((item, index) => ({ ...item, index }));
  const outputCursor = { value: 0 };
  const badged = new Set<number>();
  const groups: DiffSegment[][] = [];
  let current: DiffSegment[] = [];
  for (const segment of segments) {
    if (segment.sentence_space) {
      if (current.length) groups.push(current);
      current = [];
      continue;
    }
    current.push(segment);
    if (segment.sentence_end) { groups.push(current); current = []; }
  }
  if (current.length) groups.push(current);
  groups.forEach((group, index) => {
    const wrap = el("span", "inline whitespace-pre-wrap");
    group.forEach((segment, item) => {
      renderSegment(wrap, segment, showOriginal, output, outputCursor, reviews, badged);
      if (item < group.length - 1) appendText(wrap, " ");
    });
    host.append(wrap);
    if (index < groups.length - 1) appendText(host, " ");
  });
}

const HARD_FACT_CODES = new Set([
  "missing_number", "missing_percentage", "missing_unit", "changed_date",
  "missing_url", "changed_url", "changed_quote", "changed_code",
  "missing_name", "missing_negation", "changed_negation",
  "missing_quantifier", "changed_quantifier", "missing_modal",
  "missing_action", "date_event_order_changed", "role_swap",
]);

function modelLabel(meta: HumanizeMeta): string {
  if (meta.ai_mode === "ml") {
    return meta.engine_model || "";
  }
  const models = meta.groq_models?.length ? meta.groq_models : meta.groq_model ? [meta.groq_model] : [];
  return models.filter(Boolean).join(", ");
}

function providerLines(meta: HumanizeMeta): string[] {
  const note = meta.ai_note ?? "";
  if (meta.ai_mode === "groq") {
    const lines = [
      "Rewritten with Groq and checked locally.",
      "Groq candidate accepted after fact and grammar checks.",
      "This text was sent to Groq for rewriting and checked locally before acceptance.",
    ];
    if (note.includes("rule engine handled")) {
      lines.push("Local fallback was used for some paragraphs; see the note above for the reason.");
    }
    return lines;
  }
  if (meta.ai_mode === "ml") {
    return [
      "Rewritten with the in-process Python-trained ML model and checked locally.",
      "Local ML candidate accepted after fact and grammar checks.",
      "Local ML rewrite uses an in-process trained model from 15 books to propose rewrites and select the best candidate, fact-safe.",
      "This text stayed on this machine; the local ML model scores rule candidates and is not a generative LLM.",
    ];
  }
  if (meta.ai_mode === "rule" && note.startsWith("Groq could not rewrite")) {
    return ["Local fallback used because the Groq candidate failed validation."];
  }
  if (meta.ai_mode === "rule" && note.startsWith("The local ML model is not trained")) {
    return ["The local ML model is not trained or installed. The local deterministic engine was used."];
  }
  if (meta.ai_mode === "rule" && note.startsWith("Rule engine selected")) {
    return ["Built-in rule engine selected. Everything stayed on this machine."];
  }
  if (meta.ai_mode === "rule" && note.startsWith("No Groq API key is set and the local ML model is not trained")) {
    return ["No Groq API key is set and the local ML model is not trained. The local deterministic engine was used."];
  }
  if (meta.ai_mode === "rule" && note.startsWith("No Groq API key is set")) {
    return ["No Groq API key is set. The local deterministic engine was used."];
  }
  return ["Local pattern signal - not a commercial detector score."];
}

function fallbackLine(meta: HumanizeMeta): string {
  const note = meta.ai_note ?? "";
  if (meta.fallback_used) {
    return `Fallback: local engine used${meta.fallback_reason ? ` - ${meta.fallback_reason}` : ""}.`;
  }
  if (meta.ai_mode === "groq" && note.includes("rule engine handled")) {
    return "Fallback: local engine handled some paragraphs.";
  }
  if (meta.ai_mode === "rule" && note.startsWith("Groq could not rewrite")) {
    return "Fallback: local engine used because the Groq candidate failed validation.";
  }
  if (meta.ai_mode === "rule" && note.startsWith("The local ML model is not trained")) {
    return "Fallback: local engine used because the in-process ML model is not trained.";
  }
  if (meta.ai_mode === "rule") {
    return "Fallback: not applicable - no external AI engine was active, so the local engine ran directly.";
  }
  return "Fallback: not used.";
}

function meaningSafetyText(result: HumanizeResult): string {
  const validation = result.meta.validation;
  if (validation) {
    if (!validation.meaning_preserved) {
      const codes = validation.hard_issue_codes.join(", ") || "hard fact violation";
      return `Meaning-safety: hard violations found (${codes}) — review before use.`;
    }
    return `Meaning-safety: no hard fact violations found by local checks (${validation.warning_count} soft warning${validation.warning_count === 1 ? "" : "s"} to review).`;
  }
  const hardCodes = new Set<string>();
  let warningCount = 0;
  for (const sentence of result.sentences) {
    warningCount += sentence.warnings?.length ?? 0;
    for (const code of sentence.fact_issues ?? []) {
      if (HARD_FACT_CODES.has(code)) hardCodes.add(code);
    }
  }
  if (hardCodes.size) {
    return `Meaning-safety: hard violations found (${[...hardCodes].join(", ")}) — review before use.`;
  }
  return `Meaning-safety: no hard fact violations found by local checks (${warningCount} soft warning${warningCount === 1 ? "" : "s"} to review).`;
}

function describeMeta(meta: HumanizeMeta): string {
  const rounds = meta.rounds ? ` ${meta.rounds} local round${meta.rounds === 1 ? "" : "s"}.` : "";
  return `${providerLines(meta).join(" ")}${rounds}`;
}

export async function renderHumanize(root: HTMLElement): Promise<void> {
  root.replaceChildren(pageHead(
    "Humanizer",
    "Natural, meaning-safe rewriting with an honest style signal. Choose Groq API, local ML, or automatic. Every result is checked locally.",
  ));

  let initialPurpose = "general";
  let initialRegister = "neutral";
  let initialLevel = 5;
  let initialEngineMode = "auto";
  let levelCatalogue: EditLevel[] = FALLBACK_LEVELS;
  try {
    const settings = await api.settings();
    initialPurpose = purposeFor(settings.purpose);
    initialRegister = registerForTone(settings.tone);
    initialLevel = levelForMode(settings.mode);
    initialEngineMode = settings.engine_mode ?? "auto";
  } catch {
    // Server settings unavailable: use neutral defaults.
  }
  try {
    const catalogue = await api.levels();
    if (catalogue.levels.length) levelCatalogue = catalogue.levels;
    if (!levelCatalogue.some((item) => item.level === initialLevel)) {
      initialLevel = catalogue.default || levelCatalogue[0]?.level || 5;
    }
  } catch {
    // Older backend: the fallback catalogue still exposes levels 1-8.
  }

  const controls = card("mb-4 p-4 md:p-5");
  const grid = el("div", "grid gap-3 sm:grid-cols-2 lg:grid-cols-4");
  const purposeSel = select(PURPOSES.map((value) => ({ value, label: PURPOSE_LABELS[value] ?? value[0]!.toUpperCase() + value.slice(1) })));
  purposeSel.value = initialPurpose;
  grid.append(fieldWrap("Purpose", purposeSel));

  const toneSel = select(REGISTERS.map((value) => ({ value, label: value[0]!.toUpperCase() + value.slice(1) })));
  toneSel.value = initialRegister;
  grid.append(fieldWrap("Tone / register", toneSel));

  const levelSel = select(levelCatalogue.map((item) => ({
    value: String(item.level),
    label: `${item.level} · ${item.label}`,
  })));
  levelSel.value = String(initialLevel);
  grid.append(fieldWrap("Edit level", levelSel));


  const cleanRow = el("label", "flex items-center gap-3 min-h-[42px] cursor-pointer");
  const cleanToggle = toggle(true, "Clean invisible characters");
  cleanRow.append(cleanToggle, el("span", "text-sm font-medium text-[var(--color-text)]", "Clean invisible characters"));
  grid.append(fieldWrap("Input", cleanRow));

  const more = el("details", "mt-4 border-t border-[var(--color-border)] pt-3");
  more.append(el("summary", "cursor-pointer select-none text-sm font-semibold text-[var(--color-text)]", "More options"));
  const moreGrid = el("div", "mt-3 grid gap-3 sm:grid-cols-2");
  const originalRow = el("label", "flex items-center gap-3 min-h-[42px] cursor-pointer");
  const originalToggle = toggle(false, "Show original wording");
  originalRow.append(originalToggle, el("span", "text-sm font-medium text-[var(--color-text)]", "Show original wording"));
  moreGrid.append(originalRow);
  const dashRow = el("label", "flex items-center gap-3 min-h-[42px] cursor-pointer");
  const dashToggle = toggle(true, "Replace dashes");
  dashRow.append(dashToggle, el("span", "text-sm font-medium text-[var(--color-text)]", "Replace dashes"));
  moreGrid.append(dashRow);
  const quoteRow = el("label", "flex items-center gap-3 min-h-[42px] cursor-pointer");
  const quoteToggle = toggle(true, "Straight quotes");
  quoteRow.append(quoteToggle, el("span", "text-sm font-medium text-[var(--color-text)]", "Straight quotes"));
  moreGrid.append(quoteRow);
  more.append(moreGrid);
  const levelHelp = el("p", "mt-2 text-xs text-[var(--color-text-subtle)]", levelNote(
    levelCatalogue.find((item) => item.level === initialLevel),
  ));
  more.append(levelHelp);
  levelSel.addEventListener("change", () => {
    levelHelp.textContent = levelNote(
      levelCatalogue.find((item) => String(item.level) === levelSel.value),
    );
  });
  let engineMode = initialEngineMode;
  const engineButtons = el("div", "flex flex-wrap gap-2");
  const engineRow = el("div", "mb-3 flex flex-wrap items-center gap-2");
  engineRow.append(el("span", "text-sm font-semibold text-[var(--color-text)]", "Engine:"), engineButtons);
  function renderEngineButtons(): void {
    clear(engineButtons);
    const choices = [
      { value: "auto", label: "Auto" },
      { value: "api", label: "Groq API" },
      { value: "ml", label: "Local ML" },
      { value: "rule", label: "Rule engine" },
    ];
    for (const choice of choices) {
      engineButtons.append(button(
        choice.label,
        engineMode === choice.value ? "primary" : "secondary",
        () => void setEngineMode(choice.value),
        { size: "sm" },
      ));
    }
  }
  async function setEngineMode(value: string): Promise<void> {
    engineMode = value;
    renderEngineButtons();
    try {
      await api.saveSettings({ engine_mode: value });
      const messages: Record<string, string> = {
        auto: "Auto selected: Groq when an API key is set, otherwise the local ML engine when its trained model is available, otherwise the local rule engine.",
        api: "Groq API selected. Add a Groq API key in Settings if you have not yet.",
        ml: "Local ML selected. Phrasia's in-process Python-trained model scores rule candidates on this machine; no external model server is used.",
        rule: "Rule engine selected. The deterministic local engine runs directly.",
      };
      toast(messages[value] ?? "Engine updated.", "success");
    } catch (err) {
      toast(errorMessage(err), "error");
    }
  }
  renderEngineButtons();
  controls.append(engineRow, grid, more);
  root.append(controls);

  const workspace = el("div", "grid gap-4 xl:grid-cols-2");
  const left = card("flex flex-col min-w-0 p-4");
  const leftHead = el("div", "flex items-center justify-between gap-3 mb-3");
  leftHead.append(el("h2", "text-base font-semibold text-[var(--color-text)]", "Original"));
  const leftCount = el("span", "text-xs font-medium text-[var(--color-text-subtle)]", `0 / ${MAX_WORDS} words`);
  const clearBtn = button("Clear", "ghost", () => { original.value = ""; syncLeft(); }, { size: "sm" });
  leftHead.append(leftCount, clearBtn);
  const original = textarea("Paste text here...", 10);
  original.className = "field-textarea h-56 md:h-64 min-h-[14rem] md:min-h-[16rem] resize-y overflow-auto p-4 text-base leading-relaxed whitespace-pre-wrap";
  original.spellcheck = true;
  left.append(leftHead, original);
  workspace.append(left);

  const right = card("flex flex-col min-w-0 p-4");
  const rightHead = el("div", "flex items-center justify-between gap-3 mb-3");
  rightHead.append(el("h2", "text-base font-semibold text-[var(--color-text)]", "Rewritten"));
  const rightCount = el("span", "text-xs font-medium text-[var(--color-text-subtle)]", "0 words");
  rightHead.append(rightCount);
  const plain = textarea("Your rewritten text appears here.", 10);
  plain.className = "field-textarea h-56 md:h-64 min-h-[14rem] md:min-h-[16rem] resize-y overflow-auto p-4 text-base leading-relaxed whitespace-pre-wrap";
  plain.readOnly = true;
  const highlighted = el("div", "hidden h-56 md:h-64 min-h-[14rem] md:min-h-[16rem] overflow-auto rounded-[var(--radius-md)] border border-[var(--color-border-strong)] bg-[var(--color-cornsilk-600)] p-4 text-base leading-relaxed text-[var(--color-text)] whitespace-pre-wrap");
  right.append(rightHead, plain, highlighted);
  workspace.append(right);
  root.append(workspace);

  const actions = card("mt-4 p-4 md:p-5");
  const row = el("div", "flex flex-wrap gap-2");
  const humanizeBtn = button("Humanize", "primary", () => void submit(0));
  const regenerateBtn = button("Regenerate", "secondary", () => void submit(variation + 1));
  const copyBtn = button("Copy", "secondary", () => void copyOutput());
  const txtBtn = button("Download .txt", "secondary", () => void download("txt"));
  const docxBtn = button("Download .docx", "secondary", () => void download("docx"));
  const useBtn = button("Use as input", "secondary", () => useAsInput());
  for (const item of [copyBtn, txtBtn, docxBtn, useBtn, regenerateBtn]) item.disabled = true;
  // Simple primary screen: Humanize + Copy (output) + Regenerate only.
  row.append(humanizeBtn, copyBtn, regenerateBtn);
  void groqStatusPill().then((pill) => row.append(pill));
  void mlStatusPill().then((pill) => row.append(pill));

  const progress = el("div", "mt-3 hidden");
  const progressLabel = el("p", "text-xs font-medium text-[var(--color-text-muted)]", "Starting");
  const barOuter = el("div", "mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[var(--color-cornsilk-600)]");
  const barFill = el("div", "h-full w-0 bg-[var(--color-accent)] transition-all duration-300");
  barOuter.append(barFill);
  progress.append(progressLabel, barOuter);

  const notice = el("p", "mt-2 hidden text-xs text-[var(--color-text-subtle)]", "Already rewritten; rewriting again changes little.");
  const aiNote = el("p", "mt-2 hidden text-xs text-[var(--color-text-subtle)]", "");
  const aidNote = el(
    "p",
    "mt-2 text-xs text-[var(--color-text-subtle)]",
    "Results are a writing aid. They cannot guarantee anything about third-party detectors. With Groq selected and an API key set, Humanize sends your text to Groq; local ML runs an in-process Python-trained statistical model on this machine and sends no text off it. Otherwise everything stays on this machine.",
  );
  actions.append(row, progress, notice, aiNote, aidNote);
  root.append(actions);

  const feedbackCard = card("mt-4 p-4 md:p-5");
  feedbackCard.append(el("h2", "text-base font-semibold text-[var(--color-text)] mb-2", "Keep or correct this result"));
  feedbackCard.append(el(
    "p",
    "text-sm text-[var(--color-text-muted)]",
    "Accepted and edited results become examples for later prompts. Nothing is sent anywhere by this action.",
  ));
  const feedbackRow = el("div", "mt-3 flex flex-wrap gap-2");
  const upBtn = button("Looks good", "secondary", () => void sendFeedback("accepted", plainOutput), { size: "sm" });
  const downBtn = button("Not useful", "ghost", () => void sendFeedback("rejected", ""), { size: "sm" });
  upBtn.disabled = true;
  downBtn.disabled = true;
  feedbackRow.append(upBtn, downBtn);
  const editArea = textarea("Adjust the result, then save it as an example.", 4);
  editArea.className = "field-textarea mt-3 min-h-[6rem]";
  editArea.disabled = true;
  const saveEditBtn = button("Save edited version", "secondary", () => void sendFeedback("edited", editArea.value), { size: "sm" });
  saveEditBtn.disabled = true;
  saveEditBtn.classList.add("mt-2");
  feedbackCard.append(feedbackRow, editArea, saveEditBtn);

  const styleCard = card("mt-4 p-4 md:p-5");
  styleCard.append(el("h2", "text-base font-semibold text-[var(--color-text)] mb-3", "Style check"));
  const styleHost = el("div");
  styleCard.append(styleHost);

  const sentenceCard = card("mt-4 p-4 md:p-5");
  sentenceCard.append(el("h2", "text-base font-semibold text-[var(--color-text)] mb-1", "Sentence by sentence"));
  sentenceCard.append(el(
    "p",
    "text-sm text-[var(--color-text-muted)] mb-3",
    "One rewrite call per sentence, or per adjacent pair. Revert a sentence to its source or re-humanize only that sentence.",
  ));
  const sentenceHost = el("div", "space-y-2");
  sentenceCard.append(sentenceHost);
  // Feedback/style/sentence cards stay unmounted: simple UI only.

  let current: HumanizeResult | null = null;
  let variation = 0;
  let plainOutput = "";
  let staleDiff = false;
  type AltIntent = "conservative" | "natural" | "concise";
  interface AltState {
    intent: AltIntent;
    status: "idle" | "loading" | "ready" | "error";
    items: SentenceAlternative[];
    message?: string;
  }
  const alternativeState = new Map<number, AltState>();

  function sentenceSpan(index: number): { start: number; end: number } | null {
    if (!current) return null;
    let cursor = 0;
    for (let i = 0; i < index; i += 1) {
      const text = current.sentences[i]?.text;
      if (!text) continue;
      const found = plainOutput.indexOf(text, cursor);
      if (found < 0) return null;
      cursor = found + text.length;
    }
    const text = current.sentences[index]?.text;
    if (!text) return { start: cursor, end: cursor };
    const start = plainOutput.indexOf(text, cursor);
    if (start < 0) return null;
    return { start, end: start + text.length };
  }

  function replaceSentenceText(index: number, next: string): boolean {
    if (!current) return false;
    const span = sentenceSpan(index);
    if (!span) return false;
    const before = plainOutput.slice(0, span.start);
    const pad = span.start === span.end && span.start > 0 ? " " : "";
    plainOutput = before + pad + next + plainOutput.slice(span.end);
    return true;
  }

  function clearAlternatives(index: number): void {
    alternativeState.delete(index);
  }

  const syncLeft = (): void => {
    const n = wordCount(original.value);
    leftCount.textContent = `${n.toLocaleString()} / ${MAX_WORDS} words`;
    leftCount.className = "text-xs font-medium " + (n > MAX_WORDS ? "text-[var(--color-danger)]" : "text-[var(--color-text-subtle)]");
  };
  const syncRight = (): void => { rightCount.textContent = `${wordCount(plainOutput).toLocaleString()} words`; };
  original.addEventListener("input", syncLeft);
  original.value = takeDraft();
  syncLeft();
  syncRight();

  function setProgress(message: string, at: number, total: number): void {
    progress.classList.remove("hidden");
    progressLabel.textContent = message;
    const pct = total > 0 ? Math.max(8, Math.min(100, Math.round((at / total) * 100))) : 20;
    barFill.style.width = `${pct}%`;
  }
  function hideProgress(): void {
    window.setTimeout(() => progress.classList.add("hidden"), 900);
  }

  function currentLevel(): number {
    const parsed = Number(levelSel.value);
    return Number.isFinite(parsed) && parsed >= 1 ? parsed : initialLevel;
  }

  async function runJob(payload: Parameters<typeof api.startJob>[0]): Promise<HumanizeResult> {
    // One key per submission: a double click cannot create two jobs, while a
    // deliberate Regenerate (new variation) is a new submission.
    const idempotencyKey = globalThis.crypto?.randomUUID?.()
      ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    const started = await api.startJob(payload, idempotencyKey);
    let lastEventId = 0;
    let streamFailures = 0;
    for (let round = 0; round < 25; round += 1) {
      const outcome: { result: HumanizeResult | null; failure: string | null } = {
        result: null,
        failure: null,
      };
      try {
        await streamJob(started.job_id, (event) => {
          if (event.id > lastEventId) lastEventId = event.id;
          if (event.type === "progress") {
            setProgress(
              String(event.data.message ?? "Working"),
              Number(event.data.current ?? 0),
              Number(event.data.total ?? 0),
            );
          } else if (event.type === "partial") {
            const text = String(event.data.text ?? "");
            if (text) {
              plain.value = text;
              rightCount.textContent = `${wordCount(text).toLocaleString()} words`;
            }
          } else if (event.type === "done") {
            const result = event.data.result as HumanizeResult | undefined;
            if (result) outcome.result = result;
          } else if (event.type === "error") {
            outcome.failure = String(event.data.message ?? "The rewrite failed.");
          } else if (event.type === "cancelled") {
            outcome.failure = "The rewrite was cancelled.";
          }
        }, lastEventId);
      } catch (err) {
        streamFailures += 1;
        if (streamFailures > 5) throw err;
        await new Promise((resolve) => window.setTimeout(resolve, 400 * streamFailures));
        continue;
      }
      if (outcome.result) return outcome.result;
      if (outcome.failure) throw new Error(outcome.failure);
      // The server closed the stream without a terminal event (for example a
      // proxy timeout). Poll once, then reconnect from Last-Event-ID.
      const job = await api.job(started.job_id);
      setProgress(job.message || "Working", job.current, job.total);
      if (job.status === "done") {
        if (!job.result) throw new Error("The rewrite finished without a result.");
        return job.result;
      }
      if (job.status === "error") throw new Error(job.error || "The rewrite failed.");
      if (job.status === "cancelled") throw new Error("The rewrite was cancelled.");
    }
    throw new Error("The rewrite took too long. Try a shorter passage.");
  }

  function renderSentences(result: HumanizeResult | null): void {
    clear(sentenceHost);
    if (!result || !result.sentences.length) {
      sentenceHost.append(el("p", "text-sm text-[var(--color-text-muted)]", "No sentence data yet."));
      return;
    }
    result.sentences.forEach((sentence, index) => {
      const row = el("div", "rounded-lg border border-[var(--color-border)] px-3 py-2");
      const head = el("div", "flex flex-wrap items-center justify-between gap-2");
      const title = el("p", "text-xs font-semibold text-[var(--color-text)]", `Sentence ${sentence.index ?? index + 1}`);
      if (sentence.source !== sentence.text) {
        const op = el("span", "rounded-full bg-[var(--color-cornsilk-600)] px-2 py-0.5 text-[11px] font-semibold text-[var(--color-text-muted)]", sentence.operation_label ?? sentence.operation ?? "Local rule");
        head.append(title, op);
      } else {
        head.append(title);
      }
      row.append(head);
      if (sentence.source && sentence.source !== sentence.text) {
        row.append(el("p", "mt-1 text-xs text-[var(--color-text-subtle)] line-through", sentence.source));
      }
      row.append(el("p", "mt-1 text-sm text-[var(--color-text)]", sentence.text || "(dropped)"));
      const note = el("p", "mt-1 text-[11px] text-[var(--color-text-subtle)]",
        `${sentence.validator ?? "passed"}${sentence.remaining_flags?.length ? ` · ${sentence.remaining_flags.join(", ")}` : ""}`);
      row.append(note);
      if (sentence.warnings?.length) {
        const seen = new Set<string>();
        const warnings = sentence.warnings
          .filter((warning) => {
            if (!warning?.detail || seen.has(warning.code)) return false;
            seen.add(warning.code);
            return true;
          })
          .slice(0, 4)
          .map((warning) => `${warning.code}: ${warning.detail}`);
        if (warnings.length) {
          row.append(el("p", "mt-1 rounded-lg border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-800",
            `Meaning check: ${warnings.join("; ")}`));
        }
      }
      const actions = el("div", "mt-2 flex flex-wrap items-center gap-2");
      actions.append(button("Re-humanize", "secondary", () => void rehumanizeSentence(index), { size: "sm" }));
      actions.append(button("Revert", "ghost", () => revertSentence(index), { size: "sm" }));
      actions.append(button("Thumbs up", "ghost", () => void sendSentenceFeedback(index, "accepted"), { size: "sm" }));
      actions.append(button("Thumbs down", "ghost", () => void sendSentenceFeedback(index, "rejected"), { size: "sm" }));
      const intentSel = select([
        { value: "conservative", label: "Conservative" },
        { value: "natural", label: "Natural" },
        { value: "concise", label: "Concise" },
      ], "max-w-[9rem]");
      intentSel.value = alternativeState.get(index)?.intent ?? "natural";
      intentSel.setAttribute("aria-label", `Alternative style for sentence ${sentence.index ?? index + 1}`);
      actions.append(intentSel);
      actions.append(button(
        "Other options", "ghost",
        () => void requestAlternatives(index, intentSel.value as AltIntent),
        { size: "sm" },
      ));
      row.append(actions);
      const altHost = el("div", "mt-2");
      row.append(altHost);
      renderAlternativeList(index, altHost);
      sentenceHost.append(row);
    });
  }

  function renderAlternativeList(index: number, host: HTMLElement): void {
    clear(host);
    const state = alternativeState.get(index);
    if (!state) return;
    if (state.status === "loading") {
      host.append(el("p", "text-xs text-[var(--color-text-subtle)]", "Finding safe alternatives..."));
      return;
    }
    if (state.status === "error") {
      host.append(el("p", "text-xs text-[var(--color-danger)]", state.message ?? "Could not load alternatives."));
      return;
    }
    if (!state.items.length) {
      host.append(el("p", "text-xs text-[var(--color-text-subtle)]",
        "No safe alternatives for this sentence, so it stays as it is."));
      return;
    }
    const list = el("div", "space-y-2");
    for (const alt of state.items) {
      const item = el("div", "rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2");
      item.append(el("p", "text-sm text-[var(--color-text)]", alt.text));
      const meta = el("div", "mt-1 flex flex-wrap items-center gap-2");
      meta.append(el("span", "text-[11px] text-[var(--color-text-subtle)]",
        `${alt.provider === "ai" ? "Groq" : "Local"} · ${alt.intent} · fit ${Math.round(alt.score)}/100 · ${Math.round(alt.change_ratio * 100)}% changed`));
      meta.append(button("Use this", "secondary", () => applyAlternative(index, alt), { size: "sm" }));
      item.append(meta);
      list.append(item);
    }
    host.append(list);
  }

  async function requestAlternatives(index: number, intent: AltIntent): Promise<void> {
    if (!current) return;
    const sentence = current.sentences[index];
    if (!sentence) return;
    const text = sentence.text || sentence.source;
    if (!text.trim()) return;
    alternativeState.set(index, { intent, status: "loading", items: [] });
    renderSentences(current);
    try {
      const result = await api.alternatives({
        text,
        intent,
        tone: toneSel.value,
        strength: strengthForLevel(currentLevel()),
        purpose: purposeSel.value,
        limit: 3,
      });
      alternativeState.set(index, { intent, status: "ready", items: result.alternatives ?? [] });
    } catch (err) {
      alternativeState.set(index, { intent, status: "error", items: [], message: errorMessage(err) });
    }
    if (current) renderSentences(current);
  }

  function applyAlternative(index: number, alt: SentenceAlternative): void {
    if (!current) return;
    const sentence = current.sentences[index];
    if (!sentence) return;
    if (!replaceSentenceText(index, alt.text)) {
      toast("That sentence moved in the text. Apply this alternative manually.", "error");
      return;
    }
    sentence.text = alt.text;
    sentence.status = "restructured";
    sentence.restructured = true;
    sentence.operation = "alternative";
    sentence.operation_label = alt.provider === "ai" ? "Groq alternative" : "Local alternative";
    staleDiff = true;
    plain.value = plainOutput;
    editArea.value = plainOutput;
    setDraft(plainOutput);
    syncRight();
    renderSentences(current);
    renderOutput();
    toast("Alternative applied. Revert restores the original sentence.", "success");
  }

  function renderStyle(result: HumanizeResult | null): void {
    clear(styleHost);
    if (!result) {
      styleHost.append(el("p", "text-sm text-[var(--color-text-muted)]", "Run Humanize to see how the text was cleaned."));
      return;
    }
    const s = result.style_check;
    const report = result.report;
    const meta = result.meta;

    styleHost.append(el("p", "text-sm font-semibold text-[var(--color-text)]", describeMeta(meta)));
    const model = modelLabel(meta);
    if ((meta.ai_mode === "groq" || meta.ai_mode === "ml") && model) {
      styleHost.append(el("p", "mt-1 text-xs text-[var(--color-text-muted)]", `Model used: ${model}.`));
    }
    styleHost.append(el("p", "mt-1 text-xs text-[var(--color-text-muted)]", fallbackLine(meta)));

    styleHost.append(el("h3", "mt-4 text-sm font-semibold text-[var(--color-text)]", "Validation report"));
    const safety = meaningSafetyText(result);
    styleHost.append(el(
      "p",
      safety.includes("hard violations found")
        ? "mt-1 rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-800"
        : "mt-1 rounded-lg border border-[var(--color-border)] px-3 py-2 text-xs text-[var(--color-text-muted)]",
      safety,
    ));
    styleHost.append(el(
      "p",
      "mt-1 text-xs text-[var(--color-text-muted)]",
      `Words changed: ${s.words_changed_pct}%. Diff: ${result.diff.changed} changed fragment${result.diff.changed === 1 ? "" : "s"}, ${result.diff.review} needing review.`,
    ));
    styleHost.append(el("p", "mt-1 text-xs text-[var(--color-text-subtle)]", "Local pattern signal — not a commercial detector score."));
    if (meta.noop_alarm || meta.few_edits_safe) {
      const reasons = meta.noop_reasons?.slice(0, 6).join(", ") || "meaning guard / content retention / no safe precondition";
      styleHost.append(el("p", "mt-1 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800",
        `Few edits were safe. Reasons: ${reasons}.`));
    }
    const density = `Pattern density: ${meta.density_before} to ${meta.density_after} per 100 words.`;
    styleHost.append(el("p", "mt-1 text-xs text-[var(--color-text-subtle)]", density));
    const pb = meta.proxy_before as { score?: number } | undefined;
    const pa = meta.proxy_after as { score?: number } | undefined;
    if (pb && pa && pb.score !== undefined && pa.score !== undefined) {
      styleHost.append(el("p", "mt-1 text-xs text-[var(--color-text-subtle)]",
        `Local pattern signal (not a commercial detector score): ${pb.score} to ${pa.score}.`));
    }
    const tells = meta.surviving_tells;
    if (tells && tells.length) styleHost.append(el("p", "mt-1 text-xs text-[var(--color-text-subtle)]", `Surviving tells: ${tells.join(", ")}.`));

    styleHost.append(el(
      "p",
      "mt-3 text-sm font-semibold text-[var(--color-text)]",
      `Tells found ${report.found}, fixed ${report.fixed}, still present ${report.survived}`,
    ));
    if (report.reason) styleHost.append(el("p", "mt-1 text-xs text-[var(--color-text-subtle)]", `Kept unchanged: ${report.reason}.`));

    if (report.sections.length) {
      const sectionList = el("div", "mt-3 divide-y divide-[var(--color-border)] rounded-lg border border-[var(--color-border)]");
      for (const section of report.sections) {
        const rowText = `Â§${section.section} ${section.name}: ${section.found} found, ${section.fixed} fixed${section.survived ? `, ${section.survived} still present` : ""}`;
        sectionList.append(el("p", "px-3 py-2 text-sm text-[var(--color-text-muted)]", rowText));
      }
      styleHost.append(sectionList);
    }

    const reviewHead = el("h3", "mt-5 text-sm font-semibold text-[var(--color-text)]", "Needs review");
    styleHost.append(reviewHead);
    if (!report.review.length) {
      styleHost.append(el("p", "mt-1 text-sm text-[var(--color-text-muted)]", "No flagged passages remain."));
    } else {
      const reviewList = el("div", "mt-2 space-y-2");
      report.review.forEach((item) => {
        const row = el("div", "rounded-lg border border-[var(--color-border)] px-3 py-2");
        const head = el("div", "w-full text-left");
        head.append(el("p", "text-xs font-semibold text-[var(--color-text)]", `Â§${item.section} ${item.name}`));
        head.append(el("p", "mt-1 text-sm text-[var(--color-text)]", `“${item.snippet}”`));
        head.append(el("p", "mt-1 text-xs text-[var(--color-text-muted)]", item.hint));
        const refresh = button("Re-humanize this passage", "secondary", (event) => {
          event.stopPropagation();
          void rehumanize(item, refresh);
        }, { size: "sm" });
        refresh.classList.add("mt-2");
        row.append(head, refresh);
        reviewList.append(row);
      });
      styleHost.append(reviewList);
    }

    const warnings = result.sentences.flatMap((sentence) =>
      (sentence.warnings ?? []).map((warning) => ({ ...warning, sentence: sentence.index })));
    if (warnings.length) {
      const head = el("h3", "mt-5 text-sm font-semibold text-[var(--color-text)]", "Meaning check");
      styleHost.append(head, el("p", "mt-1 text-xs text-[var(--color-text-muted)]",
        "Advisory checks only. Each one names what to compare; none is a detector score."));
      const list = el("div", "mt-2 space-y-1");
      const seen = new Set<string>();
      for (const warning of warnings) {
        const key = `${warning.sentence}:${warning.code}`;
        if (seen.has(key)) continue;
        seen.add(key);
        list.append(el("p", "rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800",
          `Sentence ${warning.sentence ?? "?"} · ${warning.code}: ${warning.detail}`));
      }
      styleHost.append(list);
    }
    styleHost.append(el("p", "mt-4 border-t border-[var(--color-border)] pt-3 text-xs text-[var(--color-text-subtle)]", `Sentences restructured: ${s.sentences_restructured} of ${s.sentences_total}. Words changed: ${s.words_changed_pct}%. These are writing-pattern signals, not proof of authorship.`));
  }

  function renderOutput(): void {
    const on = !!current && plainOutput.length > 0;
    plain.classList.toggle("hidden", on && !staleDiff);
    highlighted.classList.toggle("hidden", !on || staleDiff);
    if (on && current && !staleDiff) renderHighlighted(
      highlighted,
      current.diff.segments,
      getToggle(originalToggle),
      plainOutput,
      current.report.review,
    );
  }
  originalToggle.addEventListener("click", () => { window.setTimeout(renderOutput, 0); });

  function applyResult(result: HumanizeResult): void {
    current = result;
    alternativeState.clear();
    if (result.meta.ai_note) {
      aiNote.textContent = result.meta.ai_note;
      aiNote.classList.remove("hidden");
    } else {
      aiNote.classList.add("hidden");
    }
    plainOutput = result.rewritten;
    staleDiff = false;
    plain.value = plainOutput;
    editArea.value = plainOutput;
    setDraft(plainOutput);
    for (const item of [copyBtn, txtBtn, docxBtn, useBtn, regenerateBtn, upBtn, downBtn, saveEditBtn]) item.disabled = false;
    editArea.disabled = false;
    syncRight();
    renderStyle(current);
    renderSentences(current);
    renderOutput();
  }

  async function submit(nextVariation: number): Promise<void> {
    const text = original.value.trim();
    if (!text) { toast("Paste some text first.", "error"); original.focus(); return; }
    if (wordCount(text) > MAX_WORDS) { toast(`The limit is ${MAX_WORDS.toLocaleString()} words per request.`, "error"); return; }
    variation = nextVariation;
    setButtonLoading(humanizeBtn, true, "Rewriting...");
    setProgress("Sending the passage", 0, 1);
    try {
      const result = await runJob({
        text,
        tone: toneSel.value,
        strength: strengthForLevel(currentLevel()),
        variation,
        clean_invisible: getToggle(cleanToggle),
        replace_dashes: getToggle(dashToggle),
        straight_quotes: getToggle(quoteToggle),
        purpose: purposeSel.value,
        level: currentLevel(),
      });
      applyResult(result);
      toast("Rewrite complete.", "success");
    } catch (err) { toast(errorMessage(err), "error"); }
    finally {
      setButtonLoading(humanizeBtn, false);
      humanizeBtn.textContent = "Humanize";
      hideProgress();
    }
  }

  async function rehumanizeSentence(index: number): Promise<void> {
    if (!current) return;
    const sentence = current.sentences[index];
    if (!sentence) return;
    const oldText = sentence.text;
    try {
      const result = await api.rehumanize({
        text: oldText || sentence.source,
        tone: toneSel.value,
        strength: strengthForLevel(currentLevel()),
        level: currentLevel(),
        replace_dashes: getToggle(dashToggle),
        straight_quotes: getToggle(quoteToggle),
      });
      if (result.text && result.text !== oldText) {
        if (!replaceSentenceText(index, result.text)) {
          toast("That sentence moved in the text. Run Humanize again.", "error");
          return;
        }
        sentence.text = result.text;
        sentence.operation = "synonym";
        sentence.operation_label = "Re-humanized";
        clearAlternatives(index);
        staleDiff = true;
        plain.value = plainOutput;
        editArea.value = plainOutput;
        setDraft(plainOutput);
        syncRight();
      }
      renderSentences(current);
      renderOutput();
    } catch (err) { toast(errorMessage(err), "error"); }
  }

  function revertSentence(index: number): void {
    if (!current) return;
    const sentence = current.sentences[index];
    if (!sentence || !sentence.source) return;
    if (!replaceSentenceText(index, sentence.source)) {
      toast("That sentence moved in the text. Run Humanize again.", "error");
      return;
    }
    sentence.text = sentence.source;
    sentence.operation = "keep";
    sentence.operation_label = "Reverted";
    sentence.validator = "reverted";
    clearAlternatives(index);
    staleDiff = true;
    plain.value = plainOutput;
    editArea.value = plainOutput;
    setDraft(plainOutput);
    syncRight();
    renderSentences(current);
    renderOutput();
  }

  async function sendSentenceFeedback(index: number, action: "accepted" | "rejected"): Promise<void> {
    if (!current) return;
    const sentence = current.sentences[index];
    if (!sentence) return;
    try {
      await api.feedback({
        action,
        version_id: current.version_id,
        sentence_idx: index,
        operation: sentence.operation ?? "keep",
        source_text: sentence.source,
        final_text: action === "rejected" ? "" : sentence.text,
        tone: toneSel.value,
        strength: strengthForLevel(currentLevel()),
      });
      toast(action === "accepted" ? "Sentence saved as an example." : "Feedback recorded.", "success");
    } catch (err) { toast(errorMessage(err), "error"); }
  }

  async function rehumanize(item: SkillReviewItem, btn: HTMLButtonElement): Promise<void> {
    setButtonLoading(btn, true, "Rewriting...");
    try {
      const result = await api.rehumanize({
        text: item.snippet,
        tone: toneSel.value,
        strength: strengthForLevel(currentLevel()),
        level: currentLevel(),
        replace_dashes: getToggle(dashToggle),
        straight_quotes: getToggle(quoteToggle),
      });
      if (!result.text || result.text === item.snippet) {
        toast("That passage is already clean.", "info");
        return;
      }
      if (!plainOutput.includes(item.snippet)) {
        toast("The passage moved. Run Humanize again.", "error");
        return;
      }
      plainOutput = plainOutput.replace(item.snippet, result.text);
      plain.value = plainOutput;
      editArea.value = plainOutput;
      if (current) {
        current.report.review = current.report.review.filter((entry) => entry !== item);
        staleDiff = true;
        renderStyle(current);
        renderOutput();
      }
      setDraft(plainOutput);
      syncRight();
      toast("Passage refreshed.", "success");
    } catch (err) { toast(errorMessage(err), "error"); }
    finally { setButtonLoading(btn, false); }
  }

  async function sendFeedback(action: "accepted" | "rejected" | "edited", finalText: string): Promise<void> {
    if (!current) { toast("Run Humanize first.", "error"); return; }
    try {
      const result = await api.feedback({
        action,
        version_id: current.version_id,
        sentence_idx: null,
        source_text: original.value,
        final_text: action === "rejected" ? "" : finalText,
        tone: toneSel.value,
        strength: strengthForLevel(currentLevel()),
      });
      if (action === "rejected") toast("Noted. No example was saved.", "success");
      else if (result.saved_example) toast("Saved as an example for later prompts.", "success");
      else toast("Feedback recorded.", "success");
      upBtn.disabled = true;
      downBtn.disabled = true;
      saveEditBtn.disabled = true;
    } catch (err) { toast(errorMessage(err), "error"); }
  }

  async function copyOutput(): Promise<void> {
    if (!plainOutput) return;
    try { await navigator.clipboard.writeText(plainOutput); toast("Copied to clipboard.", "success"); }
    catch { toast("Could not copy automatically.", "error"); }
  }
  function useAsInput(): void {
    if (!plainOutput) return;
    original.value = plainOutput;
    setDraft(plainOutput);
    syncLeft();
    notice.classList.remove("hidden");
    original.focus();
  }
  async function download(format: "txt" | "docx"): Promise<void> {
    if (!plainOutput) return;
    const title = original.value.trim().split(/\s+/).slice(0, 6).join("-") || "phrasia";
    try { await api.download(plainOutput, title, format); toast(`Downloaded .${format} file.`, "success"); }
    catch (err) { toast(errorMessage(err), "error"); }
  }

  renderStyle(null);
  renderSentences(null);
  renderOutput();
}
