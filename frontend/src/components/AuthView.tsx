import { useRef, useState, type FormEvent } from "react";
import {
  AlertCircle,
  ChefHat,
  ChevronDown,
  ChevronUp,
  Compass,
  ShieldCheck,
  Terminal,
  Utensils,
} from "lucide-react";
import { ApiError, COMMERCE_API_URL } from "../api/client";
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
              Connect Claude Desktop, Cursor, or MCP Inspector directly to the
              same 8 authenticated commerce tools used by Genie.
            </p>
            {showMcpInfo && (
              <div className="mt-3 space-y-2 border-t border-[#DFC0B7]/70 pt-3 text-xs text-[#58423B]">
                <p className="font-concierge-mono rounded-lg bg-white px-3 py-2 text-[11px] text-[#1C1C18] border border-[#DFC0B7]/60 break-all">
                  {COMMERCE_API_URL}/mcp
                </p>
                <p>
                  Pass <code className="font-concierge-mono">Authorization: Bearer &lt;token&gt;</code>{" "}
                  from <code className="font-concierge-mono">POST /api/auth/login</code> or{" "}
                  <code className="font-concierge-mono">POST /api/eval/token</code>.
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
