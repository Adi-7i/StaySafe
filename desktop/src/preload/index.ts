import { contextBridge, ipcRenderer } from 'electron'
import type { ProxyRequest, StayEasyDesktopAPI, ThemeMode } from '@shared/types'

const api: StayEasyDesktopAPI = {
  getConfig: () => ipcRenderer.invoke('desktop:getConfig'),
  setApiBaseUrl: (url: string) => ipcRenderer.invoke('desktop:setApiBaseUrl', url),
  setTheme: (theme: ThemeMode) => ipcRenderer.invoke('desktop:setTheme', theme),
  clearSession: () => ipcRenderer.invoke('desktop:clearSession'),
  apiRequest: <T = unknown>(req: ProxyRequest) => ipcRenderer.invoke('desktop:apiRequest', req) as Promise<import('@shared/types').ProxyResponse<T>>,
  onAuthExpired: (callback: () => void) => {
    const handler = () => callback()
    ipcRenderer.on('auth:expired', handler)
    return () => {
      ipcRenderer.removeListener('auth:expired', handler)
    }
  }
}

contextBridge.exposeInMainWorld('stayeasyDesktop', api)
