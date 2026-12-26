import { Chip } from '@heroui/react'
import type {
  AllocationStatus,
  BookingStatus,
  OperationalState,
  PaymentType,
  StaffRole
} from '@shared/types'

export function BookingStatusChip({ status }: { status: BookingStatus }) {
  const map: Record<BookingStatus, { label: string; color: 'default' | 'accent' | 'success' | 'warning' | 'danger' }> = {
    pending: { label: 'Pending', color: 'warning' },
    confirmed: { label: 'Confirmed', color: 'accent' },
    checked_in: { label: 'Checked In', color: 'success' },
    checked_out: { label: 'Checked Out', color: 'default' },
    cancelled: { label: 'Cancelled', color: 'danger' },
    no_show: { label: 'No Show', color: 'danger' }
  }
  const meta = map[status]
  return (
    <Chip size="sm" variant="soft" color={meta.color}>
      {meta.label}
    </Chip>
  )
}

export function OperationalStateChip({ state }: { state: OperationalState }) {
  const map: Record<OperationalState, { label: string; color: 'success' | 'warning' | 'danger' }> = {
    ready: { label: 'Ready', color: 'success' },
    cleaning: { label: 'Cleaning', color: 'warning' },
    maintenance: { label: 'Maintenance', color: 'danger' }
  }
  const meta = map[state]
  return (
    <Chip size="sm" variant="soft" color={meta.color}>
      {meta.label}
    </Chip>
  )
}

export function AllocationStatusChip({ status }: { status: AllocationStatus }) {
  const map: Record<AllocationStatus, { label: string; color: 'accent' | 'success' | 'default' | 'danger' }> = {
    reserved: { label: 'Reserved', color: 'accent' },
    occupied: { label: 'Occupied', color: 'success' },
    released: { label: 'Released', color: 'default' },
    cancelled: { label: 'Cancelled', color: 'danger' }
  }
  const meta = map[status]
  return (
    <Chip size="sm" variant="soft" color={meta.color}>
      {meta.label}
    </Chip>
  )
}

export function PaymentTypeChip({ type }: { type: PaymentType }) {
  const map: Record<PaymentType, { label: string; color: 'success' | 'warning' | 'danger' }> = {
    payment: { label: 'Payment', color: 'success' },
    refund: { label: 'Refund', color: 'warning' },
    reversal: { label: 'Reversal', color: 'danger' }
  }
  const meta = map[type]
  return (
    <Chip size="sm" variant="soft" color={meta.color}>
      {meta.label}
    </Chip>
  )
}

export function RoleChip({ role }: { role: StaffRole }) {
  const map: Record<StaffRole, { label: string; color: 'default' | 'accent' | 'warning' }> = {
    receptionist: { label: 'Receptionist', color: 'default' },
    manager: { label: 'Manager', color: 'accent' },
    admin: { label: 'Admin', color: 'warning' }
  }
  const meta = map[role]
  return (
    <Chip size="sm" variant="soft" color={meta.color}>
      {meta.label}
    </Chip>
  )
}
