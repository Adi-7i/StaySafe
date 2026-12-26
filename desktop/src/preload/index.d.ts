import type { StayEasyDesktopAPI } from '@shared/types'

declare global {
  interface Window {
    stayeasyDesktop: StayEasyDesktopAPI
  }
}

export {}
