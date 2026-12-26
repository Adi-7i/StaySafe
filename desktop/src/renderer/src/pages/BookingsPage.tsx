import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Card, Chip, Separator, Skeleton, Switch, Tabs } from '@heroui/react'
import {
  ArrowRightLeft,
  CalendarPlus,
  CheckCircle2,
  CreditCard,
  LogIn,
  LogOut,
  Plus,
  Search,
  XCircle
} from 'lucide-react'
import type { BookingResponse, BookingSource, BookingStatus } from '@shared/types'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import {
  addDaysIsoDate,
  formatDateTime,
  formatMoney,
  isPositiveMoney,
  nightsBetween,
  normalizeMoneyInput,
  todayIsoDate
} from '@/lib/format'
import { ErrorBanner } from '@/components/ErrorBanner'
import { AllocationStatusChip, BookingStatusChip, PaymentTypeChip } from '@/components/StatusChips'
import { DialogFrame, fieldInputClass, fieldLabelClass } from '@/components/DialogFrame'

const PAGE_SIZE = 20

export function BookingsPage() {
  const { hasPermission } = useAuth()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const queryClient = useQueryClient()

  const [statusFilter, setStatusFilter] = useState<BookingStatus | ''>(
    (searchParams.get('status') as BookingStatus) || ''
  )
  const [reference, setReference] = useState('')
  const [offset, setOffset] = useState(0)

  const [selectedId, setSelectedId] = useState<string | null>(searchParams.get('selected'))
  const [createOpen, setCreateOpen] = useState(searchParams.get('new') === '1')

  // Action modals inside detail view
  const [actionMode, setActionMode] = useState<'none' | 'cancel' | 'checkout' | 'extend' | 'room'>('none')
  const [actionError, setActionError] = useState<unknown>(null)
  const [cancelReason, setCancelReason] = useState('')
  const [checkoutNotes, setCheckoutNotes] = useState('')
  const [overrideBalance, setOverrideBalance] = useState(false)
  const [newCheckOutDate, setNewCheckOutDate] = useState('')
  const [extendRate, setExtendRate] = useState('')
  const [changeRoomId, setChangeRoomId] = useState('')
  const [changeEffectiveDate, setChangeEffectiveDate] = useState('')
  const [changeReason, setChangeReason] = useState('')
  const [changeRate, setChangeRate] = useState('')

  // Create form state
  const [guestId, setGuestId] = useState('')
  const [roomId, setRoomId] = useState(searchParams.get('roomId') || '')
  const [source, setSource] = useState<BookingSource>('advance')
  const [checkInDate, setCheckInDate] = useState(searchParams.get('checkIn') || todayIsoDate())
  const [checkOutDate, setCheckOutDate] = useState(
    searchParams.get('checkOut') || addDaysIsoDate(todayIsoDate(), 1)
  )
  const [guestCount, setGuestCount] = useState('1')
  const [rateOverride, setRateOverride] = useState('')
  const [autoCheckIn, setAutoCheckIn] = useState(false)
  const [bookingNotes, setBookingNotes] = useState('')

  useEffect(() => {
    if (searchParams.get('new') === '1') {
      setCreateOpen(true)
      const rId = searchParams.get('roomId')
      const cIn = searchParams.get('checkIn')
      const cOut = searchParams.get('checkOut')
      if (rId) setRoomId(rId)
      if (cIn) setCheckInDate(cIn)
      if (cOut) setCheckOutDate(cOut)
    }
    const sel = searchParams.get('selected')
    if (sel) setSelectedId(sel)
  }, [searchParams])

  const bookingsQuery = useQuery({
    queryKey: ['bookings', statusFilter, reference, offset],
    queryFn: () =>
      api.bookings.list({
        status: statusFilter || undefined,
        reference: reference.trim() || undefined,
        limit: PAGE_SIZE,
        offset
      })
  })

  const roomsQuery = useQuery({
    queryKey: ['rooms', 'all-active'],
    queryFn: () => api.rooms.list({ is_active: true }),
    enabled: hasPermission('rooms:view')
  })

  const guestsQuery = useQuery({
    queryKey: ['guests', 'picker'],
    queryFn: () => api.guests.list({ limit: 100, offset: 0 }),
    enabled: createOpen && hasPermission('guests:view')
  })

  const detailQuery = useQuery({
    queryKey: ['booking', selectedId],
    queryFn: () => api.bookings.get(selectedId!),
    enabled: Boolean(selectedId)
  })

  const balanceQuery = useQuery({
    queryKey: ['balance', selectedId],
    queryFn: () => api.payments.balance(selectedId!),
    enabled: Boolean(selectedId) && hasPermission('payments:view')
  })

  const roomMap = useMemo(() => {
    const m = new Map<string, string>()
    for (const r of roomsQuery.data ?? []) {
      m.set(r.id, `Room ${r.room_number} (${r.room_type_name})`)
    }
    return m
  }, [roomsQuery.data])

  const invalidateBookingViews = () => {
    void queryClient.invalidateQueries({ queryKey: ['bookings'] })
    void queryClient.invalidateQueries({ queryKey: ['booking', selectedId] })
    void queryClient.invalidateQueries({ queryKey: ['balance', selectedId] })
    void queryClient.invalidateQueries({ queryKey: ['dashboard'] })
    void queryClient.invalidateQueries({ queryKey: ['availability'] })
    void queryClient.invalidateQueries({ queryKey: ['stays'] })
  }

  const createMutation = useMutation({
    mutationFn: () => {
      const normalizedOverride = rateOverride.trim() ? normalizeMoneyInput(rateOverride) : null
      if (rateOverride.trim() && !normalizedOverride) {
        throw new Error('Nightly rate override must be a valid decimal amount (e.g., 2500.00).')
      }
      return api.bookings.create({
        primary_guest_id: guestId,
        room_id: roomId,
        source,
        check_in_date: checkInDate,
        check_out_date: checkOutDate,
        guest_count: Number(guestCount),
        nightly_rate_override: normalizedOverride,
        auto_check_in: source === 'walk_in' && autoCheckIn,
        notes: bookingNotes.trim() || null
      })
    },
    onSuccess: (created) => {
      setCreateOpen(false)
      setSearchParams({})
      setSelectedId(created.id)
      setRateOverride('')
      setBookingNotes('')
      invalidateBookingViews()
    }
  })

  const simpleMutation = useMutation({
    mutationFn: async (fn: () => Promise<BookingResponse>) => fn(),
    onSuccess: () => {
      setActionMode('none')
      setActionError(null)
      invalidateBookingViews()
    },
    onError: (err) => setActionError(err)
  })

  const selected = detailQuery.data ?? null
  const activeAlloc = selected?.allocations.find((a) => a.status === 'reserved' || a.status === 'occupied')
  const outstanding = balanceQuery.data?.outstanding_balance ?? '0.00'
  const hasOutstanding = isPositiveMoney(outstanding)

  const openAction = (mode: typeof actionMode) => {
    setActionError(null)
    setActionMode(mode)
    if (mode === 'extend' && selected) {
      setNewCheckOutDate(addDaysIsoDate(selected.check_out_date, 1))
      setExtendRate('')
    }
    if (mode === 'room' && activeAlloc) {
      setChangeRoomId('')
      setChangeEffectiveDate(activeAlloc.start_date)
      setChangeReason('')
      setChangeRate('')
    }
    if (mode === 'checkout') {
      setCheckoutNotes('')
      setOverrideBalance(false)
    }
    if (mode === 'cancel') {
      setCancelReason('')
    }
  }

  const handleCreateSubmit = (e: FormEvent) => {
    e.preventDefault()
    createMutation.mutate()
  }

  const total = bookingsQuery.data?.total ?? 0

  return (
    <div className="space-y-5">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="relative w-60">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
            <input
              type="search"
              value={reference}
              onChange={(e) => {
                setReference(e.target.value)
                setOffset(0)
              }}
              placeholder="Search reference..."
              className={`${fieldInputClass} pl-9`}
            />
          </div>
          <select
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value as BookingStatus | '')
              setOffset(0)
            }}
            className={`${fieldInputClass} w-44`}
          >
            <option value="">All statuses</option>
            <option value="pending">Pending</option>
            <option value="confirmed">Confirmed</option>
            <option value="checked_in">Checked In</option>
            <option value="checked_out">Checked Out</option>
            <option value="cancelled">Cancelled</option>
            <option value="no_show">No Show</option>
          </select>
        </div>

        {hasPermission('bookings:create') && (
          <Button
            size="sm"
            variant="primary"
            onPress={() => {
              createMutation.reset()
              setCreateOpen(true)
            }}
          >
            <Plus className="h-4 w-4" /> New Booking
          </Button>
        )}
      </div>

      <ErrorBanner error={bookingsQuery.error} />

      {/* Table */}
      <Card>
        <Card.Content className="overflow-x-auto p-0">
          {bookingsQuery.isLoading ? (
            <div className="space-y-2 p-4">
              <Skeleton className="h-10 rounded-lg" />
              <Skeleton className="h-10 rounded-lg" />
              <Skeleton className="h-10 rounded-lg" />
            </div>
          ) : !bookingsQuery.data?.items.length ? (
            <p className="p-8 text-center text-sm text-muted">No bookings found.</p>
          ) : (
            <table className="w-full text-left text-sm">
              <thead className="border-b border-separator bg-default/30 text-xs uppercase text-muted">
                <tr>
                  <th className="px-4 py-3 font-medium">Reference</th>
                  <th className="px-4 py-3 font-medium">Primary Guest</th>
                  <th className="px-4 py-3 font-medium">Stay Window</th>
                  <th className="px-4 py-3 font-medium">Source</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 text-right font-medium">Expected</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-separator">
                {bookingsQuery.data.items.map((b) => (
                  <tr
                    key={b.id}
                    onClick={() => setSelectedId(b.id)}
                    className="cursor-pointer transition-colors hover:bg-default/30"
                  >
                    <td className="px-4 py-3 font-mono text-xs font-semibold">
                      {b.booking_reference}
                    </td>
                    <td className="px-4 py-3">
                      {b.occupants.find((o) => o.is_primary)?.full_name ??
                        b.occupants[0]?.full_name ??
                        '—'}
                    </td>
                    <td className="px-4 py-3 text-xs text-muted tabular-nums">
                      {b.check_in_date} → {b.check_out_date} (
                      {nightsBetween(b.check_in_date, b.check_out_date)}n)
                    </td>
                    <td className="px-4 py-3">
                      <Chip size="sm" variant="soft">
                        {b.source === 'walk_in' ? 'Walk-in' : 'Advance'}
                      </Chip>
                    </td>
                    <td className="px-4 py-3">
                      <BookingStatusChip status={b.status} />
                    </td>
                    <td className="px-4 py-3 text-right font-medium tabular-nums">
                      {formatMoney(b.expected_amount)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card.Content>
      </Card>

      {total > PAGE_SIZE && (
        <div className="flex items-center justify-between text-xs text-muted">
          <span>
            Showing {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}
          </span>
          <div className="flex gap-2">
            <Button
              size="sm"
              variant="secondary"
              isDisabled={offset === 0}
              onPress={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
            >
              Previous
            </Button>
            <Button
              size="sm"
              variant="secondary"
              isDisabled={offset + PAGE_SIZE >= total}
              onPress={() => setOffset(offset + PAGE_SIZE)}
            >
              Next
            </Button>
          </div>
        </div>
      )}

      {/* Booking Detail Modal */}
      <DialogFrame
        isOpen={Boolean(selectedId)}
        onOpenChange={(open) => {
          if (!open) {
            setSelectedId(null)
            setActionMode('none')
            setActionError(null)
          }
        }}
        title={selected ? `Booking ${selected.booking_reference}` : 'Loading booking...'}
        size="lg"
      >
        <ErrorBanner error={detailQuery.error || actionError} />
        {detailQuery.isLoading || !selected ? (
          <Skeleton className="h-40 rounded-xl" />
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <BookingStatusChip status={selected.status} />
                <Chip size="sm" variant="soft">
                  {selected.source === 'walk_in' ? 'Walk-in' : 'Advance'}
                </Chip>
                <span className="text-xs text-muted tabular-nums">
                  {selected.check_in_date} → {selected.check_out_date} (
                  {nightsBetween(selected.check_in_date, selected.check_out_date)} nights)
                </span>
              </div>
              <div className="text-right">
                <div className="text-xs text-muted">Expected</div>
                <div className="text-lg font-semibold tabular-nums">
                  {formatMoney(selected.expected_amount)}
                </div>
              </div>
            </div>

            {/* Lifecycle Action Bar */}
            <div className="flex flex-wrap gap-2">
              {selected.status === 'pending' && hasPermission('bookings:manage') && (
                <Button
                  size="sm"
                  variant="secondary"
                  isDisabled={simpleMutation.isPending}
                  onPress={() => simpleMutation.mutate(() => api.bookings.confirm(selected.id))}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" /> Confirm
                </Button>
              )}
              {(selected.status === 'pending' || selected.status === 'confirmed') &&
                hasPermission('stays:check_in') && (
                  <Button
                    size="sm"
                    variant="primary"
                    isDisabled={simpleMutation.isPending}
                    onPress={() =>
                      simpleMutation.mutate(() => api.bookings.checkIn(selected.id, {}))
                    }
                  >
                    <LogIn className="h-3.5 w-3.5" /> Check In
                  </Button>
                )}
              {selected.status === 'checked_in' && hasPermission('stays:check_out') && (
                <Button size="sm" variant="primary" onPress={() => openAction('checkout')}>
                  <LogOut className="h-3.5 w-3.5" /> Check Out
                </Button>
              )}
              {(selected.status === 'confirmed' || selected.status === 'checked_in') &&
                hasPermission('stays:extend') && (
                  <Button size="sm" variant="outline" onPress={() => openAction('extend')}>
                    <CalendarPlus className="h-3.5 w-3.5" /> Extend
                  </Button>
                )}
              {(selected.status === 'pending' ||
                selected.status === 'confirmed' ||
                selected.status === 'checked_in') &&
                hasPermission('stays:room_change') && (
                  <Button size="sm" variant="outline" onPress={() => openAction('room')}>
                    <ArrowRightLeft className="h-3.5 w-3.5" /> Change Room
                  </Button>
                )}
              {hasPermission('payments:view') && (
                <Button
                  size="sm"
                  variant="secondary"
                  onPress={() => navigate(`/payments?bookingId=${selected.id}`)}
                >
                  <CreditCard className="h-3.5 w-3.5" /> Payments
                </Button>
              )}
              {(selected.status === 'pending' || selected.status === 'confirmed') &&
                hasPermission('bookings:cancel') && (
                  <Button size="sm" variant="danger-soft" onPress={() => openAction('cancel')}>
                    <XCircle className="h-3.5 w-3.5" /> Cancel
                  </Button>
                )}
            </div>

            {/* Inline Action Panel */}
            {actionMode === 'cancel' && (
              <div className="space-y-2 rounded-xl border border-danger/40 bg-danger-soft/30 p-3.5">
                <label className={fieldLabelClass}>Cancellation reason *</label>
                <input
                  value={cancelReason}
                  onChange={(e) => setCancelReason(e.target.value)}
                  placeholder="Guest requested cancellation..."
                  className={fieldInputClass}
                />
                <div className="flex justify-end gap-2">
                  <Button size="sm" variant="ghost" onPress={() => setActionMode('none')}>
                    Close
                  </Button>
                  <Button
                    size="sm"
                    variant="danger"
                    isDisabled={cancelReason.trim().length < 2 || simpleMutation.isPending}
                    onPress={() =>
                      simpleMutation.mutate(() =>
                        api.bookings.cancel(selected.id, { reason: cancelReason.trim() })
                      )
                    }
                  >
                    Confirm Cancel
                  </Button>
                </div>
              </div>
            )}

            {actionMode === 'checkout' && (
              <div className="space-y-3 rounded-xl border border-separator bg-default/30 p-3.5">
                {hasOutstanding && (
                  <div className="text-xs font-medium text-warning">
                    Outstanding balance: {formatMoney(outstanding)}. Settling before checkout is
                    recommended.
                  </div>
                )}
                <div>
                  <label className={fieldLabelClass}>Checkout notes (optional)</label>
                  <input
                    value={checkoutNotes}
                    onChange={(e) => setCheckoutNotes(e.target.value)}
                    className={fieldInputClass}
                  />
                </div>
                {hasOutstanding && hasPermission('stays:force_check_out') && (
                  <div className="flex items-center gap-2 text-xs">
                    <Switch isSelected={overrideBalance} onChange={setOverrideBalance}>
                      <Switch.Control>
                        <Switch.Thumb />
                      </Switch.Control>
                    </Switch>
                    <span>Override outstanding balance check (authorized)</span>
                  </div>
                )}
                <div className="flex justify-end gap-2">
                  <Button size="sm" variant="ghost" onPress={() => setActionMode('none')}>
                    Close
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    isDisabled={simpleMutation.isPending}
                    onPress={() =>
                      simpleMutation.mutate(() =>
                        api.bookings.checkOut(selected.id, {
                          notes: checkoutNotes.trim() || null,
                          override_balance_check: overrideBalance
                        })
                      )
                    }
                  >
                    Complete Check-Out
                  </Button>
                </div>
              </div>
            )}

            {actionMode === 'extend' && (
              <div className="space-y-3 rounded-xl border border-separator bg-default/30 p-3.5">
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className={fieldLabelClass}>New check-out date *</label>
                    <input
                      type="date"
                      value={newCheckOutDate}
                      onChange={(e) => setNewCheckOutDate(e.target.value)}
                      className={fieldInputClass}
                    />
                  </div>
                  {hasPermission('bookings:override_rate') && (
                    <div>
                      <label className={fieldLabelClass}>Extension rate override</label>
                      <input
                        value={extendRate}
                        onChange={(e) => setExtendRate(e.target.value)}
                        placeholder={selected.agreed_nightly_rate}
                        className={fieldInputClass}
                      />
                    </div>
                  )}
                </div>
                <div className="flex justify-end gap-2">
                  <Button size="sm" variant="ghost" onPress={() => setActionMode('none')}>
                    Close
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    isDisabled={!newCheckOutDate || simpleMutation.isPending}
                    onPress={() => {
                      const norm = extendRate.trim() ? normalizeMoneyInput(extendRate) : null
                      if (extendRate.trim() && !norm) {
                        setActionError(new Error('Invalid extension rate format.'))
                        return
                      }
                      simpleMutation.mutate(() =>
                        api.bookings.extend(selected.id, {
                          new_check_out_date: newCheckOutDate,
                          nightly_rate_override: norm
                        })
                      )
                    }}
                  >
                    Extend Stay
                  </Button>
                </div>
              </div>
            )}

            {actionMode === 'room' && (
              <div className="space-y-3 rounded-xl border border-separator bg-default/30 p-3.5">
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className={fieldLabelClass}>New room *</label>
                    <select
                      value={changeRoomId}
                      onChange={(e) => setChangeRoomId(e.target.value)}
                      className={fieldInputClass}
                    >
                      <option value="">Select room...</option>
                      {roomsQuery.data
                        ?.filter((r) => r.id !== activeAlloc?.room_id)
                        .map((r) => (
                          <option key={r.id} value={r.id}>
                            Room {r.room_number} ({r.room_type_name}, {r.operational_state})
                          </option>
                        ))}
                    </select>
                  </div>
                  <div>
                    <label className={fieldLabelClass}>Effective date *</label>
                    <input
                      type="date"
                      value={changeEffectiveDate}
                      onChange={(e) => setChangeEffectiveDate(e.target.value)}
                      className={fieldInputClass}
                    />
                  </div>
                </div>
                <div>
                  <label className={fieldLabelClass}>Reason *</label>
                  <input
                    value={changeReason}
                    onChange={(e) => setChangeReason(e.target.value)}
                    placeholder="Room upgrade, AC issue, etc."
                    className={fieldInputClass}
                  />
                </div>
                {hasPermission('bookings:override_rate') && (
                  <div>
                    <label className={fieldLabelClass}>New rate override (optional)</label>
                    <input
                      value={changeRate}
                      onChange={(e) => setChangeRate(e.target.value)}
                      placeholder="Leave blank to keep agreed rate"
                      className={fieldInputClass}
                    />
                  </div>
                )}
                <div className="flex justify-end gap-2">
                  <Button size="sm" variant="ghost" onPress={() => setActionMode('none')}>
                    Close
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    isDisabled={
                      !changeRoomId || changeReason.trim().length < 2 || simpleMutation.isPending
                    }
                    onPress={() => {
                      const norm = changeRate.trim() ? normalizeMoneyInput(changeRate) : null
                      if (changeRate.trim() && !norm) {
                        setActionError(new Error('Invalid rate format.'))
                        return
                      }
                      simpleMutation.mutate(() =>
                        api.bookings.changeRoom(selected.id, {
                          new_room_id: changeRoomId,
                          effective_date: changeEffectiveDate,
                          reason: changeReason.trim(),
                          nightly_rate_override: norm
                        })
                      )
                    }}
                  >
                    Apply Room Change
                  </Button>
                </div>
              </div>
            )}

            <Separator />

            <Tabs>
              <Tabs.ListContainer>
                <Tabs.List aria-label="Booking details tabs">
                  <Tabs.Tab id="allocations">
                    Allocations ({selected.allocations.length})
                    <Tabs.Indicator />
                  </Tabs.Tab>
                  <Tabs.Tab id="occupants">
                    Occupants ({selected.occupants.length})
                    <Tabs.Indicator />
                  </Tabs.Tab>
                  {hasPermission('payments:view') && (
                    <Tabs.Tab id="balance">
                      Balance & Ledger
                      <Tabs.Indicator />
                    </Tabs.Tab>
                  )}
                </Tabs.List>
              </Tabs.ListContainer>

              <Tabs.Panel id="allocations" className="pt-3">
                <div className="divide-y divide-separator rounded-lg border border-separator">
                  {selected.allocations.map((alloc) => (
                    <div key={alloc.id} className="flex items-center justify-between px-4 py-2.5">
                      <div>
                        <div className="text-sm font-medium">
                          {roomMap.get(alloc.room_id) ?? alloc.room_id}
                        </div>
                        <div className="text-xs text-muted tabular-nums">
                          {alloc.start_date} → {alloc.end_date} ·{' '}
                          {formatMoney(alloc.agreed_nightly_rate)}/nt
                        </div>
                        {alloc.release_reason && (
                          <div className="text-[11px] text-muted">
                            Released: {alloc.release_reason}
                          </div>
                        )}
                      </div>
                      <AllocationStatusChip status={alloc.status} />
                    </div>
                  ))}
                </div>
              </Tabs.Panel>

              <Tabs.Panel id="occupants" className="pt-3">
                <div className="divide-y divide-separator rounded-lg border border-separator">
                  {selected.occupants.map((occ) => (
                    <div key={occ.id} className="flex items-center justify-between px-4 py-2.5">
                      <span className="text-sm">{occ.full_name}</span>
                      {occ.is_primary && (
                        <Chip size="sm" variant="soft" color="accent">
                          Primary
                        </Chip>
                      )}
                    </div>
                  ))}
                </div>
                {selected.stay && (
                  <div className="mt-3 rounded-lg bg-default/30 px-4 py-2.5 text-xs text-muted">
                    Checked in: {formatDateTime(selected.stay.actual_check_in_at)}
                    {selected.stay.actual_check_out_at
                      ? ` · Checked out: ${formatDateTime(selected.stay.actual_check_out_at)}`
                      : ''}
                  </div>
                )}
              </Tabs.Panel>

              {hasPermission('payments:view') && (
                <Tabs.Panel id="balance" className="space-y-3 pt-3">
                  {balanceQuery.isLoading ? (
                    <Skeleton className="h-24 rounded-lg" />
                  ) : balanceQuery.data ? (
                    <>
                      <div className="grid grid-cols-3 gap-3">
                        <div className="rounded-lg border border-separator p-3">
                          <div className="text-[11px] text-muted">Net Paid</div>
                          <div className="text-sm font-semibold tabular-nums">
                            {formatMoney(balanceQuery.data.net_paid)}
                          </div>
                        </div>
                        <div className="rounded-lg border border-separator p-3">
                          <div className="text-[11px] text-muted">Refunded</div>
                          <div className="text-sm font-semibold tabular-nums">
                            {formatMoney(balanceQuery.data.total_refunded)}
                          </div>
                        </div>
                        <div className="rounded-lg border border-separator p-3">
                          <div className="text-[11px] text-muted">Outstanding</div>
                          <div className="text-sm font-semibold tabular-nums">
                            {formatMoney(balanceQuery.data.outstanding_balance)}
                          </div>
                        </div>
                      </div>
                      {!balanceQuery.data.payments.length ? (
                        <p className="text-xs text-muted">No payments recorded yet.</p>
                      ) : (
                        <div className="divide-y divide-separator rounded-lg border border-separator">
                          {balanceQuery.data.payments.map((p) => (
                            <div key={p.id} className="flex items-center justify-between px-4 py-2 text-xs">
                              <div className="flex items-center gap-2">
                                <PaymentTypeChip type={p.payment_type} />
                                <span className="uppercase text-muted">{p.method}</span>
                                <span className="text-muted">{formatDateTime(p.occurred_at)}</span>
                              </div>
                              <span className="font-semibold tabular-nums">
                                {formatMoney(p.amount)}
                              </span>
                            </div>
                          ))}
                        </div>
                      )}
                    </>
                  ) : null}
                </Tabs.Panel>
              )}
            </Tabs>
          </div>
        )}
      </DialogFrame>

      {/* Create Booking Modal */}
      <DialogFrame
        isOpen={createOpen}
        onOpenChange={(open) => {
          setCreateOpen(open)
          if (!open && searchParams.get('new')) setSearchParams({})
        }}
        title="New Reservation / Walk-In"
        size="md"
        footer={
          <>
            <Button variant="ghost" onPress={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              type="submit"
              form="booking-create-form"
              isDisabled={createMutation.isPending || !guestId || !roomId}
            >
              {createMutation.isPending ? 'Creating...' : 'Create Booking'}
            </Button>
          </>
        }
      >
        <ErrorBanner error={createMutation.error} />
        <form id="booking-create-form" onSubmit={handleCreateSubmit} className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="bk-source" className={fieldLabelClass}>
                Source
              </label>
              <select
                id="bk-source"
                value={source}
                onChange={(e) => {
                  const next = e.target.value as BookingSource
                  setSource(next)
                  if (next !== 'walk_in') setAutoCheckIn(false)
                }}
                className={fieldInputClass}
              >
                <option value="advance">Advance Reservation</option>
                <option value="walk_in">Walk-In</option>
              </select>
            </div>
            <div>
              <label htmlFor="bk-guests-count" className={fieldLabelClass}>
                Guest count
              </label>
              <input
                id="bk-guests-count"
                type="number"
                min={1}
                max={20}
                required
                value={guestCount}
                onChange={(e) => setGuestCount(e.target.value)}
                className={fieldInputClass}
              />
            </div>
          </div>

          <div>
            <label htmlFor="bk-guest" className={fieldLabelClass}>
              Primary Guest *
            </label>
            <select
              id="bk-guest"
              required
              value={guestId}
              onChange={(e) => setGuestId(e.target.value)}
              className={fieldInputClass}
            >
              <option value="">Select guest...</option>
              {guestsQuery.data?.items.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.full_name} {g.phone ? `(${g.phone})` : ''}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="bk-room" className={fieldLabelClass}>
              Room *
            </label>
            <select
              id="bk-room"
              required
              value={roomId}
              onChange={(e) => setRoomId(e.target.value)}
              className={fieldInputClass}
            >
              <option value="">Select room...</option>
              {roomsQuery.data?.map((r) => (
                <option key={r.id} value={r.id}>
                  Room {r.room_number} — {r.room_type_name} ({formatMoney(r.effective_base_rate)}/nt,{' '}
                  {r.operational_state})
                </option>
              ))}
            </select>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="bk-in" className={fieldLabelClass}>
                Check-in date *
              </label>
              <input
                id="bk-in"
                type="date"
                required
                value={checkInDate}
                onChange={(e) => setCheckInDate(e.target.value)}
                className={fieldInputClass}
              />
            </div>
            <div>
              <label htmlFor="bk-out" className={fieldLabelClass}>
                Check-out date *
              </label>
              <input
                id="bk-out"
                type="date"
                required
                value={checkOutDate}
                onChange={(e) => setCheckOutDate(e.target.value)}
                className={fieldInputClass}
              />
            </div>
          </div>

          {hasPermission('bookings:override_rate') && (
            <div>
              <label htmlFor="bk-rate" className={fieldLabelClass}>
                Nightly rate override (optional, decimal string)
              </label>
              <input
                id="bk-rate"
                value={rateOverride}
                onChange={(e) => setRateOverride(e.target.value)}
                placeholder="e.g. 2500.00"
                className={fieldInputClass}
              />
            </div>
          )}

          {source === 'walk_in' && (
            <div className="flex items-center gap-2 text-xs">
              <Switch isSelected={autoCheckIn} onChange={setAutoCheckIn}>
                <Switch.Control>
                  <Switch.Thumb />
                </Switch.Control>
              </Switch>
              <span>Check in immediately upon creation (requires room operational state = ready)</span>
            </div>
          )}

          <div>
            <label htmlFor="bk-notes" className={fieldLabelClass}>
              Notes
            </label>
            <textarea
              id="bk-notes"
              rows={2}
              value={bookingNotes}
              onChange={(e) => setBookingNotes(e.target.value)}
              className={fieldInputClass}
            />
          </div>
        </form>
      </DialogFrame>
    </div>
  )
}
