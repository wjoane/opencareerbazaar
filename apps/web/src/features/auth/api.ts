import { apiFetch } from "@/lib/api-client";

// Types matching the API response schemas
export interface MeResponse {
  id: string;
  email: string;
  display_name: string | null;
  role: "user" | "admin";
}

interface RegisterRequest {
  email: string;
  password: string;
  display_name?: string;
}

interface LoginRequest {
  email: string;
  password: string;
}

/**
 * Register a new user account and log in.
 * Returns user info on success; throws ApiError on conflict (409) or validation error.
 */
export async function register(data: RegisterRequest): Promise<MeResponse> {
  return apiFetch<MeResponse>("/api/v1/auth/register", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

/**
 * Log in with email and password.
 * Returns user info on success; throws ApiError on 401 (invalid credentials).
 */
export async function login(data: LoginRequest): Promise<MeResponse> {
  return apiFetch<MeResponse>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

/**
 * Log out and clear the session cookie.
 * Throws ApiError on 401 (no valid session).
 */
export async function logout(): Promise<void> {
  await apiFetch<void>("/api/v1/auth/logout", {
    method: "POST",
  });
}

/**
 * Get the current user's info.
 * Returns user info on success; throws ApiError on 401 (no valid session).
 */
export async function me(): Promise<MeResponse> {
  return apiFetch<MeResponse>("/api/v1/auth/me", {
    method: "GET",
  });
}
