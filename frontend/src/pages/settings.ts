import { api, errorMessage } from "../api";
import type { AppSettings } from "../types";
import {
  button, card, el, fieldWrap, getToggle, input, pageHead, select,
  setButtonLoading, textarea, toast, toggle,
} from "../ui";

const MODE_OPTIONS = [
  { value: "basic", label: "Basic" },
  { value: "aggressive", label: "Aggressive" },
  { value: "enhanced", label: "Enhanced" },
  { value: "ninja", label: "Ninja" },
];
const TONE_OPTIONS = [
  "casual", "professional", "academic", "marketing", "storytelling",
].map((value) => ({ value, label: value[0]!.toUpperCase() + value.slice(1) }));
const MAX_ROUNDS_FOR_MODE: Record<string, number> = {
  basic: 1, aggressive: 2, enhanced: 3, ninja: 4,
};

export async function renderSettings(root: HTMLElement): Promise<void> {
  root.replaceChildren(pageHead(
    "Settings",
    "Local, provider-free humanizing. Nothing is sent anywhere.",
  ));
  const host = el("div");
  root.append(host);

  let settings: AppSettings;
  try {
    settings = await api.settings();
  } catch (err) {
    host.append(el("p", "text-sm text-[var(--color-danger)]", errorMessage(err)));
    return;
  }

  const cardEl = card("mb-4");
  cardEl.append(el("h2", "page-title text-xl", "Rewriting"));
  const grid = el("div", "mt-3 grid gap-3 sm:grid-cols-2");

  // 1. Mode
  const modeSel = select(MODE_OPTIONS);
  modeSel.value = settings.mode ?? "basic";
  grid.append(fieldWrap("Mode", modeSel, "How hard to rewrite."));

  // 2. Tone
  const toneSel = select(TONE_OPTIONS);
  toneSel.value = settings.tone ?? "casual";
  grid.append(fieldWrap("Tone", toneSel, "Register of the output."));

  // 3. Variation
  const variationSel = select([
    { value: "fixed", label: "Same result every time" },
    { value: "new", label: "New result each time" },
  ]);
  variationSel.value = settings.variation_mode ?? "fixed";
  const seedInput = input("number", "12345");
  seedInput.value = String(settings.seed ?? 12345);
  const variationWrap = fieldWrap("Variation", variationSel, "Controls how different each run is.");
  grid.append(variationWrap);
  grid.append(fieldWrap("Seed number", seedInput, "Used when Same result every time is on."));

  // 4. Target AI-signal score
  const targetInput = input("number", "1");
  targetInput.step = "0.1";
  targetInput.value = String(settings.target_score ?? 1);
  grid.append(fieldWrap(
    "Target AI-signal score",
    targetInput,
    "Stop rewriting when the local score is at or below this. Lower means more rewriting.",
  ));

  // 5. Max rounds
  const roundsInput = input("number", "1");
  roundsInput.min = "1"; roundsInput.max = "4";
  roundsInput.value = String(settings.max_rounds ?? MAX_ROUNDS_FOR_MODE[modeSel.value] ?? 1);
  grid.append(fieldWrap("Max rounds", roundsInput, "1-4. Default depends on Mode."));

  // 6. Skip extra rounds if text is already clean
  const cleanRow = el("label", "flex items-center gap-3 min-h-[42px] cursor-pointer");
  const cleanToggle = toggle(settings.skip_extra_rounds_if_clean ?? true, "Skip extra rounds if already clean");
  cleanRow.append(cleanToggle, el("span", "text-sm font-medium text-[var(--color-text)]", "Skip extra rounds if text is already clean"));
  grid.append(cleanRow);

  // 7. Keep some sentences nearly unchanged
  const keepInput = input("number", "20");
  keepInput.min = "0"; keepInput.max = "100";
  keepInput.value = String(settings.keep_unchanged_percent ?? 20);
  grid.append(fieldWrap(
    "Keep some sentences nearly unchanged",
    keepInput,
    "Percentage. Default around 20%.",
  ));

  // 8. Locked keywords
  const locked = textarea("One word or phrase per line, or comma-separated.", 4);
  locked.value = (settings.locked_keywords ?? []).join(", ");
  const lockedWrap = el("div", "sm:col-span-2");
  lockedWrap.append(fieldWrap("Locked keywords", locked, "Words/phrases that must never change."));
  grid.append(lockedWrap);

  cardEl.append(grid);

  const actions = el("div", "mt-4 flex flex-wrap gap-2");
  const saveBtn = button("Save settings", "primary", () => void save());
  const clearHistoryBtn = button("Clear history", "secondary", () => void clearHistory());
  const clearCacheBtn = button("Clear cache", "secondary", () => void clearCache());
  actions.append(saveBtn, clearHistoryBtn, clearCacheBtn);
  cardEl.append(actions);
  host.append(cardEl);

  const note = card("mb-4");
  note.append(el("h2", "text-base font-semibold text-[var(--color-text)]", "Local and deterministic"));
  note.append(el(
    "p",
    "mt-2 text-sm text-[var(--color-text-muted)]",
    "No external API, no API key, no outbound network call, no ML model. Same input + same seed = same output. Online mode uses your own server; offline mode runs locally. Results are a writing aid; third-party detectors are probabilistic and may still flag output. No guarantee of '100% human'.",
  ));
  note.append(el("p", "mt-2 text-xs text-[var(--color-text-subtle)]", `Settings file: ${settings.config_path}`));
  host.append(note);

  modeSel.addEventListener("change", () => {
    roundsInput.value = String(MAX_ROUNDS_FOR_MODE[modeSel.value] ?? 1);
  });

  async function save(): Promise<void> {
    setButtonLoading(saveBtn, true, "Saving...");
    try {
      const locked_keywords = locked.value
        .split(/[\n,]/)
        .map((part) => part.trim())
        .filter(Boolean);
      await api.saveSettings({
        mode: modeSel.value,
        tone: toneSel.value,
        variation_mode: variationSel.value,
        seed: Number(seedInput.value) || 0,
        target_score: Number(targetInput.value) || 0,
        max_rounds: Number(roundsInput.value) || 1,
        skip_extra_rounds_if_clean: getToggle(cleanToggle),
        keep_unchanged_percent: Number(keepInput.value) || 0,
        locked_keywords,
      });
      toast("Settings saved.", "success");
      void renderSettings(root);
    } catch (err) { toast(errorMessage(err), "error"); }
    finally { setButtonLoading(saveBtn, false); }
  }

  async function clearHistory(): Promise<void> {
    setButtonLoading(clearHistoryBtn, true, "Clearing...");
    try {
      await api.clearHistory();
      toast("Local history cleared.", "success");
    } catch (err) { toast(errorMessage(err), "error"); }
    finally { setButtonLoading(clearHistoryBtn, false); }
  }

  async function clearCache(): Promise<void> {
    setButtonLoading(clearCacheBtn, true, "Clearing...");
    try {
      await api.clearCache();
      toast("Cache cleared.", "success");
    } catch (err) { toast(errorMessage(err), "error"); }
    finally { setButtonLoading(clearCacheBtn, false); }
  }
}
