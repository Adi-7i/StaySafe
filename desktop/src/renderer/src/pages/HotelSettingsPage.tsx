import { useEffect, useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Card, Chip, Tabs } from '@heroui/react'
import { Plus } from 'lucide-react'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { formatMoney, normalizeMoneyInput } from '@/lib/format'
import { ErrorBanner } from '@/components/ErrorBanner'
import { OperationalStateChip } from '@/components/StatusChips'
import { DialogFrame, fieldInputClass, fieldLabelClass } from '@/components/DialogFrame'

export function HotelSettingsPage() {
  const { hasPermission } = useAuth()
  const queryClient = useQueryClient()

  const canManageHotel = hasPermission('hotel:manage')
  const canManageRooms = hasPermission('rooms:manage')

  const hotelQuery = useQuery({ queryKey: ['hotel'], queryFn: () => api.hotel.get(), retry: false })
  const floorsQuery = useQuery({ queryKey: ['floors', 'all'], queryFn: () => api.floors.list(true) })
  const roomTypesQuery = useQuery({
    queryKey: ['room-types', 'all'],
    queryFn: () => api.roomTypes.list(true)
  })
  const roomsQuery = useQuery({ queryKey: ['rooms', 'all'], queryFn: () => api.rooms.list() })

  // Hotel profile state
  const [name, setName] = useState('')
  const [code, setCode] = useState('')
  const [timezone, setTimezone] = useState('UTC')
  const [currencyCode, setCurrencyCode] = useState('INR')
  const [address, setAddress] = useState('')
  const [phone, setPhone] = useState('')
  const [email, setEmail] = useState('')

  useEffect(() => {
    if (hotelQuery.data) {
      setName(hotelQuery.data.name)
      setCode(hotelQuery.data.code)
      setTimezone(hotelQuery.data.timezone)
      setCurrencyCode(hotelQuery.data.currency_code)
      setAddress(hotelQuery.data.address ?? '')
      setPhone(hotelQuery.data.contact_phone ?? '')
      setEmail(hotelQuery.data.contact_email ?? '')
    }
  }, [hotelQuery.data])

  const hotelMutation = useMutation({
    mutationFn: () =>
      api.hotel.upsert({
        name: name.trim(),
        code: code.trim().toUpperCase(),
        timezone: timezone.trim(),
        currency_code: currencyCode.trim().toUpperCase(),
        address: address.trim() || null,
        contact_phone: phone.trim() || null,
        contact_email: email.trim() || null
      }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ['hotel'] })
  })

  // Quick create modals
  const [floorOpen, setFloorOpen] = useState(false)
  const [floorNum, setFloorNum] = useState('1')
  const [floorName, setFloorName] = useState('')
  const floorMutation = useMutation({
    mutationFn: () => api.floors.create({ floor_number: Number(floorNum), name: floorName.trim() }),
    onSuccess: () => {
      setFloorOpen(false)
      setFloorName('')
      void queryClient.invalidateQueries({ queryKey: ['floors'] })
    }
  })

  const [rtOpen, setRtOpen] = useState(false)
  const [rtCode, setRtCode] = useState('')
  const [rtName, setRtName] = useState('')
  const [rtCap, setRtCap] = useState('2')
  const [rtRate, setRtRate] = useState('2000.00')
  const rtMutation = useMutation({
    mutationFn: () => {
      const rate = normalizeMoneyInput(rtRate)
      if (!rate) throw new Error('Base rate must be a valid decimal amount.')
      return api.roomTypes.create({
        code: rtCode.trim().toUpperCase(),
        name: rtName.trim(),
        max_occupancy: Number(rtCap),
        base_rate: rate
      })
    },
    onSuccess: () => {
      setRtOpen(false)
      setRtCode('')
      setRtName('')
      void queryClient.invalidateQueries({ queryKey: ['room-types'] })
    }
  })

  const [roomOpen, setRoomOpen] = useState(false)
  const [roomNumber, setRoomNumber] = useState('')
  const [roomFloorId, setRoomFloorId] = useState('')
  const [roomTypeId, setRoomTypeId] = useState('')
  const roomMutation = useMutation({
    mutationFn: () =>
      api.rooms.create({
        room_number: roomNumber.trim().toUpperCase(),
        floor_id: roomFloorId,
        room_type_id: roomTypeId
      }),
    onSuccess: () => {
      setRoomOpen(false)
      setRoomNumber('')
      void queryClient.invalidateQueries({ queryKey: ['rooms'] })
      void queryClient.invalidateQueries({ queryKey: ['availability'] })
    }
  })

  const handleHotelSubmit = (e: FormEvent) => {
    e.preventDefault()
    hotelMutation.mutate()
  }

  return (
    <Tabs>
      <Tabs.ListContainer>
        <Tabs.List aria-label="Hotel settings tabs">
          <Tabs.Tab id="profile">
            Hotel Profile
            <Tabs.Indicator />
          </Tabs.Tab>
          <Tabs.Tab id="floors">
            Floors ({floorsQuery.data?.length ?? 0})
            <Tabs.Indicator />
          </Tabs.Tab>
          <Tabs.Tab id="types">
            Room Types ({roomTypesQuery.data?.length ?? 0})
            <Tabs.Indicator />
          </Tabs.Tab>
          <Tabs.Tab id="rooms">
            Rooms ({roomsQuery.data?.length ?? 0})
            <Tabs.Indicator />
          </Tabs.Tab>
        </Tabs.List>
      </Tabs.ListContainer>

      <Tabs.Panel id="profile" className="pt-4">
        <Card className="max-w-2xl">
          <Card.Header>
            <Card.Title className="text-sm">Single-Hotel Configuration</Card.Title>
            <Card.Description>
              Enforced as a singleton record in PostgreSQL. Timezone controls report day bounds.
            </Card.Description>
          </Card.Header>
          <Card.Content className="space-y-4">
            <ErrorBanner error={hotelMutation.error} />
            <form onSubmit={handleHotelSubmit} className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className={fieldLabelClass}>Hotel Name *</label>
                  <input
                    required
                    disabled={!canManageHotel}
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    className={fieldInputClass}
                  />
                </div>
                <div>
                  <label className={fieldLabelClass}>Hotel Code *</label>
                  <input
                    required
                    disabled={!canManageHotel}
                    value={code}
                    onChange={(e) => setCode(e.target.value)}
                    className={fieldInputClass}
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className={fieldLabelClass}>IANA Timezone *</label>
                  <input
                    required
                    disabled={!canManageHotel}
                    value={timezone}
                    onChange={(e) => setTimezone(e.target.value)}
                    placeholder="Asia/Kolkata"
                    className={fieldInputClass}
                  />
                </div>
                <div>
                  <label className={fieldLabelClass}>Currency (ISO-4217) *</label>
                  <input
                    required
                    maxLength={3}
                    disabled={!canManageHotel}
                    value={currencyCode}
                    onChange={(e) => setCurrencyCode(e.target.value.toUpperCase())}
                    className={fieldInputClass}
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className={fieldLabelClass}>Contact Phone</label>
                  <input
                    disabled={!canManageHotel}
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    className={fieldInputClass}
                  />
                </div>
                <div>
                  <label className={fieldLabelClass}>Contact Email</label>
                  <input
                    type="email"
                    disabled={!canManageHotel}
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    className={fieldInputClass}
                  />
                </div>
              </div>
              <div>
                <label className={fieldLabelClass}>Address</label>
                <textarea
                  rows={2}
                  disabled={!canManageHotel}
                  value={address}
                  onChange={(e) => setAddress(e.target.value)}
                  className={fieldInputClass}
                />
              </div>
              {canManageHotel && (
                <div className="flex justify-end">
                  <Button type="submit" variant="primary" isDisabled={hotelMutation.isPending}>
                    {hotelMutation.isPending ? 'Saving...' : 'Save Hotel Profile'}
                  </Button>
                </div>
              )}
            </form>
          </Card.Content>
        </Card>
      </Tabs.Panel>

      <Tabs.Panel id="floors" className="space-y-4 pt-4">
        {canManageRooms && (
          <div className="flex justify-end">
            <Button size="sm" variant="primary" onPress={() => setFloorOpen(true)}>
              <Plus className="h-4 w-4" /> Add Floor
            </Button>
          </div>
        )}
        <Card>
          <Card.Content className="p-0">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-separator bg-default/30 text-xs uppercase text-muted">
                <tr>
                  <th className="px-4 py-3 font-medium">Number</th>
                  <th className="px-4 py-3 font-medium">Name</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-separator">
                {floorsQuery.data?.map((f) => (
                  <tr key={f.id}>
                    <td className="px-4 py-3 font-semibold tabular-nums">{f.floor_number}</td>
                    <td className="px-4 py-3">{f.name}</td>
                    <td className="px-4 py-3">
                      <Chip size="sm" variant="soft" color={f.is_active ? 'success' : 'default'}>
                        {f.is_active ? 'Active' : 'Inactive'}
                      </Chip>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card.Content>
        </Card>
      </Tabs.Panel>

      <Tabs.Panel id="types" className="space-y-4 pt-4">
        {canManageRooms && (
          <div className="flex justify-end">
            <Button size="sm" variant="primary" onPress={() => setRtOpen(true)}>
              <Plus className="h-4 w-4" /> Add Room Type
            </Button>
          </div>
        )}
        <Card>
          <Card.Content className="p-0">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-separator bg-default/30 text-xs uppercase text-muted">
                <tr>
                  <th className="px-4 py-3 font-medium">Code</th>
                  <th className="px-4 py-3 font-medium">Name</th>
                  <th className="px-4 py-3 font-medium">Max Guests</th>
                  <th className="px-4 py-3 text-right font-medium">Base Rate</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-separator">
                {roomTypesQuery.data?.map((rt) => (
                  <tr key={rt.id}>
                    <td className="px-4 py-3 font-mono text-xs font-semibold">{rt.code}</td>
                    <td className="px-4 py-3">{rt.name}</td>
                    <td className="px-4 py-3 tabular-nums">{rt.max_occupancy}</td>
                    <td className="px-4 py-3 text-right font-semibold tabular-nums">
                      {formatMoney(rt.base_rate)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card.Content>
        </Card>
      </Tabs.Panel>

      <Tabs.Panel id="rooms" className="space-y-4 pt-4">
        {canManageRooms && (
          <div className="flex justify-end">
            <Button size="sm" variant="primary" onPress={() => setRoomOpen(true)}>
              <Plus className="h-4 w-4" /> Add Room
            </Button>
          </div>
        )}
        <Card>
          <Card.Content className="overflow-x-auto p-0">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-separator bg-default/30 text-xs uppercase text-muted">
                <tr>
                  <th className="px-4 py-3 font-medium">Room</th>
                  <th className="px-4 py-3 font-medium">Floor</th>
                  <th className="px-4 py-3 font-medium">Type</th>
                  <th className="px-4 py-3 font-medium">Capacity</th>
                  <th className="px-4 py-3 font-medium">Operational State</th>
                  <th className="px-4 py-3 text-right font-medium">Rate</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-separator">
                {roomsQuery.data?.map((r) => (
                  <tr key={r.id}>
                    <td className="px-4 py-3 font-semibold tabular-nums">{r.room_number}</td>
                    <td className="px-4 py-3 text-muted">Floor {r.floor_number}</td>
                    <td className="px-4 py-3">{r.room_type_name}</td>
                    <td className="px-4 py-3 tabular-nums">{r.effective_capacity}</td>
                    <td className="px-4 py-3">
                      <OperationalStateChip state={r.operational_state} />
                    </td>
                    <td className="px-4 py-3 text-right font-semibold tabular-nums">
                      {formatMoney(r.effective_base_rate)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card.Content>
        </Card>
      </Tabs.Panel>

      {/* Modals */}
      <DialogFrame
        isOpen={floorOpen}
        onOpenChange={setFloorOpen}
        title="Add Floor"
        size="sm"
        footer={
          <>
            <Button variant="ghost" onPress={() => setFloorOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              isDisabled={floorMutation.isPending || !floorName.trim()}
              onPress={() => floorMutation.mutate()}
            >
              Create Floor
            </Button>
          </>
        }
      >
        <ErrorBanner error={floorMutation.error} />
        <div>
          <label className={fieldLabelClass}>Floor Number</label>
          <input
            type="number"
            value={floorNum}
            onChange={(e) => setFloorNum(e.target.value)}
            className={fieldInputClass}
          />
        </div>
        <div>
          <label className={fieldLabelClass}>Floor Name</label>
          <input
            value={floorName}
            onChange={(e) => setFloorName(e.target.value)}
            placeholder="First Floor"
            className={fieldInputClass}
          />
        </div>
      </DialogFrame>

      <DialogFrame
        isOpen={rtOpen}
        onOpenChange={setRtOpen}
        title="Add Room Type"
        size="sm"
        footer={
          <>
            <Button variant="ghost" onPress={() => setRtOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              isDisabled={rtMutation.isPending || !rtCode.trim() || !rtName.trim()}
              onPress={() => rtMutation.mutate()}
            >
              Create Room Type
            </Button>
          </>
        }
      >
        <ErrorBanner error={rtMutation.error} />
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className={fieldLabelClass}>Code</label>
            <input
              value={rtCode}
              onChange={(e) => setRtCode(e.target.value)}
              placeholder="DLX"
              className={fieldInputClass}
            />
          </div>
          <div>
            <label className={fieldLabelClass}>Max Occupancy</label>
            <input
              type="number"
              min={1}
              value={rtCap}
              onChange={(e) => setRtCap(e.target.value)}
              className={fieldInputClass}
            />
          </div>
        </div>
        <div>
          <label className={fieldLabelClass}>Name</label>
          <input
            value={rtName}
            onChange={(e) => setRtName(e.target.value)}
            placeholder="Deluxe Room"
            className={fieldInputClass}
          />
        </div>
        <div>
          <label className={fieldLabelClass}>Base Nightly Rate</label>
          <input
            value={rtRate}
            onChange={(e) => setRtRate(e.target.value)}
            className={fieldInputClass}
          />
        </div>
      </DialogFrame>

      <DialogFrame
        isOpen={roomOpen}
        onOpenChange={setRoomOpen}
        title="Add Room"
        size="sm"
        footer={
          <>
            <Button variant="ghost" onPress={() => setRoomOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              isDisabled={
                roomMutation.isPending || !roomNumber.trim() || !roomFloorId || !roomTypeId
              }
              onPress={() => roomMutation.mutate()}
            >
              Create Room
            </Button>
          </>
        }
      >
        <ErrorBanner error={roomMutation.error} />
        <div>
          <label className={fieldLabelClass}>Room Number</label>
          <input
            value={roomNumber}
            onChange={(e) => setRoomNumber(e.target.value)}
            placeholder="101"
            className={fieldInputClass}
          />
        </div>
        <div>
          <label className={fieldLabelClass}>Floor</label>
          <select
            value={roomFloorId}
            onChange={(e) => setRoomFloorId(e.target.value)}
            className={fieldInputClass}
          >
            <option value="">Select floor...</option>
            {floorsQuery.data?.map((f) => (
              <option key={f.id} value={f.id}>
                Floor {f.floor_number} — {f.name}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className={fieldLabelClass}>Room Type</label>
          <select
            value={roomTypeId}
            onChange={(e) => setRoomTypeId(e.target.value)}
            className={fieldInputClass}
          >
            <option value="">Select room type...</option>
            {roomTypesQuery.data?.map((rt) => (
              <option key={rt.id} value={rt.id}>
                {rt.name} ({rt.code})
              </option>
            ))}
          </select>
        </div>
      </DialogFrame>
    </Tabs>
  )
}
