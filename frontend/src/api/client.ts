import axios, {
  AxiosError,
  type AxiosInstance,
  type InternalAxiosRequestConfig,
} from "axios";

import type { ErrorResponse } from "../types/common";
import { currentTimezone } from "../utils/timezone";

const BASE_URL = import.meta.env.VITE_API_BASE_URL || "/api/v1";

const client: AxiosInstance = axios.create({
  baseURL: BASE_URL,
  headers: {
    "Content-Type": "application/json",
  },
  timeout: 15000,
});

client.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const token = localStorage.getItem("access_token");
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  // The API decides what "today" is from this; without it every user was on UTC.
  config.headers["X-User-Timezone"] = currentTimezone();
  return config;
});

// Refresh tokens are single-use on the server, so concurrent 401s must share
// one refresh call; otherwise every request but the first would fail and the
// user would be logged out.
let refreshInFlight: Promise<string> | null = null;

function refreshAccessToken(refreshToken: string): Promise<string> {
  if (!refreshInFlight) {
    refreshInFlight = axios
      .post(`${BASE_URL}/auth/refresh`, { refresh_token: refreshToken })
      .then(({ data }) => {
        localStorage.setItem("access_token", data.access_token);
        localStorage.setItem("refresh_token", data.refresh_token);
        return data.access_token as string;
      })
      .finally(() => {
        refreshInFlight = null;
      });
  }
  return refreshInFlight;
}

type RetriableConfig = InternalAxiosRequestConfig & { _retried?: boolean };

client.interceptors.response.use(
  (response) => response,
  async (error: AxiosError<ErrorResponse>) => {
    const config = error.config as RetriableConfig | undefined;
    const isAuthEndpoint = /\/auth\/(refresh|login|register|logout)/.test(config?.url ?? "");
    if (error.response?.status === 401 && config && !config._retried && !isAuthEndpoint) {
      const refreshToken = localStorage.getItem("refresh_token");
      if (refreshToken) {
        // Retry each request at most once so a persistent 401 cannot loop.
        config._retried = true;
        try {
          const accessToken = await refreshAccessToken(refreshToken);
          config.headers.Authorization = `Bearer ${accessToken}`;
          return client(config);
        } catch {
          localStorage.removeItem("access_token");
          localStorage.removeItem("refresh_token");
          window.location.href = "/login";
        }
      }
    }
    return Promise.reject(error);
  },
);

export { client };
