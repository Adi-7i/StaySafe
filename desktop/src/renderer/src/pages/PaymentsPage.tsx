import { useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Card, Chip, Skeleton } from '@heroui/react'
import { CreditCard, RotateCcw, Undo2 } from 'lucide-react'
import type { PaymentMethod, PaymentResponse } from '@shared/types'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import {
  formatDateTime,
  formatMoney,
  generateIdempotencyKey,
  normalizeMoneyInput
} from '@/lib/format'
import { ErrorBanner } from '@/components/ErrorBanner'
import { PaymentTypeChip } from '@/components/StatusChips'
import { DialogFrame, fieldInputClass, fieldLabelClass } from '@/components/DialogFrame'
import { ProgressMeterBar } from '@/components/charts/ChartPrimitives'

export function PaymentsPage() {
  const { hasPermission } = useAuth()
  const [searchParams, setSearchParams] = useSearchParams()
  const queryClient = useQueryClient()

  const [selectedBookingId, setSelectedBookingId] = useState(searchParams.get('bookingId') || '')
  const [replayedNotice, setReplayedNotice] = useState(false)

  // Record payment modal
  const [payOpen, setPayOpen] = useState(false)
  const [payMethod, setPayMethod] = useState<PaymentMethod>('upi')
  const [payAmount, setPayAmount] = useState('')
  const [payRef, setPayRef] = useState('')
  const [payNotes, setPayNotes] = useState('')
  const [payIdemKey, setPayIdemKey] = useState('')

  // Refund / Reversal modal
  const [offsetTarget, setOffsetTarget] = useState<{
    mode: 'refund' | 'reverse'
    payment: PaymentResponse
  } | null>(null)
  const [offsetAmount, setOffsetAmount] = useState('')
  const [offsetReason, setOffsetReason] = useState('')
  const [offsetRef, setOffsetRef] = useState('')
  const [offsetIdemKey, setOffsetIdemKey] = useState('')

  const bookingsQuery = useQuery({
    queryKey: ['bookings', 'payment-picker'],
    queryFn: () => api.bookings.list({ limit: 100, offset: 0 }),
    enabled: hasPermission('bookings:view')
  })

  const balanceQuery = useQuery({
    queryKey: ['balance', selectedBookingId],
    queryFn: () => api.payments.balance(selectedBookingId),
    enabled: Boolean(selectedBookingId)
  })

  const recordMutation = useMutation({
    mutationFn: () => {
      const normalized = normalizeMoneyInput(payAmount)
      if (!normalized || normalized === '0.00') {
        throw new Error('Enter a valid positive decimal amount (e.g., 1500.00).')
      }
      return api.payments.record(
        {
          booking_id: selectedBookingId,
          method: payMethod,
          amount: normalized,
          reference_code: payRef.trim() || null,
          notes: payNotes.trim() || null
        },
        payIdemKey
      )
    },
    onSuccess: (res) => {
      setReplayedNotice(res.replayed)
      setPayOpen(false)
      setPayAmount('')
      setPayRef('')
      setPayNotes('')
      void queryClient.invalidateQueries({ queryKey: ['balance', selectedBookingId] })
      void queryClient.invalidateQueries({ queryKey: ['reports'] })
    }
  })

  const offsetMutation = useMutation({
    mutationFn: () => {
      if (!offsetTarget) throw new Error('No payment selected.')
      let normalized: string | null = null
      if (offsetTarget.mode === 'refund' && offsetAmount.trim()) {
        normalized = normalizeMoneyInput(offsetAmount)
        if (!normalized || normalized === '0.00') {
          throw new Error('Enter a valid positive decimal refund amount.')
        }
      }
      const payload = {
        amount: normalized,
        reason: offsetReason.trim(),
        reference_code: offsetRef.trim() || null
      }
      return offsetTarget.mode === 'refund'
        ? api.payments.refund(offsetTarget.payment.id, payload, offsetIdemKey)
        : api.payments.reverse(offsetTarget.payment.id, payload, offsetIdemKey)
    },
    onSuccess: (res) => {
      setReplayedNotice(res.replayed)
      setOffsetTarget(null)
      void queryClient.invalidateQueries({ queryKey: ['balance', selectedBookingId] })
      void queryClient.invalidateQueries({ queryKey: ['reports'] })
    }
  })

  const openPayModal = () => {
    setReplayedNotice(false)
    setPayIdemKey(generateIdempotencyKey())
    recordMutation.reset()
    setPayOpen(true)
  }

  const openOffsetModal = (mode: 'refund' | 'reverse', payment: PaymentResponse) => {
    setReplayedNotice(false)
    setOffsetTarget({ mode, payment })
    setOffsetAmount('')
    setOffsetReason('')
    setOffsetRef('')
    setOffsetIdemKey(generateIdempotencyKey())
    offsetMutation.reset()
  }

  const handleSelectBooking = (id: string) => {
    setSelectedBookingId(id)
    setReplayedNotice(false)
    setSearchParams(id ? { bookingId: id } : {})
  }

  const handlePaySubmit = (e: FormEvent) => {
    e.preventDefault()
    recordMutation.mutate()
  }

  const handleOffsetSubmit = (e: FormEvent) => {
    e.preventDefault()
    offsetMutation.mutate()
  }

  const balance = balanceQuery.data

  return (
    <div className="space-y-5">
      <Card>
        <Card.Content className="flex flex-wrap items-end justify-between gap-4 p-4">
          <div className="w-full max-w-md">
            <label htmlFor="pay-booking" className={fieldLabelClass}>
              Select Booking Ledger
            </label>
            <select
              id="pay-booking"
              value={selectedBookingId}
              onChange={(e) => handleSelectBooking(e.target.value)}
              className={fieldInputClass}
            >
              <option value="">Choose a booking...</option>
              {bookingsQuery.data?.items.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.booking_reference} —{' '}
                  {b.occupants[0]?.full_name ?? 'Guest'} ({b.status})
                </option>
              ))}
            </select>
          </div>

          {selectedBookingId && hasPermission('payments:record') && (
            <Button size="sm" variant="primary" onPress={openPayModal}>
              <CreditCard className="h-4 w-4" /> Record Payment
            </Button>
          )}
        </Card.Content>
      </Card>

      {replayedNotice && (
        <Alert status="accent">
          <Alert.Indicator />
          <Alert.Content>
            <Alert.Title>Idempotent Replay Detected</Alert.Title>
            <Alert.Description>
              The backend recognized the retry key and returned the original transaction without
              creating a duplicate ledger entry.
            </Alert.Description>
          </Alert.Content>
        </Alert>
      )}

      <ErrorBanner error={balanceQuery.error} />

      {!selectedBookingId ? (
        <Card>
          <Card.Content className="p-8 text-center text-sm text-muted">
            Select a booking above to inspect its immutable payment ledger and balance.
          </Card.Content>
        </Card>
      ) : balanceQuery.isLoading ? (
        <Skeleton className="h-44 rounded-xl" />
      ) : balance ? (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <SummaryCard label="Expected Amount" value={formatMoney(balance.expected_amount)} />
            <SummaryCard label="Total Paid" value={formatMoney(balance.total_paid)} />
            <SummaryCard label="Total Refunded / Reversed" value={formatMoney(balance.total_refunded)} />
            <SummaryCard label="Outstanding Balance" value={formatMoney(balance.outstanding_balance)} />
          </div>

          <Card>
            <Card.Content className="p-4">
              <ProgressMeterBar
                value={Number(balance.net_paid)}
                max={Number(balance.expected_amount)}
                label="Settlement progress (net paid vs expected)"
                rightLabel={`${formatMoney(balance.net_paid)} / ${formatMoney(balance.expected_amount)}`}
                color="#16a34a"
              />
            </Card.Content>
          </Card>

          <Card>
            <Card.Header>
              <Card.Title className="text-sm">Immutable Payment Ledger</Card.Title>
              <Card.Description>
                Entries are append-only; corrections are recorded as linked refund or reversal rows.
              </Card.Description>
            </Card.Header>
            <Card.Content className="overflow-x-auto p-0">
              {!balance.payments.length ? (
                <p className="p-8 text-center text-sm text-muted">No ledger entries yet.</p>
              ) : (
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-separator bg-default/30 text-xs uppercase text-muted">
                    <tr>
                      <th className="px-4 py-3 font-medium">Type</th>
                      <th className="px-4 py-3 font-medium">Method</th>
                      <th className="px-4 py-3 font-medium">Reference / Reason</th>
                      <th className="px-4 py-3 font-medium">Occurred</th>
                      <th className="px-4 py-3 text-right font-medium">Amount</th>
                      <th className="px-4 py-3 text-right font-medium">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-separator">
                    {balance.payments.map((p) => (
                      <tr key={p.id}>
                        <td className="px-4 py-3">
                          <PaymentTypeChip type={p.payment_type} />
                        </td>
                        <td className="px-4 py-3">
                          <Chip size="sm" variant="soft">
                            {p.method.toUpperCase()}
                          </Chip>
                        </td>
                        <td className="px-4 py-3 text-xs text-muted">
                          {p.reference_code ?? p.reason ?? p.notes ?? '—'}
                        </td>
                        <td className="px-4 py-3 text-xs text-muted tabular-nums">
                          {formatDateTime(p.occurred_at)}
                        </td>
                        <td className="px-4 py-3 text-right font-semibold tabular-nums">
                          {formatMoney(p.amount)}
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex justify-end gap-1.5">
                            {p.payment_type === 'payment' && hasPermission('payments:refund') && (
                              <Button
                                size="sm"
                                variant="secondary"
                                onPress={() => openOffsetModal('refund', p)}
                              >
                                <Undo2 className="h-3.5 w-3.5" /> Refund
                              </Button>
                            )}
                            {p.payment_type === 'payment' && hasPermission('payments:reverse') && (
                              <Button
                                size="sm"
                                variant="danger-soft"
                                onPress={() => openOffsetModal('reverse', p)}
                              >
                                <RotateCcw className="h-3.5 w-3.5" /> Reverse
                              </Button>
                            )}
                          </div>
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

      {/* Record Payment Modal */}
      <DialogFrame
        isOpen={payOpen}
        onOpenChange={setPayOpen}
        title="Record Payment"
        description={`Idempotency-Key: ${payIdemKey}`}
        size="sm"
        footer={
          <>
            <Button variant="ghost" onPress={() => setPayOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              type="submit"
              form="pay-form"
              isDisabled={recordMutation.isPending}
            >
              {recordMutation.isPending ? 'Recording...' : 'Submit Payment'}
            </Button>
          </>
        }
      >
        <ErrorBanner error={recordMutation.error} />
        <form id="pay-form" onSubmit={handlePaySubmit} className="space-y-3">
          <div>
            <label htmlFor="pay-method" className={fieldLabelClass}>
              Payment method
            </label>
            <select
              id="pay-method"
              value={payMethod}
              onChange={(e) => setPayMethod(e.target.value as PaymentMethod)}
              className={fieldInputClass}
            >
              <option value="upi">UPI</option>
              <option value="cash">Cash</option>
              <option value="card">Card</option>
            </select>
          </div>
          <div>
            <label htmlFor="pay-amount" className={fieldLabelClass}>
              Amount (exact decimal) *
            </label>
            <input
              id="pay-amount"
              required
              value={payAmount}
              onChange={(e) => setPayAmount(e.target.value)}
              placeholder="e.g. 1500.00"
              className={fieldInputClass}
            />
          </div>
          <div>
            <label htmlFor="pay-ref" className={fieldLabelClass}>
              Reference code (optional)
            </label>
            <input
              id="pay-ref"
              value={payRef}
              onChange={(e) => setPayRef(e.target.value)}
              placeholder="UPI UTR / card slip..."
              className={fieldInputClass}
            />
          </div>
          <div>
            <label htmlFor="pay-notes" className={fieldLabelClass}>
              Notes
            </label>
            <textarea
              id="pay-notes"
              rows={2}
              value={payNotes}
              onChange={(e) => setPayNotes(e.target.value)}
              className={fieldInputClass}
            />
          </div>
        </form>
      </DialogFrame>

      {/* Refund / Reversal Modal */}
      <DialogFrame
        isOpen={Boolean(offsetTarget)}
        onOpenChange={(open) => !open && setOffsetTarget(null)}
        title={offsetTarget?.mode === 'refund' ? 'Record Refund' : 'Record Full Reversal'}
        description={`Original payment: ${formatMoney(offsetTarget?.payment.amount)} · Idempotency-Key: ${offsetIdemKey}`}
        size="sm"
        footer={
          <>
            <Button variant="ghost" onPress={() => setOffsetTarget(null)}>
              Cancel
            </Button>
            <Button
              variant={offsetTarget?.mode === 'reverse' ? 'danger' : 'primary'}
              type="submit"
              form="offset-form"
              isDisabled={offsetMutation.isPending || offsetReason.trim().length < 2}
            >
              {offsetMutation.isPending
                ? 'Submitting...'
                : offsetTarget?.mode === 'refund'
                  ? 'Confirm Refund'
                  : 'Confirm Reversal'}
            </Button>
          </>
        }
      >
        <ErrorBanner error={offsetMutation.error} />
        <form id="offset-form" onSubmit={handleOffsetSubmit} className="space-y-3">
          {offsetTarget?.mode === 'refund' && (
            <div>
              <label htmlFor="offset-amount" className={fieldLabelClass}>
                Refund amount (leave blank for full remaining)
              </label>
              <input
                id="offset-amount"
                value={offsetAmount}
                onChange={(e) => setOffsetAmount(e.target.value)}
                placeholder="e.g. 500.00"
                className={fieldInputClass}
              />
            </div>
          )}
          <div>
            <label htmlFor="offset-reason" className={fieldLabelClass}>
              Reason *
            </label>
            <input
              id="offset-reason"
              required
              minLength={2}
              value={offsetReason}
              onChange={(e) => setOffsetReason(e.target.value)}
              placeholder="Duplicate charge, early departure..."
              className={fieldInputClass}
            />
          </div>
          <div>
            <label htmlFor="offset-ref" className={fieldLabelClass}>
              Reference code (optional)
            </label>
            <input
              id="offset-ref"
              value={offsetRef}
              onChange={(e) => setOffsetRef(e.target.value)}
              className={fieldInputClass}
            />
          </div>
        </form>
      </DialogFrame>
    </div>
  )
}

function SummaryCard({ label, value }: { label: string; value: string }) {
  return (
    <Card>
      <Card.Content className="p-4">
        <div className="text-xs text-muted">{label}</div>
        <div className="mt-1 text-xl font-semibold tabular-nums">{value}</div>
      </Card.Content>
    </Card>
  )
}
