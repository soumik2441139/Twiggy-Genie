import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { ApiError } from "../api/client";
import { commerceApi } from "../api/commerce";
import type {
  LoginRequest,
  Profile,
  ProfileUpdate,
  SessionTokens,
  SignupRequest,
} from "../types/contracts";

/**
 * Refresh token is kept in sessionStorage for same-tab reload continuity.
 * Security note: sessionStorage remains accessible to any injected JavaScript
 * (it is NOT immune to XSS). Access tokens stay strictly in memory, and all
 * credentials are cleared on logout or unrecoverable auth failure.
 */
const REFRESH_STORAGE_KEY = "twiggy_genie_refresh_token";

interface AuthContextValue {
  status: "bootstrapping" | "authenticated" | "unauthenticated";
  profile: Profile | null;
  authNotice: string | null;
  getAccessToken: () => string | null;
  refreshSession: () => Promise<string | null>;
  withFreshTokenRead: <T>(fn: (token: string) => Promise<T>) => Promise<T>;
  login: (body: LoginRequest) => Promise<void>;
  signup: (body: SignupRequest) => Promise<void>;
  logout: () => Promise<void>;
  updateProfile: (body: ProfileUpdate) => Promise<Profile>;
  clearAuthNotice: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function readStoredRefreshToken(): string | null {
  try {
    return window.sessionStorage.getItem(REFRESH_STORAGE_KEY);
  } catch {
    return null;
  }
}

function writeStoredRefreshToken(token: string | null): void {
  try {
    if (token) {
      window.sessionStorage.setItem(REFRESH_STORAGE_KEY, token);
    } else {
      window.sessionStorage.removeItem(REFRESH_STORAGE_KEY);
    }
  } catch {
    // Ignore restricted storage environments
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<
    "bootstrapping" | "authenticated" | "unauthenticated"
  >("bootstrapping");
  const [profile, setProfile] = useState<Profile | null>(null);
  const [authNotice, setAuthNotice] = useState<string | null>(null);

  // Access token stays in memory only.
  const accessTokenRef = useRef<string | null>(null);
  const accessExpiresAtRef = useRef<number>(0);
  // Single coordinated refresh promise prevents concurrent refresh-token rotation races.
  const refreshInFlightRef = useRef<Promise<string | null> | null>(null);

  const clearCredentials = useCallback((notice: string | null = null) => {
    accessTokenRef.current = null;
    accessExpiresAtRef.current = 0;
    writeStoredRefreshToken(null);
    setProfile(null);
    setStatus("unauthenticated");
    if (notice) {
      setAuthNotice(notice);
    }
  }, []);

  const applyTokens = useCallback((tokens: SessionTokens) => {
    accessTokenRef.current = tokens.access_token;
    const ttlSeconds = Math.max(60, (tokens.expires_in || 900) - 90);
    accessExpiresAtRef.current = Date.now() + ttlSeconds * 1000;
    writeStoredRefreshToken(tokens.refresh_token);
  }, []);

  const refreshSession = useCallback(async (): Promise<string | null> => {
    if (refreshInFlightRef.current) {
      return refreshInFlightRef.current;
    }
    const stored = readStoredRefreshToken();
    if (!stored) {
      clearCredentials();
      return null;
    }

    const promise = (async () => {
      try {
        const tokens = await commerceApi.refresh(stored);
        applyTokens(tokens);
        return tokens.access_token;
      } catch {
        clearCredentials("Your session expired. Please sign in again.");
        return null;
      } finally {
        refreshInFlightRef.current = null;
      }
    })();

    refreshInFlightRef.current = promise;
    return promise;
  }, [applyTokens, clearCredentials]);

  // Bootstrap existing tab session via coordinated refresh.
  useEffect(() => {
    let active = true;
    async function bootstrap() {
      const stored = readStoredRefreshToken();
      if (!stored) {
        if (active) setStatus("unauthenticated");
        return;
      }
      const token = await refreshSession();
      if (!active) return;
      if (!token) {
        setStatus("unauthenticated");
        return;
      }
      try {
        const prof = await commerceApi.getProfile(token);
        if (!active) return;
        setProfile(prof);
        setStatus("authenticated");
      } catch {
        if (active) {
          clearCredentials("Unable to restore your session. Please sign in.");
        }
      }
    }
    void bootstrap();
    return () => {
      active = false;
    };
  }, [clearCredentials, refreshSession]);

  // Proactively refresh the access token before the 15-minute window expires.
  useEffect(() => {
    if (status !== "authenticated") return;
    const timer = window.setInterval(() => {
      if (Date.now() >= accessExpiresAtRef.current) {
        void refreshSession();
      }
    }, 60_000);
    return () => window.clearInterval(timer);
  }, [status, refreshSession]);

  const getAccessToken = useCallback(() => {
    if (!accessTokenRef.current) return null;
    if (accessExpiresAtRef.current > 0 && Date.now() >= accessExpiresAtRef.current) {
      return null;
    }
    return accessTokenRef.current;
  }, []);

  // Only idempotent reads auto-retry once after coordinated token refresh.
  const withFreshTokenRead = useCallback(
    async <T,>(fn: (token: string) => Promise<T>): Promise<T> => {
      let token = getAccessToken();
      if (!token) {
        token = await refreshSession();
      }
      if (!token) {
        throw new ApiError(401, "UNAUTHORIZED", "Please sign in to continue.");
      }
      try {
        return await fn(token);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          const refreshed = await refreshSession();
          if (!refreshed) throw err;
          return fn(refreshed);
        }
        throw err;
      }
    },
    [refreshSession]
  );

  const login = useCallback(
    async (body: LoginRequest) => {
      setAuthNotice(null);
      const tokens = await commerceApi.login(body);
      applyTokens(tokens);
      const prof = await commerceApi.getProfile(tokens.access_token);
      setProfile(prof);
      setStatus("authenticated");
    },
    [applyTokens]
  );

  const signup = useCallback(
    async (body: SignupRequest) => {
      setAuthNotice(null);
      const tokens = await commerceApi.signup(body);
      applyTokens(tokens);
      const prof = await commerceApi.getProfile(tokens.access_token);
      setProfile(prof);
      setStatus("authenticated");
    },
    [applyTokens]
  );

  const logout = useCallback(async () => {
    const token = accessTokenRef.current;
    clearCredentials(null);
    if (token) {
      try {
        await commerceApi.logout(token);
      } catch {
        // Local credentials are already cleared
      }
    }
  }, [clearCredentials]);

  const updateProfile = useCallback(
    async (body: ProfileUpdate): Promise<Profile> => {
      const token = getAccessToken() ?? (await refreshSession());
      if (!token) {
        throw new ApiError(401, "UNAUTHORIZED", "Session expired. Please sign in.");
      }
      const updated = await commerceApi.updateProfile(token, body);
      setProfile(updated);
      return updated;
    },
    [refreshSession]
  );

  const clearAuthNotice = useCallback(() => setAuthNotice(null), []);

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      profile,
      authNotice,
      getAccessToken,
      refreshSession,
      withFreshTokenRead,
      login,
      signup,
      logout,
      updateProfile,
      clearAuthNotice,
    }),
    [
      status,
      profile,
      authNotice,
      getAccessToken,
      refreshSession,
      withFreshTokenRead,
      login,
      signup,
      logout,
      updateProfile,
      clearAuthNotice,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
