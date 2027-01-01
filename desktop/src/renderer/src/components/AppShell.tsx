import { useState, type ReactNode } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Button, Chip, Separator, Tooltip } from '@heroui/react'
import {
  BarChart3,
  BedDouble,
  Building2,
  CalendarRange,
  ChevronLeft,
  ChevronRight,
  CreditCard,
  LayoutDashboard,
  LogOut,
  Moon,
  ShieldCheck,
  Sun,
  Users
} from 'lucide-react'
import type { Permission } from '@shared/types'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { useAppTheme } from '@/lib/theme'
import { RoleChip } from './StatusChips'

interface NavItem {
  to: string
  label: string
  icon: typeof LayoutDashboard
  permission?: Permission
  anyPermissions?: Permission[]
}

const NAV_GROUPS: { heading: string; items: NavItem[] }[] = [
  {
    heading: 'Operations',
    items: [
      { to: '/', label: 'Dashboard', icon: LayoutDashboard, permission: 'dashboard:view' },
      { to: '/availability', label: 'Room Board', icon: BedDouble, permission: 'rooms:view' },
      { to: '/bookings', label: 'Bookings', icon: CalendarRange, permission: 'bookings:view' },
      { to: '/guests', label: 'Guests', icon: Users, permission: 'guests:view' },
      { to: '/payments', label: 'Payments', icon: CreditCard, permission: 'payments:view' }
    ]
  },
  {
    heading: 'Insights',
    items: [{ to: '/reports', label: 'Reports', icon: BarChart3, permission: 'reports:view' }]
  },
  {
    heading: 'Administration',
    items: [
      {
        to: '/settings/hotel',
        label: 'Hotel & Rooms',
        icon: Building2,
        anyPermissions: ['hotel:manage', 'rooms:manage', 'rooms:view']
      },
      {
        to: '/admin',
        label: 'Staff & Audit',
        icon: ShieldCheck,
        anyPermissions: ['accounts:view', 'accounts:manage', 'audit:view']
      }
    ]
  }
]

const PAGE_TITLES: Record<string, string> = {
  '/': 'Dashboard',
  '/availability': 'Room Board & Availability',
  '/bookings': 'Bookings & Stays',
  '/guests': 'Guests',
  '/payments': 'Payments & Ledger',
  '/reports': 'Reports',
  '/settings/hotel': 'Hotel & Rooms Configuration',
  '/admin': 'Staff & Audit'
}

export function AppShell({ children }: { children: ReactNode }) {
  const { user, isPreviewMode, logout, hasPermission, hasAnyPermission } = useAuth()
  const { resolvedTheme, toggleTheme } = useAppTheme()
  const location = useLocation()
  const [collapsed, setCollapsed] = useState(false)

  const readyQuery = useQuery({
    queryKey: ['health', 'ready'],
    queryFn: () => api.health.ready(),
    refetchInterval: 30000,
    retry: false
  })

  const pageTitle = PAGE_TITLES[location.pathname] ?? 'StayEasy'
  const healthStatus = readyQuery.isError
    ? { label: 'API Offline', color: 'danger' as const }
    : readyQuery.data?.status === 'ok'
      ? { label: 'DB Ready', color: 'success' as const }
      : { label: 'DB Degraded', color: 'warning' as const }

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-background text-foreground">
      {/* Sidebar */}
      <aside
        className={`flex shrink-0 flex-col border-r border-separator bg-surface transition-[width] duration-200 ${
          collapsed ? 'w-[72px]' : 'w-[244px]'
        }`}
      >
        <div className="flex h-14 items-center justify-between px-4">
          <div className="flex items-center gap-2.5 overflow-hidden">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent text-accent-foreground font-semibold text-sm">
              SE
            </div>
            {!collapsed && (
              <div className="leading-tight">
                <div className="text-sm font-semibold tracking-tight">StayEasy</div>
                <div className="text-[11px] text-muted">Hotel Desk</div>
              </div>
            )}
          </div>
          <Button
            size="sm"
            variant="ghost"
            isIconOnly
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            onPress={() => setCollapsed((c) => !c)}
            className="h-7 w-7 min-w-7"
          >
            {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
          </Button>
        </div>

        <Separator />

        <nav className="flex-1 space-y-5 overflow-y-auto px-2.5 py-4">
          {NAV_GROUPS.map((group) => {
            const visibleItems = group.items.filter((item) => {
              if (item.permission) return hasPermission(item.permission)
              if (item.anyPermissions) return hasAnyPermission(...item.anyPermissions)
              return true
            })
            if (visibleItems.length === 0) return null
            return (
              <div key={group.heading} className="space-y-1">
                {!collapsed && (
                  <div className="px-2.5 pb-1 text-[11px] font-medium uppercase tracking-wider text-muted">
                    {group.heading}
                  </div>
                )}
                {visibleItems.map((item) => {
                  const Icon = item.icon
                  const link = (
                    <NavLink
                      key={item.to}
                      to={item.to}
                      end={item.to === '/'}
                      className={({ isActive }) =>
                        `flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm font-medium transition-colors ${
                          isActive
                            ? 'bg-accent-soft text-accent-soft-foreground'
                            : 'text-foreground/80 hover:bg-default/60 hover:text-foreground'
                        } ${collapsed ? 'justify-center' : ''}`
                      }
                    >
                      <Icon className="h-4 w-4 shrink-0" />
                      {!collapsed && <span className="truncate">{item.label}</span>}
                    </NavLink>
                  )
                  return collapsed ? (
                    <Tooltip key={item.to}>
                      {link}
                      <Tooltip.Content placement="right">{item.label}</Tooltip.Content>
                    </Tooltip>
                  ) : (
                    link
                  )
                })}
              </div>
            )
          })}
        </nav>

        <Separator />

        <div className="p-3">
          {user && !collapsed && (
            <div className="mb-2.5 rounded-lg bg-default/40 px-2.5 py-2">
              <div className="truncate text-xs font-semibold">{user.full_name}</div>
              <div className="truncate text-[11px] text-muted">{user.email}</div>
              <div className="mt-1.5">
                <RoleChip role={user.role} />
              </div>
            </div>
          )}
          <Button
            variant="ghost"
            className={`w-full ${collapsed ? 'justify-center px-0' : 'justify-start'}`}
            size="sm"
            onPress={() => void logout()}
          >
            <LogOut className="h-4 w-4" />
            {!collapsed && <span>Sign out</span>}
          </Button>
        </div>
      </aside>

      {/* Main Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center justify-between border-b border-separator bg-surface px-6">
          <h1 className="text-base font-semibold tracking-tight">{pageTitle}</h1>
          <div className="flex items-center gap-3">
            {isPreviewMode && (
              <Chip size="sm" variant="soft" color="accent">
                Preview Mode (Mock Data)
              </Chip>
            )}
            <Chip size="sm" variant="soft" color={healthStatus.color}>
              {healthStatus.label}
            </Chip>
            <Button
              size="sm"
              variant="ghost"
              isIconOnly
              aria-label="Toggle color theme"
              onPress={toggleTheme}
            >
              {resolvedTheme === 'light' ? <Moon className="h-4 w-4" /> : <Sun className="h-4 w-4" />}
            </Button>
          </div>
        </header>

        <main className="min-h-0 flex-1 overflow-y-auto p-6">
          <div className="mx-auto max-w-[1440px] space-y-6">{children}</div>
        </main>
      </div>
    </div>
  )
}
