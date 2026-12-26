import { randomUUID } from 'crypto'
import type { ErrorEnvelope, LoginResponse, ProxyRequest, ProxyResponse } from '@shared/types'
import { clearSessionToken, getApiBaseUrl, getSessionToken, setSessionToken } from './store'

const REQUEST_TIMEOUT_MS = 15000

export function validateBackendUrl(rawUrl: string): { ok: true; normalized: string } | { ok: false; error: string } {
  const trimmed = rawUrl.trim().replace(/\/+$/, '')
  if (!trimmed) {
    return { ok: false, error: 'Backend URL cannot be empty.' }
  }
  let parsed: URL
  try {
    parsed = new URL(trimmed)
  } catch {
    return { ok: false, error: 'Enter a valid URL (e.g., http://127.0.0.1:8000 or https://api.example.com).' }
  }
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    return { ok: false, error: 'Only http:// and https:// URLs are supported.' }
  }
  const isLoopback = parsed.hostname === '127.0.0.1' || parsed.hostname === 'localhost' || parsed.hostname === '::1'
  if (parsed.protocol === 'http:' && !isLoopback) {
    // Allow remote HTTP only with explicit notice in UI, or require HTTPS for remote security.
    // StayEasy backend expects TLS for remote deployments.
    return { ok: false, error: 'Remote backend URLs must use https:// (http:// is allowed only for localhost/127.0.0.1).' }
  }
  return { ok: true, normalized: trimmed }
}

function buildTargetUrl(baseUrl: string, path: string, query?: ProxyRequest['query']): string {
  const safePath = path.startsWith('/') ? path : `/${path}`
  const url = new URL(`${baseUrl}${safePath}`)
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== null && value !== '') {
        url.searchParams.set(key, String(value))
      }
    }
  }
  return url.toString()
}

function isErrorEnvelope(value: unknown): value is ErrorEnvelope {
  return (
    typeof value === 'object' &&
    value !== null &&
    'error' in value &&
    typeof (value as ErrorEnvelope).error === 'object' &&
    (value as ErrorEnvelope).error !== null &&
    'code' in (value as ErrorEnvelope).error &&
    'message' in (value as ErrorEnvelope).error
  )
}

export async function executeProxyRequest<T = unknown>(
  req: ProxyRequest,
  onAuthExpired: () => void
): Promise<ProxyResponse<T>> {
  const baseUrl = getApiBaseUrl()
  const correlationId = randomUUID()
  const headers: Record<string, string> = {
    Accept: 'application/json',
    'X-Correlation-ID': correlationId
  }

  if (req.body !== undefined) {
    headers['Content-Type'] = 'application/json'
  }
  if (req.idempotencyKey) {
    headers['Idempotency-Key'] = req.idempotencyKey
  }
  if (!req.skipAuth) {
    const token = getSessionToken()
    if (token) {
      headers['Authorization'] = `Bearer ${token}`
    }
  }

  const targetUrl = buildTargetUrl(baseUrl, req.path, req.query)
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)

  try {
    const response = await fetch(targetUrl, {
      method: req.method,
      headers,
      body: req.body !== undefined ? JSON.stringify(req.body) : undefined,
      signal: controller.signal
    })

    const respCorrelationId = response.headers.get('X-Correlation-ID') || correlationId
    const idempotencyReplayed = response.headers.get('X-Idempotency-Replayed') === 'true'

    if (response.status === 204) {
      if (req.path.endsWith('/auth/logout')) {
        clearSessionToken()
      }
      return { ok: true, status: 204, correlationId: respCorrelationId }
    }

    const contentType = response.headers.get('content-type') || ''
    const payload = contentType.includes('application/json') ? await response.json() : await response.text()

    if (response.ok) {
      // Intercept login response in the main process so bearer token never needs renderer storage.
      if (req.path.endsWith('/auth/login') && req.method === 'POST' && payload && typeof payload === 'object') {
        const loginData = payload as LoginResponse
        if (loginData.access_token) {
          setSessionToken(loginData.access_token)
          // Redact token before returning user/expiry to renderer JS.
          return {
            ok: true,
            status: response.status,
            data: { ...loginData, access_token: '' } as T,
            correlationId: respCorrelationId,
            idempotencyReplayed
          }
        }
      }
      return {
        ok: true,
        status: response.status,
        data: payload as T,
        correlationId: respCorrelationId,
        idempotencyReplayed
      }
    }

    const errorDetail = isErrorEnvelope(payload)
      ? payload.error
      : {
          code: `http_${response.status}`,
          message:
            typeof payload === 'object' && payload !== null && 'detail' in payload
              ? String((payload as { detail: unknown }).detail)
              : `Request failed with status ${response.status}.`,
          correlation_id: respCorrelationId
        }

    // Handle expired/revoked session globally.
    if (
      response.status === 401 &&
      !req.skipAuth &&
      (errorDetail.code === 'invalid_session' ||
        errorDetail.code === 'account_disabled' ||
        errorDetail.code === 'authentication_required')
    ) {
      clearSessionToken()
      onAuthExpired()
    }

    return {
      ok: false,
      status: response.status,
      error: errorDetail,
      correlationId: errorDetail.correlation_id || respCorrelationId,
      idempotencyReplayed
    }
  } catch (err) {
    const isAbort = err instanceof Error && err.name === 'AbortError'
    return {
      ok: false,
      status: 0,
      error: {
        code: isAbort ? 'request_timeout' : 'network_error',
        message: isAbort
          ? 'The StayEasy backend did not respond in time. Please check the server and retry.'
          : 'Unable to reach the StayEasy backend. Verify the server URL and that the API is running.',
        correlation_id: correlationId
      },
      correlationId
    }
  } finally {
    clearTimeout(timer)
  }
}
