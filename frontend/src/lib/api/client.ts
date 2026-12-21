const API_BASE_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

/** Error shape used consistently across the app for failed API calls. */
export class ApiError extends Error {
  status: number
  detail: unknown

  constructor(status: number, message: string, detail?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, { credentials: 'include', ...init })

  if (!response.ok) {
    let detail: unknown
    try {
      const body = await response.json()
      detail = body?.detail ?? body
    } catch {
      detail = undefined
    }
    throw new ApiError(response.status, `Request to ${path} failed with ${response.status}`, detail)
  }

  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export function getJson<T>(path: string): Promise<T> {
  return request<T>(path)
}

export function postJson<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}

export function patchJson<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}
