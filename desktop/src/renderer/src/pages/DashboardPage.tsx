import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { Button, Card, Chip, Skeleton } from '@heroui/react'
import {
  ArrowRight,
  BedDouble,
  CalendarCheck,
  CalendarClock,
  RefreshCw,
  Sparkles
} from 'lucide-react'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { formatMoney, nightsBetween } from '@/lib/format'
import { ErrorBanner } from '@/components/ErrorBanner'
import { BookingStatusChip } from '@/components/StatusChips'
import { RadialGaugeChart, SegmentedBarChart } from '@/components/charts/ChartPrimitives'

export function DashboardPage() {
  const { hasPermission } = useAuth()
  const navigate = useNavigate()

  const summaryQuery = useQuery({
    queryKey: ['dashboard', 'summary'],
    queryFn: () => api.availability.dashboardSummary(),
    refetchInterval: 30000,
    enabled: hasPermission('dashboard:view')
  })

  const arrivalsQuery = useQuery({
    queryKey: ['stays', 'arrivals'],
    queryFn: () => api.bookings.arrivals(),
    enabled: hasPermission('bookings:view')
  })

  const departuresQuery = useQuery({
    queryKey: ['stays', 'departures'],
    queryFn: () => api.bookings.departures(),
    enabled: hasPermission('bookings:view')
  })

  const summary = summaryQuery.data

  const refreshAll = () => {
    void summaryQuery.refetch()
    void arrivalsQuery.refetch()
    void departuresQuery.refetch()
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-sm text-muted">
            {summary ? `Hotel date: ${summary.hotel_date}` : 'Live operational overview'}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button size="sm" variant="secondary" onPress={refreshAll}>
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </Button>
          {hasPermission('rooms:view') && (
            <Button size="sm" variant="outline" onPress={() => navigate('/availability')}>
              Room Board
            </Button>
          )}
          {hasPermission('bookings:create') && (
            <Button size="sm" variant="primary" onPress={() => navigate('/bookings?new=1')}>
              New Booking
            </Button>
          )}
        </div>
      </div>

      <ErrorBanner error={summaryQuery.error || arrivalsQuery.error || departuresQuery.error} />

      {/* KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          title="Occupied Tonight"
          value={summary?.occupied_tonight}
          subtitle={summary ? `of ${summary.active_rooms} active rooms` : undefined}
          icon={BedDouble}
          loading={summaryQuery.isLoading}
        />
        <KpiCard
          title="Arrivals Today"
          value={summary?.reserved_arrivals_today}
          subtitle="Pending & confirmed"
          icon={CalendarCheck}
          loading={summaryQuery.isLoading}
        />
        <KpiCard
          title="Departures Today"
          value={summary?.expected_departures_today}
          subtitle="Active stays checking out"
          icon={CalendarClock}
          loading={summaryQuery.isLoading}
        />
        <KpiCard
          title="Unallocated Ready"
          value={summary?.unallocated_ready_rooms}
          subtitle="Ready & free tonight"
          icon={Sparkles}
          loading={summaryQuery.isLoading}
        />
      </div>

      {/* Operational State Breakdown + Occupancy Ring */}
      {summary && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <Card className="lg:col-span-2">
            <Card.Header className="flex-row items-center justify-between">
              <div>
                <Card.Title className="text-sm">Room Operational States</Card.Title>
                <Card.Description>
                  Housekeeping/maintenance status is tracked independently from reservation availability.
                </Card.Description>
              </div>
              <span className="text-xs text-muted tabular-nums">
                Total inventory: {summary.total_rooms} rooms
              </span>
            </Card.Header>
            <Card.Content className="space-y-4">
              <SegmentedBarChart
                segments={[
                  { id: 'ready', label: 'Ready', value: summary.operational_ready, color: '#16a34a' },
                  { id: 'cleaning', label: 'Cleaning', value: summary.operational_cleaning, color: '#d97706' },
                  { id: 'maintenance', label: 'Maintenance', value: summary.operational_maintenance, color: '#dc2626' },
                  { id: 'inactive', label: 'Inactive', value: summary.inactive_rooms, color: '#64748b' }
                ]}
              />
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <StateMetric label="Ready" count={summary.operational_ready} color="success" />
                <StateMetric label="Cleaning" count={summary.operational_cleaning} color="warning" />
                <StateMetric
                  label="Maintenance"
                  count={summary.operational_maintenance}
                  color="danger"
                />
                <StateMetric label="Inactive" count={summary.inactive_rooms} color="default" />
              </div>
            </Card.Content>
          </Card>

          <Card>
            <Card.Header>
              <Card.Title className="text-sm">Tonight&apos;s Occupancy</Card.Title>
              <Card.Description>Occupied vs active inventory</Card.Description>
            </Card.Header>
            <Card.Content className="flex items-center justify-center py-4">
              <RadialGaugeChart
                value={summary.occupied_tonight}
                max={summary.active_rooms}
                label="Occupied"
                sublabel={`${summary.occupied_tonight} of ${summary.active_rooms} active rooms`}
              />
            </Card.Content>
          </Card>
        </div>
      )}

      {/* Arrivals & Departures */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <Card.Header className="flex-row items-center justify-between">
            <div>
              <Card.Title className="text-sm">Planned Arrivals</Card.Title>
              <Card.Description>Reservations scheduled to check in today</Card.Description>
            </div>
            <Button size="sm" variant="ghost" onPress={() => navigate('/bookings')}>
              View all <ArrowRight className="h-3.5 w-3.5" />
            </Button>
          </Card.Header>
          <Card.Content className="p-0">
            {arrivalsQuery.isLoading ? (
              <div className="space-y-2 p-4">
                <Skeleton className="h-10 rounded-lg" />
                <Skeleton className="h-10 rounded-lg" />
              </div>
            ) : !arrivalsQuery.data?.length ? (
              <p className="p-5 text-sm text-muted">No planned arrivals for today.</p>
            ) : (
              <div className="divide-y divide-separator">
                {arrivalsQuery.data.map((b) => (
                  <button
                    key={b.id}
                    type="button"
                    onClick={() => navigate(`/bookings?selected=${b.id}`)}
                    className="flex w-full items-center justify-between px-5 py-3 text-left transition-colors hover:bg-default/40"
                  >
                    <div>
                      <div className="text-sm font-medium">{b.booking_reference}</div>
                      <div className="text-xs text-muted">
                        {b.occupants[0]?.full_name ?? 'Guest'} ·{' '}
                        {nightsBetween(b.check_in_date, b.check_out_date)} night(s)
                      </div>
                    </div>
                    <div className="flex items-center gap-3">
                      <span className="text-xs font-medium tabular-nums">
                        {formatMoney(b.expected_amount)}
                      </span>
                      <BookingStatusChip status={b.status} />
                    </div>
                  </button>
                ))}
              </div>
            )}
          </Card.Content>
        </Card>

        <Card>
          <Card.Header className="flex-row items-center justify-between">
            <div>
              <Card.Title className="text-sm">Expected Departures</Card.Title>
              <Card.Description>Checked-in guests scheduled to depart today</Card.Description>
            </div>
            <Button size="sm" variant="ghost" onPress={() => navigate('/bookings?status=checked_in')}>
              Active stays <ArrowRight className="h-3.5 w-3.5" />
            </Button>
          </Card.Header>
          <Card.Content className="p-0">
            {departuresQuery.isLoading ? (
              <div className="space-y-2 p-4">
                <Skeleton className="h-10 rounded-lg" />
                <Skeleton className="h-10 rounded-lg" />
              </div>
            ) : !departuresQuery.data?.length ? (
              <p className="p-5 text-sm text-muted">No departures scheduled for today.</p>
            ) : (
              <div className="divide-y divide-separator">
                {departuresQuery.data.map((b) => (
                  <button
                    key={b.id}
                    type="button"
                    onClick={() => navigate(`/bookings?selected=${b.id}`)}
                    className="flex w-full items-center justify-between px-5 py-3 text-left transition-colors hover:bg-default/40"
                  >
                    <div>
                      <div className="text-sm font-medium">{b.booking_reference}</div>
                      <div className="text-xs text-muted">
                        {b.occupants[0]?.full_name ?? 'Guest'} · Out {b.check_out_date}
                      </div>
                    </div>
                    <div className="flex items-center gap-3">
                      <span className="text-xs font-medium tabular-nums">
                        {formatMoney(b.expected_amount)}
                      </span>
                      <BookingStatusChip status={b.status} />
                    </div>
                  </button>
                ))}
              </div>
            )}
          </Card.Content>
        </Card>
      </div>
    </div>
  )
}

function KpiCard({
  title,
  value,
  subtitle,
  icon: Icon,
  loading
}: {
  title: string
  value?: number
  subtitle?: string
  icon: typeof BedDouble
  loading: boolean
}) {
  return (
    <Card>
      <Card.Content className="flex items-start justify-between p-5">
        <div className="space-y-1">
          <div className="text-xs font-medium text-muted">{title}</div>
          {loading ? (
            <Skeleton className="h-8 w-16 rounded-md" />
          ) : (
            <div className="text-3xl font-semibold tracking-tight tabular-nums">{value ?? '—'}</div>
          )}
          {subtitle && <div className="text-xs text-muted">{subtitle}</div>}
        </div>
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-accent-soft text-accent-soft-foreground">
          <Icon className="h-4 w-4" />
        </div>
      </Card.Content>
    </Card>
  )
}

function StateMetric({
  label,
  count,
  color
}: {
  label: string
  count: number
  color: 'success' | 'warning' | 'danger' | 'default'
}) {
  return (
    <div className="flex items-center justify-between rounded-xl border border-separator px-4 py-3">
      <Chip size="sm" variant="soft" color={color}>
        {label}
      </Chip>
      <span className="text-lg font-semibold tabular-nums">{count}</span>
    </div>
  )
}
