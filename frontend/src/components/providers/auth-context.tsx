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
  const queryClient = useQueryClient();
  const router = useRouter();

  React.useEffect(() => {
    apiClient.setOnUnauthorized(() => {
      setUser(null);
      queryClient.clear();
    });

    let active = true;
    async function restoreSession() {
      try {
        const token = await apiClient.refreshAccessToken();
        if (!token) {
          return;
        }
        const me = await api.users.me();
        if (active) {
          setUser(me);
        }
      } catch {
        if (active) {
          setUser(null);
          apiClient.setAccessToken(null);
        }
      } finally {
        if (active) {
          setIsLoading(false);
        }
      }
    }

    void restoreSession();
    return () => {
      active = false;
      apiClient.setOnUnauthorized(null);
    };
  }, [queryClient]);

  const login = React.useCallback(
    async (payload: { email: string; password: string }): Promise<User> => {
      const auth = await api.auth.login(payload);
      setUser(auth.user);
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
      return auth.user;
    },
    [],
  );

  const logout = React.useCallback(async () => {
    await api.auth.logout();
    setUser(null);
    queryClient.clear();
    router.push("/login");
  }, [queryClient, router]);

  const refreshUser = React.useCallback(async (): Promise<User | null> => {
    try {
      const me = await api.users.me();
      setUser(me);
      return me;
    } catch {
      return null;
    }
  }, []);

  const value = React.useMemo(
    () => ({
      user,
      isLoading,
      login,
      register,
      logout,
      refreshUser,
      setUser,
    }),
    [user, isLoading, login, register, logout, refreshUser],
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
