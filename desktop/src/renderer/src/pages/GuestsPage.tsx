import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Card, Chip, Skeleton } from '@heroui/react'
import { Edit3, History, Plus, Search, ShieldAlert } from 'lucide-react'
import type { GuestIdType, GuestResponse } from '@shared/types'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { formatMoney } from '@/lib/format'
import { ErrorBanner } from '@/components/ErrorBanner'
import { BookingStatusChip } from '@/components/StatusChips'
import { DialogFrame, fieldInputClass, fieldLabelClass } from '@/components/DialogFrame'

const PAGE_SIZE = 20

export function GuestsPage() {
  const { hasPermission } = useAuth()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const [query, setQuery] = useState('')
  const [offset, setOffset] = useState(0)

  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState<GuestResponse | null>(null)
  const [historyGuest, setHistoryGuest] = useState<GuestResponse | null>(null)

  const [fullName, setFullName] = useState('')
  const [phone, setPhone] = useState('')
  const [email, setEmail] = useState('')
  const [idType, setIdType] = useState<GuestIdType | ''>('')
  const [idReference, setIdReference] = useState('')
  const [address, setAddress] = useState('')
  const [notes, setNotes] = useState('')

  const guestsQuery = useQuery({
    queryKey: ['guests', query, offset],
    queryFn: () => api.guests.list({ q: query.trim() || undefined, limit: PAGE_SIZE, offset })
  })

  const historyQuery = useQuery({
    queryKey: ['guest-bookings', historyGuest?.id],
    queryFn: () => api.guests.bookings(historyGuest!.id, { limit: 50 }),
    enabled: Boolean(historyGuest) && hasPermission('bookings:view')
  })

  const saveMutation = useMutation({
    mutationFn: () => {
      const payload = {
        full_name: fullName.trim(),
        phone: phone.trim() || null,
        email: email.trim() || null,
        id_type: idType || null,
        id_reference: idReference.trim() || null,
        address: address.trim() || null,
        notes: notes.trim() || null
      }
      if (editing) return api.guests.update(editing.id, payload)
      return api.guests.create(payload)
    },
    onSuccess: () => {
      setModalOpen(false)
      void queryClient.invalidateQueries({ queryKey: ['guests'] })
    }
  })

  const openCreate = () => {
    setEditing(null)
    setFullName('')
    setPhone('')
    setEmail('')
    setIdType('')
    setIdReference('')
    setAddress('')
    setNotes('')
    saveMutation.reset()
    setModalOpen(true)
  }

  const openEdit = (guest: GuestResponse) => {
    setEditing(guest)
    setFullName(guest.full_name)
    setPhone(guest.phone ?? '')
    setEmail(guest.email ?? '')
    setIdType(guest.id_type ?? '')
    setIdReference(guest.id_masked ? '' : (guest.id_reference ?? ''))
    setAddress(guest.address ?? '')
    setNotes(guest.notes ?? '')
    saveMutation.reset()
    setModalOpen(true)
  }

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    saveMutation.mutate()
  }

  const total = guestsQuery.data?.total ?? 0

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="relative w-full max-w-md">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
          <input
            type="search"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value)
              setOffset(0)
            }}
            placeholder="Search by name, phone, or email..."
            className={`${fieldInputClass} pl-9`}
          />
        </div>
        {hasPermission('guests:manage') && (
          <Button variant="primary" size="sm" onPress={openCreate}>
            <Plus className="h-4 w-4" /> Add Guest
          </Button>
        )}
      </div>

      {!hasPermission('guests:view_sensitive') && (
        <div className="flex items-center gap-2 rounded-lg border border-separator bg-default/30 px-3 py-2 text-xs text-muted">
          <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
          <span>Government ID references and addresses are masked based on your role permissions.</span>
        </div>
      )}

      <ErrorBanner error={guestsQuery.error} />

      <Card>
        <Card.Content className="overflow-x-auto p-0">
          {guestsQuery.isLoading ? (
            <div className="space-y-2 p-4">
              <Skeleton className="h-10 rounded-lg" />
              <Skeleton className="h-10 rounded-lg" />
              <Skeleton className="h-10 rounded-lg" />
            </div>
          ) : !guestsQuery.data?.items.length ? (
            <p className="p-8 text-center text-sm text-muted">No guest profiles found.</p>
          ) : (
            <table className="w-full text-left text-sm">
              <thead className="border-b border-separator bg-default/30 text-xs uppercase text-muted">
                <tr>
                  <th className="px-4 py-3 font-medium">Full Name</th>
                  <th className="px-4 py-3 font-medium">Phone</th>
                  <th className="px-4 py-3 font-medium">Email</th>
                  <th className="px-4 py-3 font-medium">ID Document</th>
                  <th className="px-4 py-3 text-right font-medium">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-separator">
                {guestsQuery.data.items.map((g) => (
                  <tr key={g.id} className="hover:bg-default/20">
                    <td className="px-4 py-3 font-medium">{g.full_name}</td>
                    <td className="px-4 py-3 text-muted tabular-nums">{g.phone ?? '—'}</td>
                    <td className="px-4 py-3 text-muted">{g.email ?? '—'}</td>
                    <td className="px-4 py-3">
                      {g.id_reference ? (
                        <div className="flex items-center gap-1.5">
                          <span className="font-mono text-xs">{g.id_reference}</span>
                          {g.id_masked && (
                            <Chip size="sm" variant="soft" color="warning">
                              Masked
                            </Chip>
                          )}
                        </div>
                      ) : (
                        <span className="text-muted">—</span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex justify-end gap-1.5">
                        {hasPermission('bookings:view') && (
                          <Button size="sm" variant="ghost" onPress={() => setHistoryGuest(g)}>
                            <History className="h-3.5 w-3.5" /> History
                          </Button>
                        )}
                        {hasPermission('guests:manage') && (
                          <Button size="sm" variant="secondary" onPress={() => openEdit(g)}>
                            <Edit3 className="h-3.5 w-3.5" /> Edit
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

      {/* Create/Edit Guest Modal */}
      <DialogFrame
        isOpen={modalOpen}
        onOpenChange={setModalOpen}
        title={editing ? 'Edit Guest Profile' : 'New Guest Profile'}
        footer={
          <>
            <Button variant="ghost" onPress={() => setModalOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              type="submit"
              form="guest-form"
              isDisabled={saveMutation.isPending}
            >
              {saveMutation.isPending ? 'Saving...' : 'Save Guest'}
            </Button>
          </>
        }
      >
        <ErrorBanner error={saveMutation.error} />
        <form id="guest-form" onSubmit={handleSubmit} className="space-y-3">
          <div>
            <label htmlFor="guest-name" className={fieldLabelClass}>
              Full name *
            </label>
            <input
              id="guest-name"
              required
              minLength={2}
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              className={fieldInputClass}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="guest-phone" className={fieldLabelClass}>
                Phone
              </label>
              <input
                id="guest-phone"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                className={fieldInputClass}
              />
            </div>
            <div>
              <label htmlFor="guest-email" className={fieldLabelClass}>
                Email
              </label>
              <input
                id="guest-email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className={fieldInputClass}
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="guest-id-type" className={fieldLabelClass}>
                ID Type
              </label>
              <select
                id="guest-id-type"
                value={idType}
                onChange={(e) => setIdType(e.target.value as GuestIdType | '')}
                className={fieldInputClass}
              >
                <option value="">None</option>
                <option value="passport">Passport</option>
                <option value="national_id">National ID</option>
                <option value="driving_license">Driving License</option>
                <option value="voter_id">Voter ID</option>
                <option value="other">Other</option>
              </select>
            </div>
            <div>
              <label htmlFor="guest-id-ref" className={fieldLabelClass}>
                ID Reference
              </label>
              <input
                id="guest-id-ref"
                value={idReference}
                onChange={(e) => setIdReference(e.target.value)}
                placeholder={editing?.id_masked ? 'Masked (leave blank to keep)' : ''}
                className={fieldInputClass}
              />
            </div>
          </div>
          <div>
            <label htmlFor="guest-address" className={fieldLabelClass}>
              Address
            </label>
            <textarea
              id="guest-address"
              rows={2}
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              className={fieldInputClass}
            />
          </div>
          <div>
            <label htmlFor="guest-notes" className={fieldLabelClass}>
              Notes
            </label>
            <textarea
              id="guest-notes"
              rows={2}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              className={fieldInputClass}
            />
          </div>
        </form>
      </DialogFrame>

      {/* Booking History Modal */}
      <DialogFrame
        isOpen={Boolean(historyGuest)}
        onOpenChange={(open) => !open && setHistoryGuest(null)}
        title={`Booking History — ${historyGuest?.full_name ?? ''}`}
        size="lg"
      >
        <ErrorBanner error={historyQuery.error} />
        {historyQuery.isLoading ? (
          <Skeleton className="h-24 rounded-lg" />
        ) : !historyQuery.data?.items.length ? (
          <p className="text-sm text-muted">No bookings recorded for this guest.</p>
        ) : (
          <div className="divide-y divide-separator rounded-lg border border-separator">
            {historyQuery.data.items.map((b) => (
              <button
                key={b.id}
                type="button"
                onClick={() => {
                  setHistoryGuest(null)
                  navigate(`/bookings?selected=${b.id}`)
                }}
                className="flex w-full items-center justify-between px-4 py-3 text-left hover:bg-default/30"
              >
                <div>
                  <div className="text-sm font-medium">{b.booking_reference}</div>
                  <div className="text-xs text-muted">
                    {b.check_in_date} → {b.check_out_date}
                  </div>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-xs font-semibold tabular-nums">
                    {formatMoney(b.expected_amount)}
                  </span>
                  <BookingStatusChip status={b.status} />
                </div>
              </button>
            ))}
          </div>
        )}
      </DialogFrame>
    </div>
  )
}
