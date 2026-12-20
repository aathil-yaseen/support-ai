import createClient from "openapi-fetch";

import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type Session = Schemas["SessionResponse"];
export type Me = Schemas["MeResponse"];

/** RFC 9457 problem details, as returned by the API on every error. */
export interface Problem {
  type?: string;
  title?: string;
  status?: number;
  detail?: string;
  code?: string;
  request_id?: string;
  errors?: { field: string; message: string }[];
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly problem: Problem;

  constructor(status: number, problem: Problem) {
    super(problem.detail || problem.title || `Request failed (${status})`);
    this.status = status;
    this.code = problem.code ?? "unknown";
    this.problem = problem;
  }

  fieldError(field: string): string | undefined {
    return this.problem.errors?.find((e) => e.field === field)?.message;
  }
}

// --- Access token -----------------------------------------------------------------------------
// The access token lives only in memory. The refresh token is an HttpOnly cookie the browser
// sends to /api/v1/auth/*, so a page reload restores the session through /auth/refresh.

let accessToken: string | null = null;
type SessionListener = (session: Session | null) => void;
const listeners = new Set<SessionListener>();

export function setSession(session: Session | null) {
  accessToken = session?.access_token ?? null;
  listeners.forEach((listener) => listener(session));
}

export function onSessionChange(listener: SessionListener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

const CSRF_HEADER = { "X-Requested-With": "supportai" };

const RETRY_DELAYS_MS = [500, 1000, 2000, 4000];

/**
 * POST to a refresh endpoint and return the new session, or null when the refresh cookie is
 * missing, expired or revoked. A server error or an unreachable API (for example during a
 * deploy) is retried for a few seconds first, so a short outage does not sign anyone out.
 */
export async function postRefresh<T>(url: string): Promise<T | null> {
  for (let attempt = 0; ; attempt++) {
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: CSRF_HEADER,
        credentials: "same-origin",
      });
      if (res.ok) return (await res.json()) as T;
      if (res.status < 500) return null;
    } catch {
      // Network error: retry below.
    }
    const delay = RETRY_DELAYS_MS[attempt];
    if (delay === undefined) return null;
    await new Promise((resolve) => setTimeout(resolve, delay));
  }
}

let refreshInFlight: Promise<Session | null> | null = null;

/** Exchange the refresh cookie for a new session. Concurrent callers share one request. */
export function refreshSession(): Promise<Session | null> {
  refreshInFlight ??= (async () => {
    try {
      const session = await postRefresh<Session>("/api/v1/auth/refresh");
      setSession(session);
      return session;
    } finally {
      refreshInFlight = null;
    }
  })();
  return refreshInFlight;
}

async function authFetch(request: Request): Promise<Response> {
  const retry = request.clone();
  if (accessToken) request.headers.set("Authorization", `Bearer ${accessToken}`);
  const response = await fetch(request);
  if (response.status !== 401 || !accessToken) return response;

  const problem = (await response
    .clone()
    .json()
    .catch(() => ({}))) as Problem;
  if (problem.code !== "auth.token_expired") {
    if (problem.code === "auth.account_disabled" || problem.code === "auth.invalid_token") {
      setSession(null);
    }
    return response;
  }
  const session = await refreshSession();
  if (!session) return response;
  retry.headers.set("Authorization", `Bearer ${session.access_token}`);
  return fetch(retry);
}

export const api = createClient<paths>({ baseUrl: "", fetch: authFetch });

/** A fetch with the session's access token (and refresh on expiry), for uploads and downloads. */
export function authorizedFetch(path: string, init?: RequestInit): Promise<Response> {
  return authFetch(new Request(path, init));
}

/** Throw an ApiError for a failed raw response. */
export async function ensureOk(response: Response): Promise<Response> {
  if (response.ok) return response;
  const problem = (await response.json().catch(() => ({}))) as Problem;
  throw new ApiError(response.status, problem);
}

/** Unwrap an openapi-fetch result: return data or throw an ApiError. */
export async function call<T>(
  promise: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await promise;
  if (!response.ok) {
    throw new ApiError(response.status, (error ?? {}) as Problem);
  }
  return data as T;
}

export async function logoutRequest() {
  await fetch("/api/v1/auth/logout", {
    method: "POST",
    headers: CSRF_HEADER,
    credentials: "same-origin",
  }).catch(() => undefined);
  setSession(null);
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429) return "Too many attempts. Please wait a moment and try again.";
    if (error.problem.errors?.length && !error.problem.detail) {
      return error.problem.errors.map((e) => e.message).join(". ");
    }
    return error.message;
  }
  return "Something went wrong. Check your connection and try again.";
}
