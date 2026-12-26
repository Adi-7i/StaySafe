import { existsSync, readFileSync, writeFileSync, mkdirSync } from 'fs'
import { join } from 'path'
import { app, safeStorage } from 'electron'
import type { ThemeMode } from '@shared/types'

interface PersistedData {
  apiBaseUrl: string
  theme: ThemeMode
  encryptedToken?: string
}

const DEFAULT_API_BASE_URL = 'http://127.0.0.1:8000'
const DEFAULT_DATA: PersistedData = {
  apiBaseUrl: DEFAULT_API_BASE_URL,
  theme: 'light'
}

let inMemoryToken: string | null = null
let cachedData: PersistedData | null = null

function getStorePath(): string {
  const dir = app.getPath('userData')
  if (!existsSync(dir)) {
    mkdirSync(dir, { recursive: true })
  }
  return join(dir, 'stayeasy-desktop.json')
}

function loadData(): PersistedData {
  if (cachedData) return cachedData
  try {
    const filePath = getStorePath()
    if (!existsSync(filePath)) {
      cachedData = { ...DEFAULT_DATA }
      return cachedData
    }
    const raw = JSON.parse(readFileSync(filePath, 'utf-8')) as Partial<PersistedData>
    cachedData = {
      apiBaseUrl: typeof raw.apiBaseUrl === 'string' && raw.apiBaseUrl.trim()
        ? raw.apiBaseUrl.trim().replace(/\/+$/, '')
        : DEFAULT_API_BASE_URL,
      theme: raw.theme === 'light' || raw.theme === 'dark' || raw.theme === 'system'
        ? raw.theme
        : 'light',
      encryptedToken: typeof raw.encryptedToken === 'string' ? raw.encryptedToken : undefined
    }
    return cachedData
  } catch {
    cachedData = { ...DEFAULT_DATA }
    return cachedData
  }
}

function saveData(next: PersistedData): void {
  cachedData = next
  const filePath = getStorePath()
  writeFileSync(filePath, JSON.stringify(next, null, 2), { encoding: 'utf-8', mode: 0o600 })
}

export function getApiBaseUrl(): string {
  return loadData().apiBaseUrl
}

export function setApiBaseUrl(url: string): string {
  const normalized = url.trim().replace(/\/+$/, '')
  const current = loadData()
  saveData({ ...current, apiBaseUrl: normalized })
  return normalized
}

export function getTheme(): ThemeMode {
  return loadData().theme
}

export function setTheme(theme: ThemeMode): void {
  const current = loadData()
  saveData({ ...current, theme })
}

export function isEncryptionAvailable(): boolean {
  try {
    return safeStorage.isEncryptionAvailable()
  } catch {
    return false
  }
}

export function setSessionToken(token: string): void {
  inMemoryToken = token
  if (isEncryptionAvailable()) {
    const encrypted = safeStorage.encryptString(token).toString('base64')
    const current = loadData()
    saveData({ ...current, encryptedToken: encrypted })
  }
}

export function getSessionToken(): string | null {
  if (inMemoryToken) return inMemoryToken
  const current = loadData()
  if (current.encryptedToken && isEncryptionAvailable()) {
    try {
      const decrypted = safeStorage.decryptString(Buffer.from(current.encryptedToken, 'base64'))
      inMemoryToken = decrypted
      return decrypted
    } catch {
      clearSessionToken()
      return null
    }
  }
  return null
}

export function hasStoredSession(): boolean {
  return Boolean(getSessionToken())
}

export function clearSessionToken(): void {
  inMemoryToken = null
  const current = loadData()
  if (current.encryptedToken !== undefined) {
    const { encryptedToken: _removed, ...rest } = current
    saveData(rest)
  }
}
