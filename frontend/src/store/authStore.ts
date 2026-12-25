import { create } from "zustand";

import { authApi } from "../api/auth";
import type { User } from "../types/auth";
import { queryClient } from "../main";
import { usersApi } from "../api/users";
import { browserTimezone, rememberUserTimezone } from "../utils/timezone";

/** Save the browser's timezone for accounts that never set one, so server-side
 * jobs (daily reminders, weekly reports) run at the user's local time. */
function adoptUserTimezone(user: User): void {
  rememberUserTimezone(user.timezone);
  const tz = browserTimezone();
  if ((!user.timezone || user.timezone === "UTC") && tz !== "UTC") {
    usersApi.updatePreferences({ timezone: tz }).catch(() => {});
  }
}

interface AuthState {
  user: User | null;
  isLoading: boolean;
  isAuthenticated: boolean;

  setUser: (user: User | null) => void;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, fullName?: string) => Promise<void>;
  logout: () => void;
  loadUser: () => Promise<void>;
  setTimezone: (tz: string) => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  isLoading: true,
  isAuthenticated: false,

  setUser: (user) => {
    rememberUserTimezone(user?.timezone);
    set({ user, isAuthenticated: !!user, isLoading: false });
  },

  setTimezone: (tz) => {
    rememberUserTimezone(tz);
    set((state) => (state.user ? { user: { ...state.user, timezone: tz } } : {}));
  },

  login: async (email, password) => {
    const tokens = await authApi.login({ email, password });
    localStorage.setItem("access_token", tokens.access_token);
    localStorage.setItem("refresh_token", tokens.refresh_token);
    queryClient.clear();
    const user = await authApi.getMe();
    adoptUserTimezone(user);
    set({ user, isAuthenticated: true, isLoading: false });
  },

  register: async (email, password, fullName) => {
    const tokens = await authApi.register({ email, password, full_name: fullName });
    localStorage.setItem("access_token", tokens.access_token);
    localStorage.setItem("refresh_token", tokens.refresh_token);
    queryClient.clear();
    const user = await authApi.getMe();
    adoptUserTimezone(user);
    set({ user, isAuthenticated: true, isLoading: false });
  },

  logout: () => {
    // Revoke the session server-side; previously tokens stayed valid after
    // sign-out. Fire-and-forget so sign-out is instant even if offline.
    const accessToken = localStorage.getItem("access_token");
    if (accessToken) {
      authApi.logout(accessToken, localStorage.getItem("refresh_token")).catch(() => {});
    }
    localStorage.removeItem("access_token");
    localStorage.removeItem("refresh_token");
    queryClient.clear();
    set({ user: null, isAuthenticated: false, isLoading: false });
  },

  loadUser: async () => {
    const token = localStorage.getItem("access_token");
    if (!token) {
      set({ user: null, isAuthenticated: false, isLoading: false });
      return;
    }
    try {
      const user = await authApi.getMe();
      adoptUserTimezone(user);
      set({ user, isAuthenticated: true, isLoading: false });
    } catch (err: unknown) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (status === 401) {
        localStorage.removeItem("access_token");
        localStorage.removeItem("refresh_token");
        queryClient.clear();
        set({ user: null, isAuthenticated: false, isLoading: false });
      } else {
        console.warn("loadUser non-auth error, keeping tokens:", err);
        set({ isLoading: false });
      }
    }
  },
}));
