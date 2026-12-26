import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Card, Chip, Skeleton, Switch } from '@heroui/react'
import { CalendarPlus, RefreshCw, Users, Wrench } from 'lucide-react'
import type { AvailableRoomItem, OperationalState } from '@shared/types'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { addDaysIsoDate, formatMoney, nightsBetween, todayIsoDate } from '@/lib/format'
import { ErrorBanner } from '@/components/ErrorBanner'
import { OperationalStateChip } from '@/components/StatusChips'
import { DialogFrame, fieldInputClass, fieldLabelClass } from '@/components/DialogFrame'

export function AvailabilityPage() {
  const { hasPermission } = useAuth()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const [checkIn, setCheckIn] = useState(todayIsoDate())
  const [checkOut, setCheckOut] = useState(addDaysIsoDate(todayIsoDate(), 1))
  const [floorId, setFloorId] = useState('')
  const [roomTypeId, setRoomTypeId] = useState('')
  const [minCapacity, setMinCapacity] = useState('')
  const [onlyReady, setOnlyReady] = useState(false)

  const [stateTarget, setStateTarget] = useState<AvailableRoomItem | null>(null)
  const [nextState, setNextState] = useState<OperationalState>('ready')
  const [stateNotes, setStateNotes] = useState('')

  const floorsQuery = useQuery({
    queryKey: ['floors'],
    queryFn: () => api.floors.list(false)
  })
  const roomTypesQuery = useQuery({
    queryKey: ['room-types'],
    queryFn: () => api.roomTypes.list(false)
  })

  const validRange = checkOut > checkIn
  const availabilityQuery = useQuery({
    queryKey: ['availability', checkIn, checkOut, floorId, roomTypeId, minCapacity, onlyReady],
    queryFn: () =>
      api.availability.check({
        check_in_date: checkIn,
        check_out_date: checkOut,
        floor_id: floorId || undefined,
        room_type_id: roomTypeId || undefined,
        min_capacity: minCapacity ? Number(minCapacity) : undefined,
        only_ready: onlyReady
      }),
    enabled: validRange
  })

  const stateMutation = useMutation({
    mutationFn: () =>
      api.rooms.updateState(stateTarget!.room_id, {
        operational_state: nextState,
        notes: stateNotes.trim() || null
      }),
    onSuccess: () => {
      setStateTarget(null)
      void queryClient.invalidateQueries({ queryKey: ['availability'] })
      void queryClient.invalidateQueries({ queryKey: ['dashboard'] })
      void queryClient.invalidateQueries({ queryKey: ['rooms'] })
    }
  })

  const openStateModal = (room: AvailableRoomItem) => {
    setStateTarget(room)
    setNextState(room.operational_state)
    setStateNotes('')
  }

  return (
    <div className="space-y-5">
      {/* Filters */}
      <Card>
        <Card.Content className="grid grid-cols-1 gap-4 p-4 sm:grid-cols-2 lg:grid-cols-6">
          <div>
            <label htmlFor="avail-in" className={fieldLabelClass}>
              Check-in date
            </label>
            <input
              id="avail-in"
              type="date"
              value={checkIn}
              onChange={(e) => setCheckIn(e.target.value)}
              className={fieldInputClass}
            />
          </div>
          <div>
            <label htmlFor="avail-out" className={fieldLabelClass}>
              Check-out date
            </label>
            <input
              id="avail-out"
              type="date"
              value={checkOut}
              onChange={(e) => setCheckOut(e.target.value)}
              className={fieldInputClass}
            />
          </div>
          <div>
            <label htmlFor="avail-floor" className={fieldLabelClass}>
              Floor
            </label>
            <select
              id="avail-floor"
              value={floorId}
              onChange={(e) => setFloorId(e.target.value)}
              className={fieldInputClass}
            >
              <option value="">All floors</option>
              {floorsQuery.data?.map((f) => (
                <option key={f.id} value={f.id}>
                  Floor {f.floor_number} — {f.name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="avail-type" className={fieldLabelClass}>
              Room type
            </label>
            <select
              id="avail-type"
              value={roomTypeId}
              onChange={(e) => setRoomTypeId(e.target.value)}
              className={fieldInputClass}
            >
              <option value="">All types</option>
              {roomTypesQuery.data?.map((rt) => (
                <option key={rt.id} value={rt.id}>
                  {rt.name} ({rt.code})
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="avail-cap" className={fieldLabelClass}>
              Min guests
            </label>
            <input
              id="avail-cap"
              type="number"
              min={1}
              max={20}
              value={minCapacity}
              onChange={(e) => setMinCapacity(e.target.value)}
              placeholder="Any"
              className={fieldInputClass}
            />
          </div>
          <div className="flex flex-col justify-between gap-2">
            <span className={fieldLabelClass}>Ready only</span>
            <div className="flex items-center justify-between">
              <Switch isSelected={onlyReady} onChange={setOnlyReady}>
                <Switch.Control>
                  <Switch.Thumb />
                </Switch.Control>
              </Switch>
              <Button
                size="sm"
                variant="secondary"
                isIconOnly
                aria-label="Refresh availability"
                onPress={() => void availabilityQuery.refetch()}
              >
                <RefreshCw className="h-3.5 w-3.5" />
              </Button>
            </div>
          </div>
        </Card.Content>
      </Card>

      {!validRange && (
        <p className="text-sm text-danger">Check-out date must be strictly after check-in date.</p>
      )}
      <ErrorBanner error={availabilityQuery.error || stateMutation.error} />

      {availabilityQuery.data && (
        <div className="flex items-center justify-between text-xs text-muted">
          <span>
            Showing {availabilityQuery.data.rooms.length} room(s) for{' '}
            <strong className="text-foreground">
              {nightsBetween(checkIn, checkOut)} night(s)
            </strong>{' '}
            [{checkIn}, {checkOut})
          </span>
          <span className="tabular-nums">
            <strong className="text-foreground">{availabilityQuery.data.available_count}</strong>{' '}
            date-available of {availabilityQuery.data.total_active_rooms} active rooms
          </span>
        </div>
      )}

      {/* Room Grid */}
      {availabilityQuery.isLoading ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {Array.from({ length: 8 }).map((_, i) => (
            <Skeleton key={i} className="h-44 rounded-xl" />
          ))}
        </div>
      ) : !availabilityQuery.data?.rooms.length ? (
        <Card>
          <Card.Content className="p-8 text-center text-sm text-muted">
            No rooms match the selected filters.
          </Card.Content>
        </Card>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {availabilityQuery.data.rooms.map((room) => (
            <Card key={room.room_id} className="flex flex-col justify-between">
              <Card.Header className="pb-2">
                <div className="flex w-full items-start justify-between gap-2">
                  <div>
                    <Card.Title className="text-lg tabular-nums">Room {room.room_number}</Card.Title>
                    <Card.Description>
                      Floor {room.floor_number} · {room.room_type_name}
                    </Card.Description>
                  </div>
                  <Chip
                    size="sm"
                    variant="soft"
                    color={room.is_date_available ? 'success' : 'danger'}
                  >
                    {room.is_date_available ? 'Available' : 'Allocated'}
                  </Chip>
                </div>
              </Card.Header>

              <Card.Content className="space-y-3 py-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-muted">Operational state</span>
                  <OperationalStateChip state={room.operational_state} />
                </div>
                <div className="flex items-center justify-between text-xs">
                  <span className="flex items-center gap-1 text-muted">
                    <Users className="h-3.5 w-3.5" /> Up to {room.effective_capacity} guests
                  </span>
                  <span className="font-semibold tabular-nums">
                    {formatMoney(room.effective_base_rate)}/nt
                  </span>
                </div>
              </Card.Content>

              <Card.Footer className="flex gap-2 pt-2">
                {hasPermission('rooms:state_update') && (
                  <Button
                    size="sm"
                    variant="outline"
                    className="flex-1"
                    onPress={() => openStateModal(room)}
                  >
                    <Wrench className="h-3.5 w-3.5" /> State
                  </Button>
                )}
                {hasPermission('bookings:create') && room.is_date_available && (
                  <Button
                    size="sm"
                    variant="primary"
                    className="flex-1"
                    onPress={() =>
                      navigate(
                        `/bookings?new=1&roomId=${room.room_id}&checkIn=${checkIn}&checkOut=${checkOut}`
                      )
                    }
                  >
                    <CalendarPlus className="h-3.5 w-3.5" /> Book
                  </Button>
                )}
              </Card.Footer>
            </Card>
          ))}
        </div>
      )}

      {/* Update Operational State Modal */}
      <DialogFrame
        isOpen={Boolean(stateTarget)}
        onOpenChange={(open) => !open && setStateTarget(null)}
        title={`Update Room ${stateTarget?.room_number ?? ''} State`}
        description="Operational state tracks housekeeping and maintenance separately from date availability."
        size="sm"
        footer={
          <>
            <Button variant="ghost" onPress={() => setStateTarget(null)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              isDisabled={stateMutation.isPending}
              onPress={() => stateMutation.mutate()}
            >
              {stateMutation.isPending ? 'Saving...' : 'Update State'}
            </Button>
          </>
        }
      >
        <div>
          <label htmlFor="room-state-select" className={fieldLabelClass}>
            Operational state
          </label>
          <select
            id="room-state-select"
            value={nextState}
            onChange={(e) => setNextState(e.target.value as OperationalState)}
            className={fieldInputClass}
          >
            <option value="ready">Ready</option>
            <option value="cleaning">Cleaning</option>
            <option value="maintenance">Maintenance</option>
          </select>
        </div>
        <div>
          <label htmlFor="room-state-notes" className={fieldLabelClass}>
            Notes (optional)
          </label>
          <textarea
            id="room-state-notes"
            rows={3}
            value={stateNotes}
            onChange={(e) => setStateNotes(e.target.value)}
            placeholder="Housekeeping or maintenance note..."
            className={fieldInputClass}
          />
        </div>
      </DialogFrame>
    </div>
  )
}
