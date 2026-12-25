import type { LoginRequest, RegisterRequest, TokenResponse, User } from "../types/auth";
import { client } from "./client";

export const authApi = {
  login: (data: LoginRequest) =>
    client.post<TokenResponse>("/auth/login", data).then((r) => r.data),

  register: (data: RegisterRequest) =>
    client.post<TokenResponse>("/auth/register", data).then((r) => r.data),

  refresh: (refreshToken: string) =>
    client
      .post<TokenResponse>("/auth/refresh", { refresh_token: refreshToken })
      .then((r) => r.data),

  getMe: () => client.get<User>("/users/me").then((r) => r.data),
  // Tokens are passed explicitly: the caller clears localStorage right away,
  // before the request interceptor would get to read them.
  logout: (accessToken: string, refreshToken: string | null) =>
    client
      .post(
        "/auth/logout",
        { refresh_token: refreshToken },
        { headers: { Authorization: `Bearer ${accessToken}` } },
      )
      .then((r) => r.data),
};
