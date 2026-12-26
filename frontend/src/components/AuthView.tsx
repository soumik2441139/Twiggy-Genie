import { useRef, useState, type FormEvent } from "react";
import {
  AlertCircle,
  Check,
  ChefHat,
  ChevronDown,
  ChevronUp,
  Compass,
  Copy,
  KeyRound,
  ShieldCheck,
  Terminal,
  Utensils,
} from "lucide-react";
import { ApiError, COMMERCE_API_URL } from "../api/client";
import {
  buildMcpPayload,
  buildMcpUrl,
  isHttpsMcpUrl,
  type McpPayloadKind,
} from "../utils/mcp";
import { useAuth } from "../state/auth";
import {
  CITIES,
  RECOGNIZED_ALLERGENS,
  type Diet,
} from "../types/contracts";

export function AuthView() {
  const { login, signup, authNotice, clearAuthNotice } = useAuth();
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [showMcpInfo, setShowMcpInfo] = useState(false);
  const mcpSectionRef = useRef<HTMLDivElement | null>(null);

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [city, setCity] = useState<string>(CITIES[0]);
  const [diet, setDiet] = useState<Diet>("veg");
  const [budget, setBudget] = useState("500");
  const [address, setAddress] = useState("");
  const [allergens, setAllergens] = useState<string[]>([]);

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [mcpCity, setMcpCity] = useState<string>(CITIES[0]);
  const [mcpDiet, setMcpDiet] = useState<Diet>("veg");
  const [mcpToken, setMcpToken] = useState<string | null>(null);
  const [mcpGenerating, setMcpGenerating] = useState(false);
  const [mcpCopied, setMcpCopied] = useState<string | null>(null);
  const [mcpError, setMcpError] = useState<string | null>(null);

  async function generateDemoMcpToken() {
    setMcpError(null);
    setMcpGenerating(true);
    try {
      const res = await fetch(`${COMMERCE_API_URL}/api/eval/token`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          diet: mcpDiet,
          allergens: [],
          city: mcpCity,
          budget: 500,
        }),
      });
      if (!res.ok) {
        throw new Error(`Could not create test token (HTTP ${res.status}).`);
      }
      const data = (await res.json()) as { token?: string };
      if (!data.token) {
        throw new Error("Token response was empty.");
      }
      setMcpToken(data.token);
    } catch (err) {
      setMcpError(
        err instanceof Error ? err.message : "Could not generate test token."
      );
    } finally {
      setMcpGenerating(false);
    }
  }

  const mcpUrl = buildMcpUrl(COMMERCE_API_URL);
  const mcpIsHttps = isHttpsMcpUrl(mcpUrl);

  async function copyVisitorMcp(kind: McpPayloadKind) {
    setMcpError(null);
    let payload: string;
    if (kind === "url" || kind === "gemini-web") {
      payload = buildMcpPayload(kind, mcpUrl);
    } else {
      if (!mcpToken) {
        setMcpError("Generate an instant test token first.");
        return;
      }
      payload = buildMcpPayload(kind, mcpUrl, mcpToken);
    }
    try {
      await navigator.clipboard.writeText(payload);
      setMcpCopied(kind);
      window.setTimeout(() => {
        setMcpCopied((cur) => (cur === kind ? null : cur));
      }, 2500);
    } catch {
      setMcpError("Could not copy to clipboard in this browser.");
    }
  }

  function toggleAllergen(item: string) {
    setAllergens((prev) =>
      prev.includes(item) ? prev.filter((a) => a !== item) : [...prev, item]
    );
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    clearAuthNotice();
    setSubmitting(true);

    try {
      if (mode === "login") {
        await login({ email: email.trim(), password });
      } else {
        const parsedBudget = Number(budget);
        if (!Number.isFinite(parsedBudget) || parsedBudget < 0) {
          setError("Please enter a valid non-negative budget in INR.");
          setSubmitting(false);
          return;
        }
        await signup({
          email: email.trim(),
          password,
          profile: {
            city,
            diet,
            allergens,
            budget: parsedBudget,
            address: address.trim() || null,
          },
        });
      }
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Unable to reach the authentication service. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="min-h-screen bg-[#FDF9F3] text-[#1C1C18] flex flex-col">
      {/* Concept A · Editorial Top Navigation */}
      <header className="border-b border-[#DFC0B7]/70 bg-[#FDF9F3]/95 px-4 py-3.5 sm:px-6">
        <div className="mx-auto flex max-w-[1280px] items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <span className="inline-flex h-10 w-10 items-center justify-center rounded-full bg-[#972B07] text-white">
              <Utensils className="h-5 w-5" aria-hidden="true" />
            </span>
            <div>
              <p className="font-editorial text-lg font-semibold leading-tight tracking-tight text-[#1C1C18]">
                Twiggy Genie
              </p>
              <p className="text-[11px] font-medium text-[#58423B]">
                Intelligent Food Concierge
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={() => {
              const next = !showMcpInfo;
              setShowMcpInfo(next);
              if (next) {
                window.requestAnimationFrame(() => {
                  mcpSectionRef.current?.scrollIntoView({
                    behavior: "smooth",
                    block: "center",
                  });
                });
              }
            }}
            className="inline-flex min-h-[40px] items-center gap-1.5 rounded-full border border-[#DFC0B7] bg-[#F7F3ED] px-4 py-1.5 text-xs font-medium text-[#1C1C18] transition-colors hover:bg-[#F1EDE7]"
            aria-expanded={showMcpInfo}
          >
            <Terminal className="h-3.5 w-3.5 text-[#005685]" aria-hidden="true" />
            <span>Connect via MCP</span>
            {showMcpInfo ? (
              <ChevronUp className="h-3.5 w-3.5 text-[#58423B]" aria-hidden="true" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5 text-[#58423B]" aria-hidden="true" />
            )}
          </button>
        </div>
      </header>

      {/* Concept A · Editorial Split Hero + Live Auth Card */}
      <main className="mx-auto grid w-full max-w-[1280px] flex-1 grid-cols-1 gap-10 px-4 py-8 sm:px-6 lg:grid-cols-12 lg:items-start lg:py-14">
        <section className="space-y-8 lg:col-span-7">
          <div className="space-y-4">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-[#B9EBC8] px-3.5 py-1 text-xs font-medium text-[#1E462E]">
              <ChefHat className="h-3.5 w-3.5" aria-hidden="true" />
              6 Indian cities · English, Hindi &amp; Hinglish · 8 MCP tools
            </span>
            <h1 className="font-editorial text-3xl font-semibold leading-tight tracking-[-0.02em] text-[#1C1C18] sm:text-5xl sm:leading-[1.15]">
              Your personal food concierge, not another menu maze.
            </h1>
            <p className="max-w-xl text-sm leading-relaxed text-[#58423B] sm:text-base">
              Tell Genie what you are craving—spice level, delivery window, budget,
              or dietary rules. Every discovery, cart edit, and order preview runs
              through authoritative MCP tools with deterministic allergen and
              checkout safeguards.
            </p>
          </div>

          {/* Concept A · Three Concierge Pillars */}
          <div className="space-y-3">
            <h2 className="font-editorial text-lg font-semibold text-[#1C1C18]">
              Thoughtful ordering from craving to doorstep
            </h2>
            <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-3">
              <article className="rounded-[18px] border border-[#DFC0B7]/80 bg-white p-4">
                <Compass className="h-4 w-4 text-[#972B07]" aria-hidden="true" />
                <h3 className="font-editorial mt-2.5 text-sm font-semibold text-[#1C1C18]">
                  Discovers &amp; filters
                </h3>
                <p className="mt-1 text-xs leading-relaxed text-[#58423B]">
                  Matches open kitchens across 6 cities against your vegetarian,
                  Jain, allergen, spice, and budget profile.
                </p>
              </article>

              <article className="rounded-[18px] border border-[#DFC0B7]/80 bg-white p-4">
                <ShieldCheck className="h-4 w-4 text-[#3A684C]" aria-hidden="true" />
                <h3 className="font-editorial mt-2.5 text-sm font-semibold text-[#1C1C18]">
                  Validates before checkout
                </h3>
                <p className="mt-1 text-xs leading-relaxed text-[#58423B]">
                  Shows an authoritative snapshot preview and requires explicit
                  confirmation—plus a second step above ₹2,000.
                </p>
              </article>

              <article className="rounded-[18px] border border-[#DFC0B7]/80 bg-white p-4">
                <Terminal className="h-4 w-4 text-[#005685]" aria-hidden="true" />
                <h3 className="font-editorial mt-2.5 text-sm font-semibold text-[#1C1C18]">
                  Tracks inside the thread
                </h3>
                <p className="mt-1 text-xs leading-relaxed text-[#58423B]">
                  Inspect live MCP tool calls and receive backend-driven delivery
                  status updates right in your conversation.
                </p>
              </article>
            </div>
          </div>

          {/* Concept A · Bring Twiggy Genie to your own AI assistant (MCP) */}
          <div
            ref={mcpSectionRef}
            className={`rounded-[18px] border bg-[#F7F3ED] p-5 transition-colors ${
              showMcpInfo
                ? "border-[#005685]/60 ring-2 ring-[#005685]/15"
                : "border-[#DFC0B7]/80"
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-editorial text-base font-semibold text-[#1C1C18]">
                Bring Twiggy Genie to your own AI assistant
              </h2>
              <span className="font-concierge-mono rounded-full bg-white px-2.5 py-0.5 text-[11px] text-[#005685] border border-[#DFC0B7]/70">
                Streamable HTTP · /mcp
              </span>
            </div>
            <p className="mt-1.5 text-xs leading-relaxed text-[#58423B]">
              Connect Claude, ChatGPT, Gemini, or MCP Inspector directly to the
              same 8 authenticated commerce tools used by Genie.
            </p>
            {showMcpInfo && (
              <div className="mt-3 space-y-3 border-t border-[#DFC0B7]/70 pt-3 text-xs text-[#58423B]">
                {/* Step 1 · Endpoint URL with one-click copy (OAuth 2.1 for Web clients) */}
                <div className="space-y-1.5">
                  <div className="flex items-center gap-2 rounded-lg border border-[#DFC0B7]/60 bg-white px-3 py-2">
                    <span className="font-concierge-mono flex-1 break-all text-[11px] text-[#1C1C18]">
                      {mcpUrl}
                    </span>
                    <button
                      type="button"
                      onClick={() => void copyVisitorMcp("url")}
                      className="inline-flex shrink-0 items-center gap-1 rounded-full border border-[#DFC0B7] bg-[#FDF9F3] px-2.5 py-1 text-[11px] font-medium text-[#1C1C18] hover:bg-[#F1EDE7]"
                    >
                      {mcpCopied === "url" ? (
                        <Check className="h-3 w-3 text-[#3A684C]" />
                      ) : (
                        <Copy className="h-3 w-3 text-[#58423B]" />
                      )}
                      {mcpCopied === "url" ? "Copied" : "Copy HTTPS URL"}
                    </button>
                  </div>
                  <p className="text-[11px] leading-relaxed text-[#58423B]">
                    <strong className="font-medium text-[#1C1C18]">
                      Gemini Web (DevMode), Claude Web &amp; ChatGPT Web:
                    </strong>{" "}
                    paste the URL above and leave{" "}
                    <strong className="font-medium text-[#1C1C18]">
                      Client ID &amp; Client secret blank
                    </strong>{" "}
                    — OAuth 2.1 handles sign-in or Demo Guest automatically.
                  </p>
                  {!mcpIsHttps && (
                    <p className="text-[11px] text-[#972B07]">
                      Local HTTP endpoint detected — Gemini Web and other cloud
                      clients require an{" "}
                      <span className="font-concierge-mono">https://</span>{" "}
                      deployment URL.
                    </p>
                  )}
                </div>

                {/* Step 2 · Instant visitor/judge test token generator */}
                <div className="space-y-2 rounded-xl border border-[#DFC0B7]/70 bg-white p-3">
                  <p className="text-[11px] font-medium text-[#1C1C18]">
                    1-Click Quick Start (no signup required)
                  </p>
                  <div className="flex flex-wrap items-center gap-2">
                    <select
                      aria-label="Test city"
                      value={mcpCity}
                      onChange={(e) => {
                        setMcpCity(e.target.value);
                        setMcpToken(null);
                      }}
                      className="rounded-full border border-[#DFC0B7] bg-[#FDF9F3] px-3 py-1.5 text-[11px] text-[#1C1C18]"
                    >
                      {CITIES.map((c) => (
                        <option key={c} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                    <select
                      aria-label="Test diet"
                      value={mcpDiet}
                      onChange={(e) => {
                        setMcpDiet(e.target.value as Diet);
                        setMcpToken(null);
                      }}
                      className="rounded-full border border-[#DFC0B7] bg-[#FDF9F3] px-3 py-1.5 text-[11px] text-[#1C1C18]"
                    >
                      <option value="veg">Veg</option>
                      <option value="nonveg">Non-Veg</option>
                      <option value="jain">Jain</option>
                      <option value="eggetarian">Eggetarian</option>
                    </select>
                    <button
                      type="button"
                      disabled={mcpGenerating}
                      onClick={() => void generateDemoMcpToken()}
                      className="inline-flex items-center gap-1.5 rounded-full bg-[#972B07] px-3.5 py-1.5 text-[11px] font-semibold text-white transition-colors hover:bg-[#B8431F] disabled:opacity-60"
                    >
                      <KeyRound className="h-3 w-3" aria-hidden="true" />
                      {mcpGenerating
                        ? "Generating…"
                        : mcpToken
                          ? "Regenerate Test Token"
                          : "Generate Instant Test Token"}
                    </button>
                  </div>

                  {mcpError && (
                    <p className="text-[11px] text-[#93000A]">{mcpError}</p>
                  )}

                  {mcpToken && (
                    <div className="space-y-2 border-t border-[#DFC0B7]/60 pt-2.5">
                      <p className="text-[11px] font-medium text-[#1E462E]">
                        Test token ready ({mcpCity} · {mcpDiet} · ₹500 budget) —
                        copy a ready-to-paste client config:
                      </p>
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={() => void copyVisitorMcp("claude")}
                          className="inline-flex items-center gap-1.5 rounded-full border border-[#DFC0B7] bg-[#FDF9F3] px-3 py-1.5 text-[11px] font-medium text-[#1C1C18] hover:bg-[#F1EDE7]"
                        >
                          {mcpCopied === "claude" ? (
                            <Check className="h-3 w-3 text-[#3A684C]" />
                          ) : (
                            <Copy className="h-3 w-3 text-[#58423B]" />
                          )}
                          {mcpCopied === "claude"
                            ? "Copied Claude JSON"
                            : "Copy Claude JSON"}
                        </button>
                        <button
                          type="button"
                          onClick={() => void copyVisitorMcp("chatgpt")}
                          className="inline-flex items-center gap-1.5 rounded-full border border-[#DFC0B7] bg-[#FDF9F3] px-3 py-1.5 text-[11px] font-medium text-[#1C1C18] hover:bg-[#F1EDE7]"
                        >
                          {mcpCopied === "chatgpt" ? (
                            <Check className="h-3 w-3 text-[#3A684C]" />
                          ) : (
                            <Copy className="h-3 w-3 text-[#58423B]" />
                          )}
                          {mcpCopied === "chatgpt"
                            ? "Copied ChatGPT Config"
                            : "Copy ChatGPT Config"}
                        </button>
                        <button
                          type="button"
                          onClick={() => void copyVisitorMcp("gemini-web")}
                          className="inline-flex items-center gap-1.5 rounded-full border border-[#DFC0B7] bg-[#FDF9F3] px-3 py-1.5 text-[11px] font-medium text-[#1C1C18] hover:bg-[#F1EDE7]"
                        >
                          {mcpCopied === "gemini-web" ? (
                            <Check className="h-3 w-3 text-[#3A684C]" />
                          ) : (
                            <Copy className="h-3 w-3 text-[#58423B]" />
                          )}
                          {mcpCopied === "gemini-web"
                            ? "Copied Gemini Web URL"
                            : "Copy Gemini Web URL"}
                        </button>
                        <button
                          type="button"
                          onClick={() => void copyVisitorMcp("gemini-cli")}
                          className="inline-flex items-center gap-1.5 rounded-full border border-[#DFC0B7] bg-[#FDF9F3] px-3 py-1.5 text-[11px] font-medium text-[#1C1C18] hover:bg-[#F1EDE7]"
                        >
                          {mcpCopied === "gemini-cli" ? (
                            <Check className="h-3 w-3 text-[#3A684C]" />
                          ) : (
                            <Copy className="h-3 w-3 text-[#58423B]" />
                          )}
                          {mcpCopied === "gemini-cli"
                            ? "Copied Gemini CLI JSON"
                            : "Copy Gemini CLI JSON"}
                        </button>
                        <button
                          type="button"
                          onClick={() => void copyVisitorMcp("token")}
                          className="inline-flex items-center gap-1.5 rounded-full border border-[#DFC0B7] bg-white px-3 py-1.5 text-[11px] font-medium text-[#58423B] hover:bg-[#F7F3ED] hover:text-[#1C1C18]"
                        >
                          {mcpCopied === "token" ? (
                            <Check className="h-3 w-3 text-[#3A684C]" />
                          ) : (
                            <Copy className="h-3 w-3" />
                          )}
                          {mcpCopied === "token"
                            ? "Copied Bearer Token"
                            : "Copy Bearer Token"}
                        </button>
                      </div>
                    </div>
                  )}
                </div>

                <p className="text-[11px]">
                  Already have an account? Sign in and open{" "}
                  <strong className="font-medium text-[#1C1C18]">
                    Preferences
                  </strong>{" "}
                  to copy a synced config for your own cart and orders, or call{" "}
                  <code className="font-concierge-mono">POST /api/eval/token</code>{" "}
                  directly.
                </p>
                <p className="font-concierge-mono text-[11px] text-[#1C1C18]">
                  search_restaurants · get_menu · add_to_cart · view_cart ·
                  preview_order · place_order · track_order · cancel_order
                </p>
              </div>
            )}
          </div>
        </section>

        {/* Sign-in / Registration Card in Concept A Editorial Styling */}
        <section className="lg:col-span-5">
          <div className="rounded-[24px] border border-[#DFC0B7] bg-white p-6 shadow-xs sm:p-7">
            <div
              className="mb-6 grid grid-cols-2 rounded-full bg-[#F1EDE7] p-1"
              role="tablist"
              aria-label="Authentication mode"
            >
              <button
                type="button"
                role="tab"
                aria-selected={mode === "login"}
                onClick={() => {
                  setMode("login");
                  setError(null);
                }}
                className={`min-h-[40px] rounded-full text-sm font-medium transition-colors ${
                  mode === "login"
                    ? "bg-white text-[#1C1C18] shadow-xs"
                    : "text-[#58423B] hover:text-[#1C1C18]"
                }`}
              >
                Sign in
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mode === "signup"}
                onClick={() => {
                  setMode("signup");
                  setError(null);
                }}
                className={`min-h-[40px] rounded-full text-sm font-medium transition-colors ${
                  mode === "signup"
                    ? "bg-white text-[#1C1C18] shadow-xs"
                    : "text-[#58423B] hover:text-[#1C1C18]"
                }`}
              >
                Create account
              </button>
            </div>

            {(authNotice || error) && (
              <div
                role="alert"
                className="mb-4 flex items-start gap-2 rounded-xl border border-[#BA1A1A]/30 bg-[#FFDAD6]/60 px-3.5 py-2.5 text-xs text-[#93000A]"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{error || authNotice}</span>
              </div>
            )}

            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label
                  htmlFor="auth-email"
                  className="mb-1.5 block text-xs font-medium text-[#1C1C18]"
                >
                  Email
                </label>
                <input
                  id="auth-email"
                  type="email"
                  required
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@example.com"
                  className="w-full rounded-[14px] border border-[#DFC0B7] bg-[#FDF9F3] px-3.5 py-2.5 text-sm text-[#1C1C18] placeholder:text-[#58423B]/60"
                />
              </div>

              <div>
                <label
                  htmlFor="auth-password"
                  className="mb-1.5 block text-xs font-medium text-[#1C1C18]"
                >
                  Password{" "}
                  {mode === "signup" && (
                    <span className="font-normal text-[#58423B]">
                      (minimum 12 characters)
                    </span>
                  )}
                </label>
                <input
                  id="auth-password"
                  type="password"
                  required
                  minLength={12}
                  autoComplete={
                    mode === "login" ? "current-password" : "new-password"
                  }
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="At least 12 characters"
                  className="w-full rounded-[14px] border border-[#DFC0B7] bg-[#FDF9F3] px-3.5 py-2.5 text-sm text-[#1C1C18] placeholder:text-[#58423B]/60"
                />
              </div>

              {mode === "signup" && (
                <div className="space-y-4 border-t border-[#DFC0B7]/70 pt-4">
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <div>
                      <label
                        htmlFor="signup-city"
                        className="mb-1.5 block text-xs font-medium text-[#1C1C18]"
                      >
                        Delivery city
                      </label>
                      <select
                        id="signup-city"
                        value={city}
                        onChange={(e) => setCity(e.target.value)}
                        className="w-full rounded-[14px] border border-[#DFC0B7] bg-[#FDF9F3] px-3 py-2.5 text-sm text-[#1C1C18]"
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
                        htmlFor="signup-diet"
                        className="mb-1.5 block text-xs font-medium text-[#1C1C18]"
                      >
                        Dietary preference
                      </label>
                      <select
                        id="signup-diet"
                        value={diet}
                        onChange={(e) => setDiet(e.target.value as Diet)}
                        className="w-full rounded-[14px] border border-[#DFC0B7] bg-[#FDF9F3] px-3 py-2.5 text-sm text-[#1C1C18]"
                      >
                        <option value="veg">Vegetarian</option>
                        <option value="jain">Jain</option>
                        <option value="eggetarian">Eggetarian</option>
                        <option value="nonveg">Non-Vegetarian</option>
                      </select>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <div>
                      <label
                        htmlFor="signup-budget"
                        className="mb-1.5 block text-xs font-medium text-[#1C1C18]"
                      >
                        Default budget (₹ INR)
                      </label>
                      <input
                        id="signup-budget"
                        type="number"
                        min={0}
                        max={1000000}
                        step="1"
                        required
                        value={budget}
                        onChange={(e) => setBudget(e.target.value)}
                        className="w-full rounded-[14px] border border-[#DFC0B7] bg-[#FDF9F3] px-3.5 py-2.5 text-sm text-[#1C1C18]"
                      />
                    </div>
                    <div>
                      <label
                        htmlFor="signup-address"
                        className="mb-1.5 block text-xs font-medium text-[#1C1C18]"
                      >
                        Delivery address (optional)
                      </label>
                      <input
                        id="signup-address"
                        type="text"
                        maxLength={320}
                        value={address}
                        onChange={(e) => setAddress(e.target.value)}
                        placeholder="Area, landmark"
                        className="w-full rounded-[14px] border border-[#DFC0B7] bg-[#FDF9F3] px-3.5 py-2.5 text-sm text-[#1C1C18]"
                      />
                    </div>
                  </div>

                  <fieldset>
                    <legend className="mb-2 text-xs font-medium text-[#1C1C18]">
                      Allergens to strictly exclude
                    </legend>
                    <div className="flex flex-wrap gap-1.5">
                      {RECOGNIZED_ALLERGENS.map((item) => {
                        const selected = allergens.includes(item);
                        return (
                          <button
                            key={item}
                            type="button"
                            onClick={() => toggleAllergen(item)}
                            aria-pressed={selected}
                            className={`rounded-full border px-3 py-1 text-xs capitalize transition-colors ${
                              selected
                                ? "border-[#BA1A1A] bg-[#FFDAD6] font-medium text-[#93000A]"
                                : "border-[#DFC0B7] bg-[#F7F3ED] text-[#58423B] hover:bg-[#F1EDE7]"
                            }`}
                          >
                            {item}
                          </button>
                        );
                      })}
                    </div>
                  </fieldset>
                </div>
              )}

              <button
                type="submit"
                disabled={submitting}
                className="min-h-[44px] w-full rounded-full bg-[#972B07] px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#B8431F] disabled:opacity-60"
              >
                {submitting
                  ? mode === "login"
                    ? "Signing in…"
                    : "Creating account…"
                  : mode === "login"
                    ? "Enter Concierge Workspace"
                    : "Create Account & Start Ordering"}
              </button>
            </form>
          </div>
        </section>
      </main>
    </div>
  );
}
