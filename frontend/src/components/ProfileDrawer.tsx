import { useEffect, useState, type FormEvent } from "react";
import { AlertCircle, CheckCircle2, X } from "lucide-react";
import { ApiError } from "../api/client";
import { useAuth } from "../state/auth";
import { useWorkspace } from "../state/workspace";
import { CITIES, RECOGNIZED_ALLERGENS, type Diet } from "../types/contracts";

interface ProfileDrawerProps {
  open: boolean;
  onClose: () => void;
}

export function ProfileDrawer({ open, onClose }: ProfileDrawerProps) {
  const { profile, updateProfile } = useAuth();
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

  return (
    <div
      className="fixed inset-0 z-40 flex justify-end bg-black/30"
      role="dialog"
      aria-modal="true"
      aria-labelledby="profile-drawer-title"
    >
      <div className="flex h-full w-full max-w-md flex-col bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-[#E7E2DB] px-5 py-4">
          <h2
            id="profile-drawer-title"
            className="text-base font-semibold text-[#1C1917]"
          >
            Delivery &amp; Dietary Preferences
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close preferences"
            className="rounded-lg p-1.5 text-[#57534E] hover:bg-[#F3EFE9]"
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
              className="flex items-start gap-2 rounded-xl border border-[#B91C1C]/30 bg-red-50 px-3 py-2 text-xs text-[#B91C1C]"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}
          {saved && (
            <div
              role="status"
              className="flex items-center gap-2 rounded-xl border border-[#15803D]/30 bg-green-50 px-3 py-2 text-xs text-[#15803D]"
            >
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>Preferences saved. Any previous checkout preview was reset.</span>
            </div>
          )}

          <div>
            <label
              htmlFor="pref-city"
              className="mb-1 block text-xs font-medium text-[#1C1917]"
            >
              Delivery city
            </label>
            <select
              id="pref-city"
              value={city}
              onChange={(e) => setCity(e.target.value)}
              className="w-full rounded-xl border border-[#E7E2DB] bg-[#FAF8F5] px-3 py-2.5 text-sm"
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
              className="mb-1 block text-xs font-medium text-[#1C1917]"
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
              className="w-full rounded-xl border border-[#E7E2DB] bg-[#FAF8F5] px-3.5 py-2.5 text-sm"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label
                htmlFor="pref-diet"
                className="mb-1 block text-xs font-medium text-[#1C1917]"
              >
                Diet
              </label>
              <select
                id="pref-diet"
                value={diet}
                onChange={(e) => setDiet(e.target.value as Diet)}
                className="w-full rounded-xl border border-[#E7E2DB] bg-[#FAF8F5] px-3 py-2.5 text-sm"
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
                className="mb-1 block text-xs font-medium text-[#1C1917]"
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
                className="w-full rounded-xl border border-[#E7E2DB] bg-[#FAF8F5] px-3.5 py-2.5 text-sm"
              />
            </div>
          </div>

          <fieldset>
            <legend className="mb-1.5 text-xs font-medium text-[#1C1917]">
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
                    className={`rounded-full border px-2.5 py-1 text-xs capitalize ${
                      selected
                        ? "border-[#B91C1C] bg-red-50 font-medium text-[#B91C1C]"
                        : "border-[#E7E2DB] bg-[#FAF8F5] text-[#57534E]"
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
            className="w-full rounded-xl bg-[#EA580C] px-4 py-2.5 text-sm font-semibold text-white hover:bg-[#C2410C] disabled:opacity-60"
          >
            {saving ? "Saving…" : "Save preferences"}
          </button>
        </form>
      </div>
    </div>
  );
}
