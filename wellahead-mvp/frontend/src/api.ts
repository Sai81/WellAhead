export class ApiError extends Error {
  code: string
  status: number
  constructor(message: string, code: string, status: number) {
    super(message)
    this.code = code
    this.status = status
  }
}

let csrf = ''
export function setCsrf(token: string | undefined) { csrf = token ?? '' }

export async function api<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const response = await fetch(`/api/v1${path}`, {
    method,
    credentials: 'include',
    headers: {
      ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
      ...(method === 'GET' ? {} : { 'X-CSRF-Token': csrf }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    const detail = data.detail ?? data.error ?? data
    const message = typeof detail === 'string' ? detail : detail.message || detail.code || 'This request could not be completed. Please try again.'
    throw new ApiError(message, detail.code ?? data.code ?? 'REQUEST_FAILED', response.status)
  }
  return data as T
}
