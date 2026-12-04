/** Same-origin API client. Auth via httpOnly cookie; mutations carry the double-submit CSRF header. */

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    public detail: string,
    public errors: { loc: (string | number)[]; msg: string }[] = [],
    public extra: Record<string, unknown> = {},
  ) {
    super(detail);
  }
}

const BASE = "/api/v1";

function csrfToken(): string {
  if (typeof document === "undefined") return "";
  const m = document.cookie.match(/(?:^|;\s*)sm_csrf=([^;]+)/);
  return m?.[1] ? decodeURIComponent(m[1]) : "";
}

async function toError(res: Response): Promise<ApiError> {
  try {
    const body = await res.json();
    return new ApiError(res.status, body.code ?? "HTTP_ERROR", body.detail ?? res.statusText, body.errors ?? [], body);
  } catch {
    return new ApiError(res.status, "HTTP_ERROR", res.statusText || "Request failed");
  }
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  if (init.json !== undefined) headers.set("Content-Type", "application/json");
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) headers.set("X-CSRF-Token", csrfToken());
  const res = await fetch(BASE + path, {
    ...init,
    method,
    headers,
    body: init.json !== undefined ? JSON.stringify(init.json) : init.body,
    credentials: "same-origin",
    cache: "no-store",
  });
  if (!res.ok) throw await toError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/** Multipart upload with progress (fetch has no upload progress events). */
export function uploadWithProgress<T>(
  path: string,
  form: FormData,
  onProgress: (fraction: number) => void,
  signal?: AbortSignal,
): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", BASE + path);
    xhr.withCredentials = true;
    xhr.setRequestHeader("X-CSRF-Token", csrfToken());
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      let body: Record<string, unknown> = {};
      try {
        body = JSON.parse(xhr.responseText || "{}");
      } catch {
        /* non-JSON */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as T);
      else
        reject(
          new ApiError(
            xhr.status,
            String(body.code ?? "HTTP_ERROR"),
            String(body.detail ?? (xhr.status === 413 ? "File too large" : "Upload failed")),
          ),
        );
    };
    xhr.onerror = () => reject(new ApiError(0, "NETWORK_ERROR", "Network error during upload"));
    xhr.onabort = () => reject(new ApiError(0, "ABORTED", "Upload cancelled"));
    signal?.addEventListener("abort", () => xhr.abort());
    xhr.send(form);
  });
}

export const downloadUrl = {
  artifact: (id: string) => `${BASE}/artifacts/${id}/download`,
  asset: (id: string) => `${BASE}/assets/${id}/download`,
};
