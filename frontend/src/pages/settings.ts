import { api, errorMessage } from "../api";
import type { AppSettings } from "../types";
import {
  button, card, el, fieldWrap, getToggle, groqStatusPill, input, pageHead,
  setButtonLoading, toast, toggle,
} from "../ui";

export async function renderSettings(root: HTMLElement): Promise<void> {
  root.replaceChildren(pageHead(
    "Settings",
    "Add a Groq API key for Groq rewriting. Rewriting options are in the Humanizer.",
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

  const apiCard = card("mb-4");
  apiCard.append(el("h2", "page-title text-xl", "API"));
  apiCard.append(el(
    "p",
    "mt-1 text-sm text-[var(--color-text-muted)]",
    "Optional. Add a Groq API key to use Groq rewriting. Without a key, the local ML and rule engines run on this machine.",
  ));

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
    if (label) label.textContent = "Groq: click Save API key";
  });
  groqInput.autocomplete = "off";
  const keyGrid = el("div", "mt-3 grid gap-3");
  keyGrid.append(fieldWrap(
    "Groq API key",
    groqInput,
    settings.groq_key_set
      ? "A key is saved on this machine and shown as ****. Leave it as is to keep it, type a new one to replace it, or remove it below. Env var GROQ_API_KEY overrides the saved key."
      : "No API key provided. Paste one to use Groq; without a key, everything stays on this machine. Env var GROQ_API_KEY overrides the saved key.",
  ));
  apiCard.append(keyGrid);

  const actions = el("div", "mt-4 flex flex-wrap items-center gap-2");
  const saveKeyBtn = button("Save API key", "primary", () => void saveKey());
  const removeGroqBtn = button("Remove Groq key", "ghost", () => void removeGroqKey());
  removeGroqBtn.disabled = !settings.groq_key_set;
  actions.append(saveKeyBtn, removeGroqBtn);
  void groqStatusPill().then((pill) => { statusPill = pill; actions.append(pill); });
  apiCard.append(actions);
  host.append(apiCard);

  const dataCard = card("mb-4");
  dataCard.append(el("h2", "page-title text-xl", "Local data"));
  const dataActions = el("div", "mt-3 flex flex-wrap gap-2");
  const clearHistoryBtn = button("Clear history", "secondary", () => void clearHistory());
  const clearCacheBtn = button("Clear cache", "secondary", () => void clearCache());
  dataActions.append(clearHistoryBtn, clearCacheBtn);
  dataCard.append(dataActions);
  dataCard.append(el("p", "mt-2 text-xs text-[var(--color-text-subtle)]", `Settings file: ${settings.config_path}`));
  host.append(dataCard);

  const note = el(
    "p",
    "text-xs text-[var(--color-text-subtle)]",
    "Phrasia is free for everyone with no word quota. Rewriting options live in the Humanizer. Results are a writing aid; no outcome is guaranteed.",
  );
  host.append(note);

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
      "Free for everyone, with no word quota. Add a Groq API key above to use Groq; otherwise local engines stay on this machine.",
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

  async function saveKey(): Promise<void> {
    const typedKey = groqInput.value.trim();
    const isNewKey = typedKey !== MASKED_KEY;
    if (!typedKey || !isNewKey) {
      toast("Paste a Groq API key first.", "error");
      groqInput.focus();
      return;
    }
    setButtonLoading(saveKeyBtn, true, "Saving...");
    try {
      await api.saveSettings({ groq_api_key: typedKey });
      toast("API key saved.", "success");
      void renderSettings(root);
    } catch (err) { toast(errorMessage(err), "error"); }
    finally { setButtonLoading(saveKeyBtn, false); }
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
