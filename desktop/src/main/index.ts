import { join } from 'path'
import { app, BrowserWindow, ipcMain, session, shell } from 'electron'
import type { DesktopConfig, ProxyRequest, ThemeMode } from '@shared/types'
import { executeProxyRequest, validateBackendUrl } from './apiProxy'
import {
  clearSessionToken,
  getApiBaseUrl,
  getTheme,
  hasStoredSession,
  isEncryptionAvailable,
  setApiBaseUrl,
  setTheme
} from './store'

let mainWindow: BrowserWindow | null = null

// Avoid Chromium utility Network Service crashes on Windows (Electron 35 LPAC sandbox).
// Renderer isolation (contextIsolation: true, nodeIntegration: false, sandbox: true) remains enabled.
if (process.platform === 'win32') {
  app.commandLine.appendSwitch('disable-features', 'NetworkServiceSandbox')
}

function configureContentSecurityPolicy(): void {
  const isDev = Boolean(process.env.ELECTRON_RENDERER_URL)
  const csp = isDev
    ? "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self' http://localhost:* http://127.0.0.1:* ws://localhost:* ws://127.0.0.1:*;"
    : "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self';"

  session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
    callback({
      responseHeaders: {
        ...details.responseHeaders,
        'Content-Security-Policy': [csp]
      }
    })
  })
}

function createWindow(): void {
  const isDev = Boolean(process.env.ELECTRON_RENDERER_URL)
  mainWindow = new BrowserWindow({
    width: 1400,
    height: 860,
    minWidth: 1120,
    minHeight: 720,
    show: true,
    backgroundColor: '#ffffff',
    title: 'StayEasy',
    autoHideMenuBar: true,
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: false
    }
  })

  mainWindow.once('ready-to-show', () => {
    mainWindow?.show()
    mainWindow?.focus()
  })

  mainWindow.webContents.on('did-fail-load', (_event, errorCode, errorDescription, validatedURL) => {
    console.error(`[renderer] did-fail-load (${errorCode}): ${errorDescription} -> ${validatedURL}`)
  })

  if (isDev) {
    mainWindow.webContents.on('console-message', (event) => {
      if (event.level === 'warning' || event.level === 'error') {
        console.error(`[renderer] ${event.message} (${event.sourceId}:${event.lineNumber})`)
      }
    })
  }

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('https://')) {
      void shell.openExternal(url)
    }
    return { action: 'deny' }
  })

  if (process.env.ELECTRON_RENDERER_URL) {
    void mainWindow.loadURL(process.env.ELECTRON_RENDERER_URL)
  } else {
    void mainWindow.loadFile(join(__dirname, '../renderer/index.html'))
  }
}

function registerIpcHandlers(): void {
  ipcMain.handle('desktop:getConfig', (): DesktopConfig => ({
    apiBaseUrl: getApiBaseUrl(),
    theme: getTheme(),
    hasStoredSession: hasStoredSession(),
    appVersion: app.getVersion(),
    encryptionAvailable: isEncryptionAvailable()
  }))

  ipcMain.handle('desktop:setApiBaseUrl', (_event, rawUrl: string) => {
    const result = validateBackendUrl(rawUrl)
    if (!result.ok) {
      return { ok: false, error: result.error }
    }
    const saved = setApiBaseUrl(result.normalized)
    return { ok: true, apiBaseUrl: saved }
  })

  ipcMain.handle('desktop:setTheme', (_event, theme: ThemeMode) => {
    if (theme === 'light' || theme === 'dark' || theme === 'system') {
      setTheme(theme)
    }
  })

  ipcMain.handle('desktop:clearSession', () => {
    clearSessionToken()
  })

  ipcMain.handle('desktop:apiRequest', async (_event, req: ProxyRequest) => {
    return executeProxyRequest(req, () => {
      mainWindow?.webContents.send('auth:expired')
    })
  })
}

const gotLock = app.requestSingleInstanceLock()
if (!gotLock) {
  app.quit()
} else {
  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore()
      mainWindow.focus()
    }
  })

  void app.whenReady().then(() => {
    configureContentSecurityPolicy()
    registerIpcHandlers()
    createWindow()

    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) {
        createWindow()
      }
    })
  })

  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') {
      app.quit()
    }
  })
}
