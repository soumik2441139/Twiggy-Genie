import { useState, type FormEvent } from "react";
import {
  AlertCircle,
  ChefHat,
  ChevronDown,
  ChevronUp,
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
    <div className="min-h-screen bg-[#FAF8F5] text-[#1C1917] flex flex-col">
      <header className="border-b border-[#E7E2DB] bg-white/90 px-4 py-3 sm:px-6">
        <div className="mx-auto flex max-w-5xl items-center justify-between">
          <div className="flex items-center gap-2.5">
            <span className="inline-flex h-9 w-9 items-center justify-center rounded-xl bg-[#EA580C] text-white">
              <Utensils className="h-5 w-5" aria-hidden="true" />
            </span>
            <div>
              <p className="text-base font-semibold leading-tight tracking-tight">
                Twiggy Genie
              </p>
              <p className="text-xs text-[#57534E]">
                AI Food Ordering over MCP
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setShowMcpInfo((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#E7E2DB] bg-[#FAF8F5] px-3 py-1.5 text-xs font-medium text-[#1C1917] hover:bg-[#F3EFE9]"
            aria-expanded={showMcpInfo}
          >
            <Terminal className="h-3.5 w-3.5 text-[#EA580C]" aria-hidden="true" />
            MCP Integration
            {showMcpInfo ? (
              <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
            )}
          </button>
        </div>
      </header>

      <main className="mx-auto grid w-full max-w-5xl flex-1 grid-cols-1 gap-8 px-4 py-8 sm:px-6 lg:grid-cols-12 lg:items-start lg:py-12">
        <section className="space-y-6 lg:col-span-6">
          <div className="space-y-3">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-[#E7E2DB] bg-white px-3 py-1 text-xs font-medium text-[#57534E]">
              <ChefHat className="h-3.5 w-3.5 text-[#EA580C]" aria-hidden="true" />
              6 Indian cities · 8 official MCP tools
            </span>
            <h1 className="text-3xl font-semibold tracking-tight text-[#1C1917] sm:text-4xl">
              Order food naturally in English, Hindi, or Hinglish.
            </h1>
            <p className="text-sm leading-relaxed text-[#57534E] sm:text-base">
              Tell Genie your cravings, spice level, delivery time, and budget.
              Every search, cart change, and checkout runs through authoritative
              MCP tools with deterministic dietary, allergen, and confirmation
              guardrails.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="rounded-xl border border-[#E7E2DB] bg-white p-4">
              <div className="flex items-center gap-2 text-sm font-medium text-[#1C1917]">
                <ShieldCheck className="h-4 w-4 text-[#15803D]" aria-hidden="true" />
                Deterministic Safety
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-[#57534E]">
                Allergens, vegetarian/Jain rules, and budgets are enforced in
                backend code—not just prompts—with two-stage confirmation above
                ₹2,000.
              </p>
            </div>
            <div className="rounded-xl border border-[#E7E2DB] bg-white p-4">
              <div className="flex items-center gap-2 text-sm font-medium text-[#1C1917]">
                <Terminal className="h-4 w-4 text-[#EA580C]" aria-hidden="true" />
                Visible MCP Execution
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-[#57534E]">
                Inspect real tool calls, live cart synchronization, and
                backend-driven order status updates directly inside the chat.
              </p>
            </div>
          </div>

          {showMcpInfo && (
            <div className="rounded-xl border border-[#E7E2DB] bg-white p-4 text-xs text-[#57534E] space-y-2">
              <p className="font-semibold text-[#1C1917]">
                External MCP Client Endpoint (Streamable HTTP)
              </p>
              <p className="font-mono text-[11px] bg-[#F3EFE9] rounded-md px-2.5 py-1.5 text-[#1C1917] break-all">
                {COMMERCE_API_URL}/mcp
              </p>
              <p>
                Authenticate with <code className="font-mono">Authorization: Bearer &lt;token&gt;</code>{" "}
                from <code className="font-mono">POST /api/auth/login</code> or{" "}
                <code className="font-mono">POST /api/eval/token</code>.
              </p>
              <p className="text-[11px]">
                Tools: <span className="font-mono">search_restaurants</span>,{" "}
                <span className="font-mono">get_menu</span>,{" "}
                <span className="font-mono">add_to_cart</span>,{" "}
                <span className="font-mono">view_cart</span>,{" "}
                <span className="font-mono">preview_order</span>,{" "}
                <span className="font-mono">place_order</span>,{" "}
                <span className="font-mono">track_order</span>,{" "}
                <span className="font-mono">cancel_order</span>.
              </p>
            </div>
          )}
        </section>

        <section className="lg:col-span-6">
          <div className="rounded-2xl border border-[#E7E2DB] bg-white p-5 shadow-xs sm:p-6">
            <div
              className="mb-5 grid grid-cols-2 rounded-xl bg-[#F3EFE9] p-1"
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
                className={`rounded-lg py-2 text-sm font-medium transition-colors ${
                  mode === "login"
                    ? "bg-white text-[#1C1917] shadow-xs"
                    : "text-[#57534E] hover:text-[#1C1917]"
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
                className={`rounded-lg py-2 text-sm font-medium transition-colors ${
                  mode === "signup"
                    ? "bg-white text-[#1C1917] shadow-xs"
                    : "text-[#57534E] hover:text-[#1C1917]"
                }`}
              >
                Create account
              </button>
            </div>

            {(authNotice || error) && (
              <div
                role="alert"
                className="mb-4 flex items-start gap-2 rounded-xl border border-[#B91C1C]/30 bg-red-50 px-3.5 py-2.5 text-xs text-[#B91C1C]"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{error || authNotice}</span>
              </div>
            )}

            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label
                  htmlFor="auth-email"
                  className="mb-1 block text-xs font-medium text-[#1C1917]"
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
                  className="w-full rounded-xl border border-[#E7E2DB] bg-[#FAF8F5] px-3.5 py-2.5 text-sm text-[#1C1917] placeholder:text-[#57534E]/60"
                />
              </div>

              <div>
                <label
                  htmlFor="auth-password"
                  className="mb-1 block text-xs font-medium text-[#1C1917]"
                >
                  Password{" "}
                  {mode === "signup" && (
                    <span className="font-normal text-[#57534E]">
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
                  className="w-full rounded-xl border border-[#E7E2DB] bg-[#FAF8F5] px-3.5 py-2.5 text-sm text-[#1C1917] placeholder:text-[#57534E]/60"
                />
              </div>

              {mode === "signup" && (
                <div className="space-y-4 border-t border-[#E7E2DB] pt-4">
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <div>
                      <label
                        htmlFor="signup-city"
                        className="mb-1 block text-xs font-medium text-[#1C1917]"
                      >
                        Delivery city
                      </label>
                      <select
                        id="signup-city"
                        value={city}
                        onChange={(e) => setCity(e.target.value)}
                        className="w-full rounded-xl border border-[#E7E2DB] bg-[#FAF8F5] px-3 py-2.5 text-sm text-[#1C1917]"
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
                        className="mb-1 block text-xs font-medium text-[#1C1917]"
                      >
                        Dietary preference
                      </label>
                      <select
                        id="signup-diet"
                        value={diet}
                        onChange={(e) => setDiet(e.target.value as Diet)}
                        className="w-full rounded-xl border border-[#E7E2DB] bg-[#FAF8F5] px-3 py-2.5 text-sm text-[#1C1917]"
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
                        className="mb-1 block text-xs font-medium text-[#1C1917]"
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
                        className="w-full rounded-xl border border-[#E7E2DB] bg-[#FAF8F5] px-3.5 py-2.5 text-sm text-[#1C1917]"
                      />
                    </div>
                    <div>
                      <label
                        htmlFor="signup-address"
                        className="mb-1 block text-xs font-medium text-[#1C1917]"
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
                        className="w-full rounded-xl border border-[#E7E2DB] bg-[#FAF8F5] px-3.5 py-2.5 text-sm text-[#1C1917]"
                      />
                    </div>
                  </div>

                  <fieldset>
                    <legend className="mb-1.5 text-xs font-medium text-[#1C1917]">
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
                            className={`rounded-full border px-2.5 py-1 text-xs capitalize transition-colors ${
                              selected
                                ? "border-[#B91C1C] bg-red-50 font-medium text-[#B91C1C]"
                                : "border-[#E7E2DB] bg-[#FAF8F5] text-[#57534E] hover:bg-[#F3EFE9]"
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
                className="w-full rounded-xl bg-[#EA580C] px-4 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#C2410C] disabled:opacity-60"
              >
                {submitting
                  ? mode === "login"
                    ? "Signing in…"
                    : "Creating account…"
                  : mode === "login"
                    ? "Sign in to Genie"
                    : "Create account & start ordering"}
              </button>
            </form>
          </div>
        </section>
      </main>
    </div>
  );
}
