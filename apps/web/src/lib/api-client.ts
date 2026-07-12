// In the browser, use "" (relative URL) to hit the Next.js proxy.
// On the server side, use API_BASE_URL to hit the API container directly.
const getBaseUrl = (): string => {
  if (typeof window !== "undefined") {
    // Browser: use relative base URL to hit the proxy
    return "";
  }
  // Server-side: use API_BASE_URL
  return process.env.API_BASE_URL ?? "http://localhost:8088";
};

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

const getCurrentPath = (): string => {
  if (typeof window !== "undefined") {
    return window.location.pathname + window.location.search;
  }
  return "";
};

export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const baseUrl = getBaseUrl();
  const isFormData = init.body instanceof FormData;
  const response = await fetch(`${baseUrl}${path}`, {
    ...init,
    credentials: "same-origin",
    headers: {
      Accept: "application/json",
      ...(isFormData ? {} : { "Content-Type": "application/json" }),
      ...(init.headers ?? {}),
    },
    cache: "no-store",
  });

  if (!response.ok) {
    // 401 in browser: redirect to sign-in (but not from /auth/* pages)
    if (
      response.status === 401 &&
      typeof window !== "undefined" &&
      !window.location.pathname.startsWith("/auth/")
    ) {
      const currentPath = getCurrentPath();
      const nextParam = currentPath ? `?next=${encodeURIComponent(currentPath)}` : "";
      window.location.href = `/auth/sign-in${nextParam}`;
      // Prevent further execution while redirect happens
      return new Promise(() => {});
    }
    throw new ApiError(response.status, `${response.status} ${response.statusText}`);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return response.json() as Promise<T>;
}
