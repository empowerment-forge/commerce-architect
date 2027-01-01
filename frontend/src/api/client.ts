const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "";

export type ApiErrorBody = {
  code?: string;
  detail?: string;
  [field: string]: unknown;
};

export class ApiError extends Error {
  status: number;
  body: ApiErrorBody;
  retryAfter: string | null;

  constructor(status: number, body: ApiErrorBody, retryAfter: string | null = null) {
    super(body.detail ?? `Request failed with status ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
    this.retryAfter = retryAfter;
  }
}

type RequestOptions = {
  acceptJson?: boolean;
  binary?: boolean;
  cache?: RequestCache;
  expectedStatus?: number;
  recentAuthentication?: string;
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  token?: string | null;
  credentials?: RequestCredentials;
  signal?: AbortSignal;
};

export const SESSION_EXPIRED_MESSAGE = "Your session has expired. Please sign in again.";

export class SessionExpiredError extends Error {
  constructor() {
    super(SESSION_EXPIRED_MESSAGE);
    this.name = "SessionExpiredError";
  }
}

type AuthenticatedRequestOptions = Omit<RequestOptions, "token" | "credentials"> & {
  preserveSessionOnRefreshError?: boolean;
};

export type AuthenticatedRequester = <T>(path: string, options?: AuthenticatedRequestOptions) => Promise<T>;

type AuthenticatedRequesterOptions = {
  getAccessToken: () => string | null;
  refreshAccessToken: () => Promise<{ access: string }>;
  onAccessToken: (access: string) => void;
  onSessionExpired: () => void;
  getSessionSignal?: () => AbortSignal;
  preserveSessionOnRefreshError?: boolean;
};

export async function apiRequest<T>(
  path: string,
  { method = "GET", body, token = null, credentials, signal, acceptJson,
    recentAuthentication, cache, expectedStatus, binary }: RequestOptions = {},
): Promise<T> {
  const headers: HeadersInit = {};
  if (binary) headers.Accept = "application/pdf, application/json";
  else if (acceptJson) headers.Accept = "application/json";
  if (recentAuthentication) headers["X-Recent-Authentication"] = recentAuthentication;
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const multipart = body instanceof FormData;
  if (body !== undefined && !multipart) {
    headers["Content-Type"] = "application/json";
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method,
    headers: Object.keys(headers).length ? headers : undefined,
    body: multipart ? body : body === undefined ? undefined : JSON.stringify(body),
    credentials,
    ...(signal && { signal }),
    ...(cache && { cache }),
  });

  if (response.status === 204 && (expectedStatus === undefined || expectedStatus === 204)) return null as T;

  if (binary && response.ok && (expectedStatus === undefined || response.status === expectedStatus)
    && response.headers.get("Content-Type")?.split(";")[0] === "application/pdf") {
    return await response.blob() as T;
  }
  if (binary && response.ok) throw new ApiError(response.status, { detail: "The server did not return a PDF." });

  let responseBody: unknown;
  try {
    responseBody = await response.json();
  } catch {
    responseBody = null;
  }
  if (!response.ok || (expectedStatus !== undefined && response.status !== expectedStatus)) {
    const errorBody =
      responseBody && typeof responseBody === "object"
        ? (responseBody as ApiErrorBody)
        : {};
    const retryAfter = response.status === 429 ? response.headers?.get("Retry-After") : null;
    throw new ApiError(response.status, errorBody, retryAfter);
  }
  return responseBody as T;
}

export function apiGet<T>(path: string, token: string | null = null): Promise<T> {
  return apiRequest<T>(path, { token });
}

export function createAuthenticatedRequester({
  getAccessToken,
  refreshAccessToken,
  onAccessToken,
  onSessionExpired,
  getSessionSignal,
  preserveSessionOnRefreshError = false,
}: AuthenticatedRequesterOptions): AuthenticatedRequester {
  let refreshInFlight: Promise<string> | null = null;

  async function refreshOnce(sessionSignal?: AbortSignal): Promise<string> {
    if (!refreshInFlight) {
      refreshInFlight = refreshAccessToken()
        .then(({ access }) => {
          sessionSignal?.throwIfAborted();
          onAccessToken(access);
          return access;
        })
        .finally(() => {
          refreshInFlight = null;
        });
    }
    return refreshInFlight;
  }

  return async function authenticatedRequest<T>(
    path: string,
    options: AuthenticatedRequestOptions = {},
  ): Promise<T> {
    const sessionSignal = getSessionSignal?.();
    const signal = sessionSignal && options?.signal
      ? AbortSignal.any([sessionSignal, options.signal])
      : sessionSignal ?? options?.signal;
    signal?.throwIfAborted();
    const access = getAccessToken();
    if (!access) {
      onSessionExpired();
      throw new SessionExpiredError();
    }

    try {
      const result = await apiRequest<T>(path, { ...options, signal, token: access });
      signal?.throwIfAborted();
      return result;
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 401) throw error;
    }

    signal?.throwIfAborted();
    let replacementAccess = getAccessToken();
    try {
      if (!replacementAccess || replacementAccess === access) {
        replacementAccess = await refreshOnce(sessionSignal);
      }
    } catch (error) {
      signal?.throwIfAborted();
      if ((options.preserveSessionOnRefreshError ?? preserveSessionOnRefreshError)
        && !(error instanceof ApiError && error.status === 401)) {
        throw error;
      }
      onSessionExpired();
      throw new SessionExpiredError();
    }

    signal?.throwIfAborted();
    try {
      const result = await apiRequest<T>(path, { ...options, signal, token: replacementAccess });
      signal?.throwIfAborted();
      return result;
    } catch (error) {
      signal?.throwIfAborted();
      if (error instanceof ApiError && error.status === 401) {
        onSessionExpired();
        throw new SessionExpiredError();
      }
      throw error;
    }
  };
}
