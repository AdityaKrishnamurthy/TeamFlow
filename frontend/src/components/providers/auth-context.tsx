"use client";

import * as React from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";

import { apiClient } from "@/lib/api/client";
import { api } from "@/lib/api/endpoints";
import type { User } from "@/lib/api/types";

interface AuthContextValue {
  user: User | null;
  isLoading: boolean;
  sessionError: string | null;
  retrySession: () => Promise<void>;
  login: (payload: { email: string; password: string }) => Promise<User>;
  register: (payload: { name: string; email: string; password: string }) => Promise<User>;
  logout: () => Promise<void>;
  refreshUser: () => Promise<User | null>;
  setUser: React.Dispatch<React.SetStateAction<User | null>>;
}

const AuthContext = React.createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = React.useState<User | null>(null);
  const [isLoading, setIsLoading] = React.useState(true);
  const [sessionError, setSessionError] = React.useState<string | null>(null);
  const queryClient = useQueryClient();
  const router = useRouter();
  const mountedRef = React.useRef(true);

  const runSessionRestore = React.useCallback(async () => {
    try {
      const result = await apiClient.refreshSession({ retryTransient: true });
      if (!mountedRef.current) return;

      if (result.status === "ok") {
        setUser(result.user);
        setSessionError(null);
      } else if (result.status === "unauthenticated") {
        setUser(null);
        setSessionError(null);
      } else {
        setSessionError(result.message);
      }
    } catch {
      if (mountedRef.current) {
        setSessionError(
          "Could not reach the TeamFlow server to verify your session. It may still be waking up.",
        );
      }
    } finally {
      if (mountedRef.current) {
        setIsLoading(false);
      }
    }
  }, []);

  const retrySession = React.useCallback(async () => {
    setIsLoading(true);
    setSessionError(null);
    await runSessionRestore();
  }, [runSessionRestore]);

  React.useEffect(() => {
    mountedRef.current = true;

    apiClient.setOnUnauthorized(() => {
      setUser(null);
      setSessionError(null);
      queryClient.clear();
    });

    const unsubscribe = apiClient.subscribeAuthEvents((event) => {
      if (!mountedRef.current) return;
      if (event.type === "auth:refreshed") {
        setUser(event.user);
        setSessionError(null);
      } else if (event.type === "auth:logout") {
        setUser(null);
        setSessionError(null);
        queryClient.clear();
      }
    });

    async function restoreInitialSession() {
      try {
        const result = await apiClient.refreshSession({ retryTransient: true });
        if (!mountedRef.current) return;

        if (result.status === "ok") {
          setUser(result.user);
          setSessionError(null);
        } else if (result.status === "unauthenticated") {
          setUser(null);
          setSessionError(null);
        } else {
          setSessionError(result.message);
        }
      } catch {
        if (mountedRef.current) {
          setSessionError(
            "Could not reach the TeamFlow server to verify your session. It may still be waking up.",
          );
        }
      } finally {
        if (mountedRef.current) {
          setIsLoading(false);
        }
      }
    }

    void restoreInitialSession();

    return () => {
      mountedRef.current = false;
      unsubscribe();
      apiClient.setOnUnauthorized(null);
    };
  }, [queryClient]);

  const login = React.useCallback(
    async (payload: { email: string; password: string }): Promise<User> => {
      const auth = await api.auth.login(payload);
      setUser(auth.user);
      setSessionError(null);
      return auth.user;
    },
    [],
  );

  const register = React.useCallback(
    async (payload: { name: string; email: string; password: string }): Promise<User> => {
      await api.auth.register(payload);
      const auth = await api.auth.login({
        email: payload.email,
        password: payload.password,
      });
      setUser(auth.user);
      setSessionError(null);
      return auth.user;
    },
    [],
  );

  const logout = React.useCallback(async () => {
    await api.auth.logout();
    apiClient.notifyLogout();
    setUser(null);
    setSessionError(null);
    queryClient.clear();
    router.push("/login");
  }, [queryClient, router]);

  const refreshUser = React.useCallback(async (): Promise<User | null> => {
    try {
      const me = await api.users.me();
      setUser(me);
      setSessionError(null);
      return me;
    } catch {
      return null;
    }
  }, []);

  const value = React.useMemo(
    () => ({
      user,
      isLoading,
      sessionError,
      retrySession,
      login,
      register,
      logout,
      refreshUser,
      setUser,
    }),
    [user, isLoading, sessionError, retrySession, login, register, logout, refreshUser],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = React.useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within AuthProvider");
  }
  return ctx;
}
