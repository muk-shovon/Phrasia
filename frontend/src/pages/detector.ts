import { api, errorMessage } from "../api";
import type { DetectorPatternGroup, DetectorReport, StyleSignal } from "../types";
import { badge, button, card, clear, el, emptyState, loadingState, pageHead, setButtonLoading, textarea, toast, wordCount } from "../ui";

function escapeHtml(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function mergeSpans(groups: DetectorPatternGroup[]): Array<{ start: number; end: number }> {
  const spans = groups.flatMap((g) => g.matches.map((m) => ({ start: m.start, end: m.end })))
    .filter((s) => s.end > s.start)
    .sort((a, b) => a.start - b.start || a.end - b.end);
  const merged: Array<{ start: number; end: number }> = [];
  for (const s of spans) {
    const last = merged[merged.length - 1];
    if (!last || s.start > last.end) merged.push({ ...s });
    else last.end = Math.max(last.end, s.end);
  }
  return merged;
}

function percent(value: number | null, digits = 0): string {
  return value === null ? "n/a" : `${(value * 100).toFixed(digits)}%`;
}

function renderStyleSignal(signal: StyleSignal): HTMLElement {
  const box = el("div", "rounded-lg border border-[var(--color-border)] bg-[var(--color-cornsilk-600)] p-4 mb-5");
  const band = signal.uncertainty_band;
  const head = el("div", "flex flex-wrap items-center justify-between gap-2 mb-1");
  head.append(el("p", "text-base font-semibold text-[var(--color-text)]", "Style signal"));
  head.append(badge(`confidence: ${band.level}`, "neutral"));
  box.append(head);

  const value = el("p", "text-3xl font-semibold tracking-tight text-[var(--color-text)]",
    signal.p_ai === null ? "Unavailable" : percent(signal.p_ai));
  const sub = el("p", "text-sm text-[var(--color-text-muted)]",
    signal.p_ai === null
      ? "Calibration is not available for this text."
      : `likelihood of AI-like style (±${Math.round(((band.high ?? 0) - (band.low ?? 0)) / 2 * 100)})`);
  box.append(value, sub);

  if (band.low !== null && band.high !== null) {
    box.append(el("p", "mt-1 text-xs text-[var(--color-text-subtle)]",
      `90% uncertainty band: ${percent(band.low)} to ${percent(band.high)} · ${signal.aggregation}`));
  }
  box.append(el("p", "mt-2 text-xs text-[var(--color-text-subtle)]",
    `May misclassify casual or non-native writing. ${signal.note}`));
  box.append(el("p", "mt-1 text-xs text-[var(--color-text-subtle)]",
    `Model: ${signal.model_version}${signal.calibrated ? "" : " (uncalibrated)"}`));
  return box;
}

function renderSentenceSignals(signal: StyleSignal): HTMLElement | null {
  if (!signal.per_sentence.length) return null;
  const ranked = [...signal.per_sentence].sort((a, b) => b.raw_score - a.raw_score).slice(0, 6);
  const wrap = el("div", "");
  wrap.append(el("h3", "text-sm font-semibold text-[var(--color-text)] mt-6 mb-1", "Sentence-level pattern intensity"));
  wrap.append(el("p", "text-xs text-[var(--color-text-subtle)] mb-3",
    "Raw pattern intensity per sentence, not calibrated probabilities. The calibrated number above is document-level."));
  const list = el("div", "space-y-2");
  for (const item of ranked) {
    const row = el("div", "rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2");
    const top = el("div", "flex items-center justify-between gap-3");
    top.append(el("p", "text-xs text-[var(--color-text-muted)] truncate", item.text));
    top.append(el("span", "text-xs font-medium text-[var(--color-text-subtle)] shrink-0", Math.round(item.raw_score).toString()));
    row.append(top);
    const bar = el("div", "mt-1.5 h-1.5 rounded bg-[var(--color-cornsilk-600)] overflow-hidden");
    const fill = el("div", "h-full rounded bg-[#b9a98a]");
    fill.style.width = `${Math.min(100, Math.round(item.raw_score))}%`;
    bar.append(fill);
    row.append(bar);
    if (item.tells.length) {
      row.append(el("p", "mt-1 text-[11px] text-[var(--color-text-subtle)]", item.tells.join(" · ")));
    }
    list.append(row);
  }
  wrap.append(list);
  return wrap;
}

function renderHighlighted(text: string, groups: DetectorPatternGroup[]): HTMLElement {
  const box = el("div", "rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] p-4 text-sm leading-7 text-[var(--color-text)] whitespace-pre-wrap break-words");
  const spans = mergeSpans(groups);
  let i = 0;
  let html = "";
  for (const s of spans) {
    const start = Math.max(0, Math.min(text.length, s.start));
    const end = Math.max(start, Math.min(text.length, s.end));
    if (start > i) html += escapeHtml(text.slice(i, start));
    html += `<mark class="rounded px-0.5 bg-[#f5edd0] text-[var(--color-text)]">${escapeHtml(text.slice(start, end))}</mark>`;
    i = end;
  }
  if (i < text.length) html += escapeHtml(text.slice(i));
  box.innerHTML = html || escapeHtml(text);
  return box;
}

export async function renderDetector(root: HTMLElement): Promise<void> {
  root.replaceChildren(pageHead("Style Signal", "See common writing patterns highlighted in your text. This is a style signal, not proof of authorship."));

  const workspace = el("div", "workspace-grid");
  const left = card("flex flex-col min-w-0");
  const leftHead = el("div", "flex flex-wrap items-center justify-between gap-3 mb-4");
  leftHead.append(el("h2", "text-lg font-semibold text-[var(--color-text)]", "Text to inspect"));
  const count = el("span", "text-xs font-medium text-[var(--color-text-subtle)]", "0 words");
  leftHead.append(count);
  const input = textarea("Paste text to inspect for common writing patterns.", 18);
  input.classList.add("min-h-[320px]", "md:min-h-[460px]", "flex-1");
  input.addEventListener("input", () => { count.textContent = `${wordCount(input.value).toLocaleString()} words`; });
  const actions = el("div", "mt-5 flex flex-wrap gap-2");
  const analyzeBtn = button("Read style signals", "primary", () => void run());
  const clearBtn = button("Clear", "ghost", () => { input.value = ""; count.textContent = "0 words"; showEmpty(); }, { size: "sm" });
  actions.append(analyzeBtn, clearBtn);
  left.append(leftHead, input, actions);
  workspace.append(left);

  const right = card("flex flex-col min-w-0");
  right.append(el("h2", "text-lg font-semibold text-[var(--color-text)] mb-4", "Style analysis"));
  const resultHost = el("div", "flex-1");
  right.append(resultHost);
  workspace.append(right);
  root.append(workspace);

  function showEmpty(): void {
    clear(resultHost);
    resultHost.append(emptyState("No analysis yet", "Paste text on the left to see pattern highlights. This is a local style signal, not proof of authorship.", "?"));
  }
  function showLoading(): void { clear(resultHost); resultHost.append(loadingState("Analyzing writing patterns locally...")); }
  function showError(msg: string): void {
    clear(resultHost);
    const box = el("div", "rounded-lg border border-[rgba(122,59,46,0.2)] bg-[var(--color-danger-bg)] p-4");
    box.append(el("p", "font-semibold text-[var(--color-danger)]", "Analysis failed"));
    box.append(el("p", "mt-1 text-sm text-[var(--color-danger)]", msg));
    resultHost.append(box);
  }

  function renderReport(text: string, r: DetectorReport): void {
    clear(resultHost);
    resultHost.append(renderStyleSignal(r.style_signal));
    const sentenceSignals = renderSentenceSignals(r.style_signal);
    if (sentenceSignals) resultHost.append(sentenceSignals);

    resultHost.append(el("h3", "text-sm font-semibold text-[var(--color-text)] mt-6 mb-3", "Highlighted text"));
    resultHost.append(renderHighlighted(text, r.patterns));

    resultHost.append(el("h3", "text-sm font-semibold text-[var(--color-text)] mt-6 mb-3", `Patterns found (${r.total_matches} match${r.total_matches === 1 ? "" : "es"})`));
    if (!r.patterns.length) {
      resultHost.append(el("p", "text-sm text-[var(--color-text-muted)]", "No common pattern matches were found in this text."));
    } else {
      const list = el("div", "space-y-3");
      for (const p of r.patterns) {
        const item = el("div", "rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] p-4");
        const row = el("div", "flex flex-wrap items-center justify-between gap-2 mb-1.5");
        row.append(el("p", "text-sm font-semibold text-[var(--color-text)]", p.name));
        row.append(badge(`${p.count} match${p.count === 1 ? "" : "es"}`, p.weight === "strong" ? "warn" : "neutral"));
        item.append(row);
        item.append(el("p", "text-sm text-[var(--color-text-muted)] leading-6", p.hint));
        list.append(item);
      }
      resultHost.append(list);
    }

    const disclaimer = el("div", "mt-5 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-4 py-3");
    disclaimer.append(el("p", "text-xs leading-5 text-[var(--color-text-subtle)]", r.disclaimer));
    resultHost.append(disclaimer);
  }

  async function run(): Promise<void> {
    const text = input.value.trim();
    if (!text) { toast("Paste text to analyze first.", "error"); input.focus(); return; }
    setButtonLoading(analyzeBtn, true, "Analyzing...");
    showLoading();
    try { renderReport(text, await api.detect(text)); }
    catch (err) { const msg = errorMessage(err); showError(msg); toast(msg, "error"); }
    finally { setButtonLoading(analyzeBtn, false); analyzeBtn.textContent = "Read style signals"; }
  }

  showEmpty();
}
