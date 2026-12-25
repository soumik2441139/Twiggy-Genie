import { useEffect, useState, type FormEvent } from "react";
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Copy,
  Terminal,
  X,
} from "lucide-react";
import { ApiError, COMMERCE_API_URL } from "../api/client";
import { useAuth } from "../state/auth";
import { useWorkspace } from "../state/workspace";
import { CITIES, RECOGNIZED_ALLERGENS, type Diet } from "../types/contracts";

interface ProfileDrawerProps {
  open: boolean;
  onClose: () => void;
}

export function ProfileDrawer({ open, onClose }: ProfileDrawerProps) {
  const { profile, updateProfile, getAccessToken, refreshSession } = useAuth();
  const { refreshAuthoritativeState, invalidateLocalConfirmation } =
    useWorkspace();

  const [city, setCity] = useState(profile?.city ?? CITIES[0]);
  const [diet, setDiet] = useState<Diet>(profile?.diet ?? "veg");
  const [budget, setBudget] = useState(
    profile?.budget != null ? String(profile.budget) : "500"
  );
  const [address, setAddress] = useState(profile?.address ?? "");
  const [allergens, setAllergens] = useState<string[]>(
    profile?.allergens ?? []
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [mcpCopying, setMcpCopying] = useState<string | null>(null);
  const [mcpCopied, setMcpCopied] = useState<string | null>(null);
  const [mcpCopyError, setMcpCopyError] = useState<string | null>(null);

  useEffect(() => {
    if (!open || !profile) return;
    setCity(profile.city);
    setDiet(profile.diet);
    setBudget(profile.budget != null ? String(profile.budget) : "500");
    setAddress(profile.address ?? "");
    setAllergens(profile.allergens);
    setError(null);
    setSaved(false);
  }, [open, profile]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open || !profile) return null;

  function toggleAllergen(item: string) {
    setAllergens((prev) =>
      prev.includes(item) ? prev.filter((a) => a !== item) : [...prev, item]
    );
  }

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSaved(false);
    const parsedBudget = Number(budget);
    if (!Number.isFinite(parsedBudget) || parsedBudget < 0) {
      setError("Budget must be a non-negative INR amount.");
      return;
    }
    setSaving(true);
    try {
      await updateProfile({
        city,
        diet,
        allergens,
        budget: parsedBudget,
        address: address.trim() || null,
      });
      invalidateLocalConfirmation();
      await refreshAuthoritativeState();
      setSaved(true);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Could not update preferences."
      );
    } finally {
      setSaving(false);
    }
  }

  async function copyMcpPayload(
    kind: "claude" | "chatgpt" | "gemini" | "token"
  ) {
    setMcpCopyError(null);
    setMcpCopying(kind);
    try {
      // Refresh first so the copied JWT has a full ~15-minute validity window.
      const token = (await refreshSession()) ?? getAccessToken();
      if (!token) {
        setMcpCopyError("Session expired — please sign in again.");
        return;
      }
      const mcpUrl = `${COMMERCE_API_URL}/mcp`;
      let payload = token;
      if (kind === "claude") {
        payload = JSON.stringify(
          {
            mcpServers: {
              "twiggy-genie": {
                command: "npx",
                args: [
                  "-y",
                  "mcp-remote",
                  mcpUrl,
                  "--header",
                  `Authorization: Bearer ${token}`,
                ],
              },
            },
          },
          null,
          2
        );
      } else if (kind === "gemini") {
        payload = JSON.stringify(
          {
            mcpServers: {
              "twiggy-genie": {
                httpUrl: mcpUrl,
                headers: {
                  Authorization: `Bearer ${token}`,
                },
              },
            },
          },
          null,
          2
        );
      } else if (kind === "chatgpt") {
        payload = JSON.stringify(
          {
            name: "Twiggy Genie",
            url: mcpUrl,
            transport: "streamable-http",
            headers: {
              Authorization: `Bearer ${token}`,
            },
          },
          null,
          2
        );
      }
      await navigator.clipboard.writeText(payload);
      setMcpCopied(kind);
      window.setTimeout(() => {
        setMcpCopied((cur) => (cur === kind ? null : cur));
      }, 2500);
    } catch {
      setMcpCopyError("Could not copy to clipboard in this browser.");
    } finally {
      setMcpCopying(null);
    }
  }

  return (
    <div
      className="fixed inset-0 z-40 flex justify-end bg-[#1C1C18]/35"
      role="dialog"
      aria-modal="true"
      aria-labelledby="profile-drawer-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex h-full w-full max-w-md flex-col bg-[#FDF9F3] shadow-xl">
        <div className="flex items-center justify-between border-b border-[#DFC0B7]/80 bg-white px-5 py-4">
          <h2
            id="profile-drawer-title"
            className="font-editorial text-lg font-semibold text-[#1C1C18]"
          >
            Delivery &amp; Dietary Preferences
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close preferences"
            className="rounded-full p-2 text-[#58423B] hover:bg-[#F1EDE7]"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <form
          onSubmit={handleSave}
          className="flex-1 space-y-4 overflow-y-auto p-5"
        >
          {error && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-[14px] border border-[#BA1A1A]/30 bg-[#FFDAD6]/60 px-3.5 py-2.5 text-xs text-[#93000A]"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}
          {saved && (
            <div
              role="status"
              className="flex items-center gap-2 rounded-[14px] bg-[#B9EBC8] px-3.5 py-2.5 text-xs text-[#1E462E]"
            >
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>
                Preferences saved. Any previous checkout preview was reset.
              </span>
            </div>
          )}

          <div>
            <label
              htmlFor="pref-city"
              className="mb-1.5 block text-xs font-medium text-[#1C1C18]"
            >
              Delivery city
            </label>
            <select
              id="pref-city"
              value={city}
              onChange={(e) => setCity(e.target.value)}
              className="w-full rounded-[14px] border border-[#DFC0B7] bg-white px-3.5 py-2.5 text-sm"
            >
              {CITIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label
              htmlFor="pref-address"
              className="mb-1.5 block text-xs font-medium text-[#1C1C18]"
            >
              Delivery address
            </label>
            <input
              id="pref-address"
              type="text"
              maxLength={320}
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              placeholder="Street, area, landmark"
              className="w-full rounded-[14px] border border-[#DFC0B7] bg-white px-3.5 py-2.5 text-sm"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label
                htmlFor="pref-diet"
                className="mb-1.5 block text-xs font-medium text-[#1C1C18]"
              >
                Diet
              </label>
              <select
                id="pref-diet"
                value={diet}
                onChange={(e) => setDiet(e.target.value as Diet)}
                className="w-full rounded-[14px] border border-[#DFC0B7] bg-white px-3.5 py-2.5 text-sm"
              >
                <option value="veg">Vegetarian</option>
                <option value="jain">Jain</option>
                <option value="eggetarian">Eggetarian</option>
                <option value="nonveg">Non-Vegetarian</option>
              </select>
            </div>
            <div>
              <label
                htmlFor="pref-budget"
                className="mb-1.5 block text-xs font-medium text-[#1C1C18]"
              >
                Default budget (₹)
              </label>
              <input
                id="pref-budget"
                type="number"
                min={0}
                max={1000000}
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
                className="w-full rounded-[14px] border border-[#DFC0B7] bg-white px-3.5 py-2.5 text-sm"
              />
            </div>
          </div>

          <fieldset>
            <legend className="mb-2 text-xs font-medium text-[#1C1C18]">
              Strict allergen exclusions
            </legend>
            <div className="flex flex-wrap gap-1.5">
              {RECOGNIZED_ALLERGENS.map((item) => {
                const selected = allergens.includes(item);
                return (
                  <button
                    key={item}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => toggleAllergen(item)}
                    className={`rounded-full border px-3 py-1 text-xs capitalize transition-colors ${
                      selected
                        ? "border-[#BA1A1A] bg-[#FFDAD6] font-medium text-[#93000A]"
                        : "border-[#DFC0B7] bg-white text-[#58423B] hover:bg-[#F1EDE7]"
                    }`}
                  >
                    {item}
                  </button>
                );
              })}
            </div>
          </fieldset>

          <button
            type="submit"
            disabled={saving}
            className="min-h-[44px] w-full rounded-full bg-[#972B07] px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#B8431F] disabled:opacity-60"
          >
            {saving ? "Saving…" : "Save Preferences"}
          </button>

          <div className="space-y-3 rounded-[18px] border border-[#DFC0B7]/85 bg-white p-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5">
                <Terminal className="h-4 w-4 text-[#005685]" aria-hidden="true" />
                <h3 className="font-editorial text-sm font-semibold text-[#1C1C18]">
                  Connect External AI (MCP)
                </h3>
              </div>
              <span className="font-concierge-mono rounded-full border border-[#DFC0B7]/70 bg-[#F7F3ED] px-2 py-0.5 text-[10px] text-[#005685]">
                /mcp
              </span>
            </div>

            <p className="text-[11px] leading-relaxed text-[#58423B]">
              Copy a ready-to-paste config for Claude, ChatGPT, Gemini, or MCP
              Inspector to order from your synced account.
            </p>

            <p className="font-concierge-mono break-all rounded-[10px] border border-[#DFC0B7]/60 bg-[#F7F3ED] px-2.5 py-1.5 text-[10px] text-[#1C1C18]">
              {COMMERCE_API_URL}/mcp
            </p>

            {mcpCopyError && (
              <p className="text-[11px] text-[#93000A]">{mcpCopyError}</p>
            )}

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              <button
                type="button"
                disabled={mcpCopying !== null}
                onClick={() => void copyMcpPayload("claude")}
                className="inline-flex min-h-[38px] items-center justify-center gap-1.5 rounded-full border border-[#DFC0B7] bg-[#FDF9F3] px-3 py-1.5 text-xs font-medium text-[#1C1C18] transition-colors hover:bg-[#F1EDE7] disabled:opacity-60"
              >
                {mcpCopied === "claude" ? (
                  <Check className="h-3.5 w-3.5 text-[#3A684C]" />
                ) : (
                  <Copy className="h-3.5 w-3.5 text-[#58423B]" />
                )}
                {mcpCopied === "claude" ? "Copied" : "Claude"}
              </button>

              <button
                type="button"
                disabled={mcpCopying !== null}
                onClick={() => void copyMcpPayload("chatgpt")}
                className="inline-flex min-h-[38px] items-center justify-center gap-1.5 rounded-full border border-[#DFC0B7] bg-[#FDF9F3] px-3 py-1.5 text-xs font-medium text-[#1C1C18] transition-colors hover:bg-[#F1EDE7] disabled:opacity-60"
              >
                {mcpCopied === "chatgpt" ? (
                  <Check className="h-3.5 w-3.5 text-[#3A684C]" />
                ) : (
                  <Copy className="h-3.5 w-3.5 text-[#58423B]" />
                )}
                {mcpCopied === "chatgpt" ? "Copied" : "ChatGPT"}
              </button>

              <button
                type="button"
                disabled={mcpCopying !== null}
                onClick={() => void copyMcpPayload("gemini")}
                className="inline-flex min-h-[38px] items-center justify-center gap-1.5 rounded-full border border-[#DFC0B7] bg-[#FDF9F3] px-3 py-1.5 text-xs font-medium text-[#1C1C18] transition-colors hover:bg-[#F1EDE7] disabled:opacity-60"
              >
                {mcpCopied === "gemini" ? (
                  <Check className="h-3.5 w-3.5 text-[#3A684C]" />
                ) : (
                  <Copy className="h-3.5 w-3.5 text-[#58423B]" />
                )}
                {mcpCopied === "gemini" ? "Copied" : "Gemini"}
              </button>
            </div>

            <button
              type="button"
              disabled={mcpCopying !== null}
              onClick={() => void copyMcpPayload("token")}
              className="inline-flex min-h-[36px] w-full items-center justify-center gap-1.5 rounded-full border border-[#DFC0B7]/80 bg-white px-3 py-1.5 text-[11px] font-medium text-[#58423B] transition-colors hover:bg-[#F7F3ED] hover:text-[#1C1C18] disabled:opacity-60"
            >
              {mcpCopied === "token" ? (
                <Check className="h-3.5 w-3.5 text-[#3A684C]" />
              ) : (
                <Copy className="h-3.5 w-3.5" />
              )}
              {mcpCopied === "token"
                ? "Copied Bearer Token"
                : "Copy Bearer Token (for MCP Inspector)"}
            </button>

            <p className="text-[10px] text-[#58423B]">
              Refreshes a 15-minute session token tied to your account — do not
              share it publicly.
            </p>
          </div>
        </form>
      </div>
    </div>
  );
}
