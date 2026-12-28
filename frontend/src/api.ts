const configuredBase = import.meta.env.VITE_API_BASE_URL?.trim()
const apiBase = configuredBase?.replace(/\/+$/, '') ?? ''

export const mcpEndpoint = () => `${apiBase || window.location.origin}/mcp`

export class ApiError extends Error {
  constructor(readonly status: number, detail: string) {
    super(detail)
  }
}

export async function request<T>(path: string, token: string, options?: RequestInit): Promise<T> {
  const headers = new Headers(options?.headers)
  if (token) headers.set('Authorization', 'Bearer ' + token)
  if (options?.body) headers.set('Content-Type', 'application/json')
  const response = await fetch(apiBase + path, { ...options, headers, cache: 'no-store' })
  if (!response.ok) {
    const payload = await response.json().catch(() => null)
    const detail = payload?.detail
    const validation = Array.isArray(detail) ? detail[0]?.msg : detail?.issues?.[0]?.detail
    throw new ApiError(response.status, typeof detail === 'string' ? detail : validation ?? 'The request failed. Try again.')
  }
  return response.status === 204 ? undefined as T : response.json() as Promise<T>
}

export function message(error: unknown) {
  return error instanceof Error ? error.message : 'Something went wrong. Try again.'
}
