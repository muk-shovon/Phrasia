import { api, errorMessage } from "../api";
import type { AppSettings } from "../types";
import {
  button, card, el, fieldWrap, getToggle, groqStatusPill, input, offlineStatusPill, pageHead, select,
  setButtonLoading, textarea, toast, toggle,
} from "../ui";

const MODE_OPTIONS = [
  { value: "basic", label: "Basic" },
  { value: "aggressive", label: "Aggressive" },
  { value: "enhanced", label: "Enhanced" },
  { value: "ninja", label: "Deep" },
];
const TONE_OPTIONS = [
  "neutral", "formal", "conversational", "friendly", "concise", "direct", "warm",
].map((value) => ({ value, label: value[0]!.toUpperCase() + value.slice(1) }));
const PURPOSE_LABELS: Record<string, string> = {
  readme: "README", design_doc: "Design document", code_comment: "Code comment", slack: "Slack/message",
};
const PURPOSE_OPTIONS = [
  "general", "academic", "blog", "business", "email", "technical", "personal", "storytelling", "marketing",
  "readme", "design_doc", "code_comment", "slack",
].map((value) => ({ value, label: PURPOSE_LABELS[value] ?? value[0]!.toUpperCase() + value.slice(1) }));
const ENGINE_OPTIONS = [
  { value: "auto", label: "Auto (Groq key, else offline ML, else rule)" },
  { value: "api", label: "Groq API" },
  { value: "offline", label: "Offline ML (local model)" },
  { value: "rule", label: "Built-in rule engine" },
];

function registerForTone(tone: string | undefined): string {
  const value = (tone ?? "").trim().toLowerCase();
  if (TONE_OPTIONS.some((option) => option.value === value)) return value;
  const legacy: Record<string, string> = {
    casual: "conversational",
    professional: "formal",
    academic: "formal",
    marketing: "direct",
    storytelling: "warm",
  };
  return legacy[value] ?? "neutral";
}
const MAX_ROUNDS_FOR_MODE: Record<string, number> = {
  basic: 1, aggressive: 2, enhanced: 3, ninja: 4,
};

export async function renderSettings(root: HTMLElement): Promise<void> {
  root.replaceChildren(pageHead(
    "Settings",
    "Local settings. Optional Groq rewriting when a key is set; otherwise everything stays on this machine.",
  ));
  const host = el("div");
  root.append(host);

  const accountCard = card("mb-4");
  accountCard.append(el("h2", "page-title text-xl", "Account"));
  host.append(accountCard);

  let settings: AppSettings;
  try {
    settings = await api.settings();
  } catch (err) {
    host.append(el("p", "text-sm text-[var(--color-danger)]", errorMessage(err)));
    // Hosted deployments require sign-in before settings load; the account
    // card below carries the login/register forms.
    void renderAccount();
    return;
  }
  void renderAccount();

  const cardEl = card("mb-4");
  cardEl.append(el("h2", "page-title text-xl", "Rewriting"));
  const grid = el("div", "mt-3 grid gap-3 sm:grid-cols-2");

  // 1. Mode
  const modeSel = select(MODE_OPTIONS);
  modeSel.value = settings.mode ?? "basic";
  grid.append(fieldWrap("Mode", modeSel, "How hard to rewrite."));

  // 2. Tone / register
  const toneSel = select(TONE_OPTIONS);
  toneSel.value = registerForTone(settings.tone);
  grid.append(fieldWrap("Tone / register", toneSel, "Register of the output."));

  // 2b. Purpose
  const purposeSel = select(PURPOSE_OPTIONS);
  purposeSel.value = PURPOSE_OPTIONS.some((o) => o.value === settings.purpose)
    ? (settings.purpose as string)
    : "general";
  grid.append(fieldWrap("Purpose", purposeSel, "Kind of text; guides register only, never facts."));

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

  // 4. (No target-score control: the stored target_score key stays loadable
  // for old settings files, but the production rewrite does not use it as a
  // stopping threshold, so presenting one would be misleading.)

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

  // 8. Groq API key (write-only; stored only in the local settings file)
  const MASKED_KEY = "****";
  let statusPill: HTMLElement | null = null;
  const groqInput = input("password", settings.groq_key_set ? "Saved key — type to replace" : "No API key provided");
  if (settings.groq_key_set) {
    groqInput.type = "text";
    groqInput.value = MASKED_KEY;
  }
  groqInput.addEventListener("focus", () => {
    // Show the mask, but clear it as soon as the user wants to type a new key.
    if (groqInput.value === MASKED_KEY) {
      groqInput.value = "";
      groqInput.type = "password";
    }
  });
  groqInput.addEventListener("blur", () => {
    if (!groqInput.value.trim() && settings.groq_key_set) {
      groqInput.value = MASKED_KEY;
      groqInput.type = "text";
    }
  });
  groqInput.addEventListener("input", () => {
    if (!statusPill || !groqInput.value.trim() || groqInput.value === MASKED_KEY) return;
    const dot = statusPill.children[0] as HTMLElement | undefined;
    const label = statusPill.children[1] as HTMLElement | undefined;
    if (dot) dot.className = "inline-block h-2.5 w-2.5 rounded-full bg-neutral-400";
    if (label) label.textContent = "Groq: click Save settings";
  });
  groqInput.autocomplete = "off";
  grid.append(fieldWrap(
    "Groq API key",
    groqInput,
    settings.groq_key_set
      ? "A key is saved on this machine and shown as ****. Leave it as is to keep it, clear the field and type a new one to replace it, or Remove it below. Env var GROQ_API_KEY overrides the saved key."
      : "No API key provided. Paste one to use Groq; without a key, everything stays on this machine. Env var GROQ_API_KEY overrides the saved key.",
  ));

  // 8b. Engine selector and offline ML endpoint (Ollama / LM Studio / llama.cpp)
  const engineSel = select(ENGINE_OPTIONS);
  engineSel.value = settings.engine_mode ?? "auto";
  grid.append(fieldWrap(
    "Engine",
    engineSel,
    "Auto uses Groq when an API key is set, otherwise offline ML when enabled, otherwise the local rule engine.",
  ));
  const offlineRow = el("label", "flex items-center gap-3 min-h-[42px] cursor-pointer");
  const offlineToggle = toggle(settings.offline_ml_enabled ?? false, "Enable offline ML");
  offlineRow.append(offlineToggle, el("span", "text-sm font-medium text-[var(--color-text)]", "Enable offline ML"));
  grid.append(fieldWrap(
    "Offline ML",
    offlineRow,
    "Turns on a local OpenAI-compatible model server. Nothing is sent to a cloud provider.",
  ));
  const offlineUrlInput = input("url", "http://127.0.0.1:11434/v1");
  offlineUrlInput.value = settings.offline_ml_url ?? "http://127.0.0.1:11434/v1";
  grid.append(fieldWrap(
    "Offline ML URL",
    offlineUrlInput,
    "Local/private address only, for example http://127.0.0.1:11434/v1 (Ollama) or http://127.0.0.1:1234/v1 (LM Studio).",
  ));
  const offlineModelInput = input("text", "qwen2.5:3b");
  offlineModelInput.value = settings.offline_ml_model ?? "qwen2.5:3b";
  grid.append(fieldWrap(
    "Offline ML model",
    offlineModelInput,
    "Model name as installed in your local runtime, for example qwen2.5:3b.",
  ));

  // 9. Locked keywords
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
  const removeGroqBtn = button("Remove Groq key", "ghost", () => void removeGroqKey());
  removeGroqBtn.disabled = !settings.groq_key_set;
  actions.append(saveBtn, clearHistoryBtn, clearCacheBtn, removeGroqBtn);
  void groqStatusPill().then((pill) => { statusPill = pill; actions.append(pill); });
  void offlineStatusPill().then((pill) => actions.append(pill));
  cardEl.append(actions);
  host.append(cardEl);

  const note = card("mb-4");
  note.append(el("h2", "text-base font-semibold text-[var(--color-text)]", "How rewriting works"));
  note.append(el(
    "p",
    "mt-2 text-sm text-[var(--color-text-muted)]",
    "Phrasia is free for everyone with no word quota. Engine options: Auto (Groq when an API key is set, otherwise offline ML when enabled, otherwise the built-in rule engine), Groq API, Offline ML (your own local Ollama/LM Studio/llama.cpp endpoint; nothing is sent to a cloud provider), or the built-in rule engine. Every AI candidate is checked locally before acceptance. Results are a writing aid; third-party detectors are probabilistic and may still flag output. No outcome is guaranteed.",
  ));
  note.append(el("p", "mt-2 text-xs text-[var(--color-text-subtle)]", `Settings file: ${settings.config_path}`));
  host.append(note);

  modeSel.addEventListener("change", () => {
    roundsInput.value = String(MAX_ROUNDS_FOR_MODE[modeSel.value] ?? 1);
  });

  async function renderAccount(): Promise<void> {
    const body = el("div", "mt-3 space-y-3");
    accountCard.append(body);
    let me;
    try {
      me = await api.authMe();
    } catch {
      const emailInput = input("email", "Email");
      const passwordInput = input("password", "Password");
      passwordInput.autocomplete = "current-password";
      const grid = el("div", "grid gap-3 sm:grid-cols-2");
      grid.append(fieldWrap("Email", emailInput), fieldWrap("Password", passwordInput));
      body.append(
        el("p", "text-sm text-[var(--color-text-muted)]",
          "Sign in to sync your documents, plan and usage to your account. Local mode needs no account."),
        grid,
      );
      const actions = el("div", "flex flex-wrap gap-2");
      const loginBtn = button("Sign in", "primary", () => void submitAuth(false));
      const registerBtn = button("Create account", "secondary", () => void submitAuth(true));
      const oidcBtn = button("Continue with provider", "ghost", () => {
        window.location.assign("/api/auth/oidc/authorize");
      });
      actions.append(loginBtn, registerBtn, oidcBtn);
      body.append(actions);
      async function submitAuth(register: boolean): Promise<void> {
        try {
          if (register) {
            await api.register({ email: emailInput.value.trim(), password: passwordInput.value });
          } else {
            await api.login({ email: emailInput.value.trim(), password: passwordInput.value });
          }
          toast(register ? "Account created." : "Signed in.", "success");
          void renderSettings(root);
        } catch (err) { toast(errorMessage(err), "error"); }
      }
      return;
    }

    const user = me.user;
    body.append(el(
      "p", "text-sm text-[var(--color-text)]",
      `${user.email ?? user.provider + " account"} · ${user.provider} · plan ${me.subscription.plan} (${me.subscription.status})`,
    ));
    body.append(el(
      "p", "text-sm text-[var(--color-text-muted)]",
      "Free for everyone, with no word quota. Optional Groq or offline ML rewriting can be switched on below.",
    ));
    try {
      const sub = await api.subscription();
      body.append(el(
        "p", "text-xs text-[var(--color-text-muted)]",
        `Words today: ${sub.usage.used_day.toLocaleString()}. This month: ${sub.usage.used_month.toLocaleString()}.`,
      ));
    } catch {
      // Usage details are best-effort on this card.
    }

    const consentRow = el("label", "flex items-center gap-3 min-h-[42px] cursor-pointer");
    const consentToggle = toggle(user.training_consent, "Allow my accepted edits to be saved as examples");
    consentToggle.addEventListener("change", () => {
      void api.setTrainingConsent(getToggle(consentToggle))
        .then(() => toast("Training consent updated.", "success"))
        .catch((err) => toast(errorMessage(err), "error"));
    });
    consentRow.append(
      consentToggle,
      el("span", "text-sm font-medium text-[var(--color-text)]",
        "Allow my accepted edits to be saved as examples (off by default; your text is never used for training without this)"),
    );
    body.append(consentRow);

    const deleteRow = el("div", "flex flex-wrap gap-2 items-center");
    const deletePassword = input("password", "Password to confirm deletion");
    deletePassword.autocomplete = "current-password";
    deleteRow.append(
      fieldWrap("Delete account", deletePassword),
      button("Delete my data", "ghost", async () => {
        if (!window.confirm("Delete your account and all of your Phrasia data? This cannot be undone.")) return;
        try {
          await api.deleteAccount({ confirm: true, password: deletePassword.value || undefined });
          toast("Your data has been deleted.", "success");
          void renderSettings(root);
        } catch (err) { toast(errorMessage(err), "error"); }
      }),
      button("Sign out", "secondary", async () => {
        try { await api.logout(); } catch { /* cookie may already be gone */ }
        void renderSettings(root);
      }),
    );
    body.append(deleteRow);
  }

  async function save(): Promise<void> {
    setButtonLoading(saveBtn, true, "Saving...");
    try {
      const locked_keywords = locked.value
        .split(/[\n,]/)
        .map((part) => part.trim())
        .filter(Boolean);
      const patch: Record<string, unknown> = {
        mode: modeSel.value,
        tone: toneSel.value,
        purpose: purposeSel.value,
        variation_mode: variationSel.value,
        seed: Number(seedInput.value) || 0,
        max_rounds: Number(roundsInput.value) || 1,
        skip_extra_rounds_if_clean: getToggle(cleanToggle),
        keep_unchanged_percent: Number(keepInput.value) || 0,
        locked_keywords,
        engine_mode: engineSel.value,
        offline_ml_enabled: getToggle(offlineToggle),
        offline_ml_url: offlineUrlInput.value.trim(),
        offline_ml_model: offlineModelInput.value.trim(),
      };
      const typedKey = groqInput.value.trim();
      if (typedKey && typedKey !== MASKED_KEY) patch.groq_api_key = typedKey;
      await api.saveSettings(patch);
      toast("Settings saved.", "success");
      void renderSettings(root);
    } catch (err) { toast(errorMessage(err), "error"); }
    finally { setButtonLoading(saveBtn, false); }
  }

  async function removeGroqKey(): Promise<void> {
    setButtonLoading(removeGroqBtn, true, "Removing...");
    try {
      await api.saveSettings({ groq_api_key: "" });
      toast("Groq key removed from this machine.", "success");
      void renderSettings(root);
    } catch (err) { toast(errorMessage(err), "error"); }
    finally { setButtonLoading(removeGroqBtn, false); }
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
