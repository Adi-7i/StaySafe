import { describe, expect, it, vi } from 'vitest'

vi.mock('electron', () => ({
  app: { getPath: () => '/tmp' },
  safeStorage: { isEncryptionAvailable: () => false }
}))

import { validateBackendUrl } from './apiProxy'

describe('validateBackendUrl', () => {
  it('accepts loopback http URLs and trims trailing slashes', () => {
    expect(validateBackendUrl('http://127.0.0.1:8000/')).toEqual({
      ok: true,
      normalized: 'http://127.0.0.1:8000'
    })
    expect(validateBackendUrl('http://localhost:8000')).toEqual({
      ok: true,
      normalized: 'http://localhost:8000'
    })
  })

  it('accepts https remote URLs', () => {
    expect(validateBackendUrl('https://pms.example.com/')).toEqual({
      ok: true,
      normalized: 'https://pms.example.com'
    })
  })

  it('rejects insecure remote http URLs and invalid protocols', () => {
    expect(validateBackendUrl('http://pms.example.com').ok).toBe(false)
    expect(validateBackendUrl('ftp://127.0.0.1:21').ok).toBe(false)
    expect(validateBackendUrl('').ok).toBe(false)
  })
})
