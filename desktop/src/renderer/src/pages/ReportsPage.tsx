import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Card, Skeleton, Tabs } from '@heroui/react'
import { api } from '@/lib/api'
import { addDaysIsoDate, formatMoney, todayIsoDate } from '@/lib/format'
import { ErrorBanner } from '@/components/ErrorBanner'
import { BookingStatusChip } from '@/components/StatusChips'
import { fieldInputClass, fieldLabelClass } from '@/components/DialogFrame'
import {
  DonutBreakdownChart,
  ProgressMeterBar,
  RadialGaugeChart,
  RoundedColumnChart
} from '@/components/charts/ChartPrimitives'

export function ReportsPage() {
  const navigate = useNavigate()
  const [dailyDate, setDailyDate] = useState(todayIsoDate())
  const [occFrom, setOccFrom] = useState(addDaysIsoDate(todayIsoDate(), -7))
  const [occTo, setOccTo] = useState(todayIsoDate())

  const dailyQuery = useQuery({
    queryKey: ['reports', 'daily', dailyDate],
    queryFn: () => api.reports.daily(dailyDate)
  })

  const pendingQuery = useQuery({
    queryKey: ['reports', 'pending-balances'],
    queryFn: () => api.reports.pendingBalances()
  })

  const validOccRange = occTo > occFrom
  const occQuery = useQuery({
    queryKey: ['reports', 'occupancy', occFrom, occTo],
    queryFn: () => api.reports.occupancy(occFrom, occTo),
    enabled: validOccRange
  })

  return (
    <Tabs>
      <Tabs.ListContainer>
        <Tabs.List aria-label="Reports tabs">
          <Tabs.Tab id="daily">
            Daily Report
            <Tabs.Indicator />
          </Tabs.Tab>
          <Tabs.Tab id="pending">
            Pending Balances
            <Tabs.Indicator />
          </Tabs.Tab>
          <Tabs.Tab id="occupancy">
            Occupancy Summary
            <Tabs.Indicator />
          </Tabs.Tab>
        </Tabs.List>
      </Tabs.ListContainer>

      <Tabs.Panel id="daily" className="space-y-4 pt-4">
        <div className="max-w-xs">
          <label htmlFor="rep-daily-date" className={fieldLabelClass}>
            Report date (hotel timezone)
          </label>
          <input
            id="rep-daily-date"
            type="date"
            value={dailyDate}
            onChange={(e) => setDailyDate(e.target.value)}
            className={fieldInputClass}
          />
        </div>
        <ErrorBanner error={dailyQuery.error} />
        {dailyQuery.isLoading ? (
          <Skeleton className="h-40 rounded-xl" />
        ) : dailyQuery.data ? (
          <>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <Metric label="Check-Ins" value={String(dailyQuery.data.check_ins_count)} />
              <Metric label="Check-Outs" value={String(dailyQuery.data.check_outs_count)} />
              <Metric label="Total Collected" value={formatMoney(dailyQuery.data.total_collected)} />
              <Metric label="Net Collections" value={formatMoney(dailyQuery.data.net_collections)} />
            </div>
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <Card>
                <Card.Header>
                  <Card.Title className="text-sm">Payment Method Mix</Card.Title>
                  <Card.Description>Net collections share across channels</Card.Description>
                </Card.Header>
                <Card.Content>
                  <DonutBreakdownChart
                    centerLabel="Net Total"
                    centerValue={formatMoney(dailyQuery.data.net_collections)}
                    segments={dailyQuery.data.collections_by_method.map((row) => ({
                      id: row.method,
                      label: row.method.toUpperCase(),
                      value: Math.max(0, Number(row.net)),
                      formattedValue: formatMoney(row.net),
                      color:
                        row.method === 'upi'
                          ? '#2563eb'
                          : row.method === 'cash'
                            ? '#16a34a'
                            : '#f59e0b'
                    }))}
                  />
                </Card.Content>
              </Card>

              <Card>
                <Card.Header>
                  <Card.Title className="text-sm">Collections by Method</Card.Title>
                  <Card.Description>Timezone: {dailyQuery.data.timezone}</Card.Description>
                </Card.Header>
                <Card.Content className="p-0">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-separator bg-default/30 text-xs uppercase text-muted">
                      <tr>
                        <th className="px-4 py-3 font-medium">Method</th>
                        <th className="px-4 py-3 text-right font-medium">Collected</th>
                        <th className="px-4 py-3 text-right font-medium">Refunded</th>
                        <th className="px-4 py-3 text-right font-medium">Net</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-separator">
                      {dailyQuery.data.collections_by_method.map((row) => (
                        <tr key={row.method}>
                          <td className="px-4 py-3 font-medium uppercase">{row.method}</td>
                          <td className="px-4 py-3 text-right tabular-nums">
                            {formatMoney(row.collected)}
                          </td>
                          <td className="px-4 py-3 text-right tabular-nums">
                            {formatMoney(row.refunded)}
                          </td>
                          <td className="px-4 py-3 text-right font-semibold tabular-nums">
                            {formatMoney(row.net)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </Card.Content>
              </Card>
            </div>
          </>
        ) : null}
      </Tabs.Panel>

      <Tabs.Panel id="pending" className="space-y-4 pt-4">
        <ErrorBanner error={pendingQuery.error} />
        {pendingQuery.isLoading ? (
          <Skeleton className="h-40 rounded-xl" />
        ) : pendingQuery.data ? (
          <>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Metric
                label="Total Outstanding Balance"
                value={formatMoney(pendingQuery.data.total_outstanding)}
              />
              <Metric
                label="Bookings With Balance"
                value={String(pendingQuery.data.bookings_count)}
              />
            </div>
            <Card>
              <Card.Content className="overflow-x-auto p-0">
                {!pendingQuery.data.items.length ? (
                  <p className="p-8 text-center text-sm text-muted">
                    No pending balances across active bookings.
                  </p>
                ) : (
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-separator bg-default/30 text-xs uppercase text-muted">
                      <tr>
                        <th className="px-4 py-3 font-medium">Reference</th>
                        <th className="px-4 py-3 font-medium">Stay</th>
                        <th className="px-4 py-3 font-medium">Status</th>
                        <th className="px-4 py-3 text-right font-medium">Expected</th>
                        <th className="px-4 py-3 text-right font-medium">Net Paid</th>
                        <th className="px-4 py-3 font-medium">Settlement</th>
                        <th className="px-4 py-3 text-right font-medium">Outstanding</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-separator">
                      {pendingQuery.data.items.map((item) => (
                        <tr
                          key={item.booking_id}
                          onClick={() => navigate(`/bookings?selected=${item.booking_id}`)}
                          className="cursor-pointer hover:bg-default/20"
                        >
                          <td className="px-4 py-3 font-mono text-xs font-semibold">
                            {item.booking_reference}
                          </td>
                          <td className="px-4 py-3 text-xs text-muted tabular-nums">
                            {item.check_in_date} → {item.check_out_date}
                          </td>
                          <td className="px-4 py-3">
                            <BookingStatusChip status={item.status} />
                          </td>
                          <td className="px-4 py-3 text-right tabular-nums">
                            {formatMoney(item.expected_amount)}
                          </td>
                          <td className="px-4 py-3 text-right tabular-nums">
                            {formatMoney(item.net_paid)}
                          </td>
                          <td className="w-36 px-4 py-3">
                            <ProgressMeterBar
                              value={Number(item.net_paid)}
                              max={Number(item.expected_amount)}
                              color="#2563eb"
                            />
                          </td>
                          <td className="px-4 py-3 text-right font-semibold tabular-nums text-warning">
                            {formatMoney(item.outstanding_balance)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </Card.Content>
            </Card>
          </>
        ) : null}
      </Tabs.Panel>

      <Tabs.Panel id="occupancy" className="space-y-4 pt-4">
        <div className="flex flex-wrap gap-3">
          <div className="w-44">
            <label htmlFor="occ-from" className={fieldLabelClass}>
              From date
            </label>
            <input
              id="occ-from"
              type="date"
              value={occFrom}
              onChange={(e) => setOccFrom(e.target.value)}
              className={fieldInputClass}
            />
          </div>
          <div className="w-44">
            <label htmlFor="occ-to" className={fieldLabelClass}>
              To date
            </label>
            <input
              id="occ-to"
              type="date"
              value={occTo}
              onChange={(e) => setOccTo(e.target.value)}
              className={fieldInputClass}
            />
          </div>
        </div>
        {!validOccRange && (
          <p className="text-sm text-danger">To date must be strictly after from date.</p>
        )}
        <ErrorBanner error={occQuery.error} />
        {occQuery.isLoading ? (
          <Skeleton className="h-40 rounded-xl" />
        ) : occQuery.data ? (
          <>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <Metric label="Occupancy Rate" value={`${occQuery.data.occupancy_rate_percent}%`} />
              <Metric label="Active Rooms" value={String(occQuery.data.active_rooms)} />
              <Metric
                label="Room-Nights Booked"
                value={String(occQuery.data.total_room_nights_booked)}
              />
              <Metric
                label="Room-Nights Available"
                value={String(occQuery.data.total_room_nights_available)}
              />
            </div>
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
              <Card>
                <Card.Header>
                  <Card.Title className="text-sm">Occupancy Gauge</Card.Title>
                  <Card.Description>
                    {occQuery.data.from_date} → {occQuery.data.to_date}
                  </Card.Description>
                </Card.Header>
                <Card.Content className="flex items-center justify-center py-4">
                  <RadialGaugeChart
                    value={occQuery.data.total_room_nights_booked}
                    max={occQuery.data.total_room_nights_available}
                    label="Occupancy"
                    sublabel={`${occQuery.data.total_room_nights_booked} / ${occQuery.data.total_room_nights_available} room-nights`}
                    size={156}
                  />
                </Card.Content>
              </Card>

              <Card className="lg:col-span-2">
                <Card.Header>
                  <Card.Title className="text-sm">Bookings by Status</Card.Title>
                  <Card.Description>Volume distribution across the selected window</Card.Description>
                </Card.Header>
                <Card.Content>
                  <RoundedColumnChart
                    segments={Object.entries(occQuery.data.bookings_by_status).map(
                      ([status, count]) => ({
                        id: status,
                        label: status.replace('_', ' '),
                        value: count,
                        color:
                          status === 'checked_in'
                            ? '#16a34a'
                            : status === 'confirmed'
                              ? '#2563eb'
                              : status === 'pending'
                                ? '#d97706'
                                : status === 'cancelled' || status === 'no_show'
                                  ? '#dc2626'
                                  : '#64748b'
                      })
                    )}
                  />
                </Card.Content>
              </Card>
            </div>
          </>
        ) : null}
      </Tabs.Panel>
    </Tabs>
  )
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <Card>
      <Card.Content className="p-4">
        <div className="text-xs text-muted">{label}</div>
        <div className="mt-1 text-2xl font-semibold tabular-nums">{value}</div>
      </Card.Content>
    </Card>
  )
}
