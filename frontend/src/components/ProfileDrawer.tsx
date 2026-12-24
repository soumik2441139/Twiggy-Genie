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
      className="fixed inset-0 z-40 flex justify-end bg-[#1C1C18]/35"
      role="dialog"
      aria-modal="true"
      aria-labelledby="profile-drawer-title"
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
        </form>
      </div>
    </div>
  );
}
