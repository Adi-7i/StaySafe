// Exact TypeScript mirror of StayEasy FastAPI backend enums, permissions, and DTOs.

export type StaffRole = 'receptionist' | 'manager' | 'admin'
export type OperationalState = 'ready' | 'cleaning' | 'maintenance'
export type GuestIdType = 'passport' | 'national_id' | 'driving_license' | 'voter_id' | 'other'
export type BookingSource = 'advance' | 'walk_in'
export type BookingStatus =
  | 'pending'
  | 'confirmed'
  | 'checked_in'
  | 'checked_out'
  | 'cancelled'
  | 'no_show'
export type AllocationStatus = 'reserved' | 'occupied' | 'released' | 'cancelled'
export type StayStatus = 'active' | 'completed'
export type PaymentType = 'payment' | 'refund' | 'reversal'
export type PaymentMethod = 'cash' | 'upi' | 'card'
export type PaymentStatus = 'recorded'

export type Permission =
  | 'accounts:manage'
  | 'accounts:view'
  | 'audit:view'
  | 'hotel:manage'
  | 'rooms:view'
  | 'rooms:manage'
  | 'rooms:state_update'
  | 'guests:view'
  | 'guests:manage'
  | 'guests:view_sensitive'
  | 'bookings:view'
  | 'bookings:create'
  | 'bookings:manage'
  | 'bookings:cancel'
  | 'bookings:override_rate'
  | 'stays:check_in'
  | 'stays:check_out'
  | 'stays:extend'
  | 'stays:room_change'
  | 'stays:force_check_out'
  | 'payments:view'
  | 'payments:record'
  | 'payments:refund'
  | 'payments:reverse'
  | 'dashboard:view'
  | 'reports:view'

export const ALL_PERMISSIONS: Permission[] = [
  'accounts:manage',
  'accounts:view',
  'audit:view',
  'hotel:manage',
  'rooms:view',
  'rooms:manage',
  'rooms:state_update',
  'guests:view',
  'guests:manage',
  'guests:view_sensitive',
  'bookings:view',
  'bookings:create',
  'bookings:manage',
  'bookings:cancel',
  'bookings:override_rate',
  'stays:check_in',
  'stays:check_out',
  'stays:extend',
  'stays:room_change',
  'stays:force_check_out',
  'payments:view',
  'payments:record',
  'payments:refund',
  'payments:reverse',
  'dashboard:view',
  'reports:view'
]

export type ThemeMode = 'light' | 'dark' | 'system'

export interface PageResponse<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}

export interface ErrorDetail {
  code: string
  message: string
  correlation_id: string | null
  details?: unknown
}

export interface ErrorEnvelope {
  error: ErrorDetail
}

// Health
export interface LivenessResponse {
  status: 'ok'
  service: string
  version: string
  environment: string
}

export interface ReadinessResponse {
  status: 'ok' | 'degraded'
  database: 'ok' | 'unconfigured' | 'unavailable'
  detail: string
}

// Accounts & Auth
export interface StaffUserResponse {
  id: string
  email: string
  full_name: string
  role: StaffRole
  is_active: boolean
  last_login_at: string | null
  created_at: string
  updated_at: string
  effective_permissions: Permission[]
}

export interface LoginRequest {
  email: string
  password: string
}

export interface LoginResponse {
  access_token: string
  token_type: 'bearer'
  expires_at: string
  user: StaffUserResponse
}

export interface StaffUserCreate {
  email: string
  full_name: string
  password: string
  role: StaffRole
}

export interface StaffUserUpdate {
  full_name?: string
  role?: StaffRole
  is_active?: boolean
}

export interface PermissionOverrideRequest {
  permission: Permission
  effect: 'allow' | 'deny'
}

// Audit
export interface AuditLogResponse {
  id: string
  actor_id: string | null
  action: string
  target_type: string
  target_id: string
  old_values: Record<string, unknown> | null
  new_values: Record<string, unknown> | null
  correlation_id: string | null
  occurred_at: string
}

// Hotel & Rooms (monetary values are exact decimal strings)
export interface HotelResponse {
  id: string
  name: string
  code: string
  timezone: string
  currency_code: string
  address: string | null
  contact_phone: string | null
  contact_email: string | null
  default_check_in_time: string | null
  default_check_out_time: string | null
  created_at: string
  updated_at: string
}

export interface HotelUpsert {
  name: string
  code: string
  timezone: string
  currency_code: string
  address?: string | null
  contact_phone?: string | null
  contact_email?: string | null
  default_check_in_time?: string | null
  default_check_out_time?: string | null
}

export interface FloorResponse {
  id: string
  floor_number: number
  name: string
  is_active: boolean
  created_at: string
  updated_at: string
}

export interface FloorCreate {
  floor_number: number
  name: string
}

export interface FloorUpdate {
  name?: string
  is_active?: boolean
}

export interface RoomTypeResponse {
  id: string
  code: string
  name: string
  description: string | null
  max_occupancy: number
  base_rate: string
  is_active: boolean
  created_at: string
  updated_at: string
}

export interface RoomTypeCreate {
  code: string
  name: string
  description?: string | null
  max_occupancy: number
  base_rate: string
}

export interface RoomTypeUpdate {
  name?: string
  description?: string | null
  max_occupancy?: number
  base_rate?: string
  is_active?: boolean
}

export interface RoomResponse {
  id: string
  room_number: string
  floor_id: string
  floor_number: number
  floor_name: string
  room_type_id: string
  room_type_code: string
  room_type_name: string
  effective_capacity: number
  effective_base_rate: string
  is_active: boolean
  operational_state: OperationalState
  notes: string | null
  created_at: string
  updated_at: string
}

export interface RoomCreate {
  room_number: string
  floor_id: string
  room_type_id: string
  capacity_override?: number | null
  base_rate_override?: string | null
  operational_state?: OperationalState
  notes?: string | null
}

export interface RoomUpdate {
  floor_id?: string
  room_type_id?: string
  capacity_override?: number | null
  base_rate_override?: string | null
  is_active?: boolean
  notes?: string | null
}

export interface RoomStateUpdate {
  operational_state: OperationalState
  notes?: string | null
}

// Guests
export interface GuestResponse {
  id: string
  full_name: string
  phone: string | null
  email: string | null
  id_type: GuestIdType | null
  id_reference: string | null
  id_masked: boolean
  address: string | null
  notes: string | null
  created_at: string
  updated_at: string
}

export interface GuestCreate {
  full_name: string
  phone?: string | null
  email?: string | null
  id_type?: GuestIdType | null
  id_reference?: string | null
  address?: string | null
  notes?: string | null
}

export type GuestUpdate = Partial<GuestCreate>

// Bookings & Stays
export interface OccupantInput {
  guest_id?: string | null
  full_name: string
  is_primary?: boolean
}

export interface OccupantResponse {
  id: string
  guest_id: string | null
  full_name: string
  is_primary: boolean
}

export interface AllocationResponse {
  id: string
  room_id: string
  start_date: string
  end_date: string
  agreed_nightly_rate: string
  status: AllocationStatus
  released_at: string | null
  release_reason: string | null
  created_at: string
}

export interface StayResponse {
  id: string
  status: StayStatus
  actual_check_in_at: string
  actual_check_out_at: string | null
  checked_in_by_id: string | null
  checked_out_by_id: string | null
  notes: string | null
}

export interface BookingResponse {
  id: string
  booking_reference: string
  primary_guest_id: string
  source: BookingSource
  status: BookingStatus
  check_in_date: string
  check_out_date: string
  guest_count: number
  agreed_nightly_rate: string
  expected_amount: string
  notes: string | null
  cancelled_reason: string | null
  cancelled_at: string | null
  created_by_id: string | null
  created_at: string
  updated_at: string
  occupants: OccupantResponse[]
  allocations: AllocationResponse[]
  stay: StayResponse | null
}

export interface BookingCreate {
  primary_guest_id: string
  room_id: string
  source: BookingSource
  check_in_date: string
  check_out_date: string
  guest_count: number
  nightly_rate_override?: string | null
  occupants?: OccupantInput[]
  notes?: string | null
  auto_check_in?: boolean
}

export interface BookingCancelRequest {
  reason: string
}

export interface CheckInRequest {
  notes?: string | null
}

export interface CheckOutRequest {
  notes?: string | null
  override_balance_check?: boolean
}

export interface StayExtendRequest {
  new_check_out_date: string
  nightly_rate_override?: string | null
  notes?: string | null
}

export interface RoomChangeRequest {
  new_room_id: string
  effective_date: string
  nightly_rate_override?: string | null
  reason: string
}

// Availability & Dashboard
export interface AvailableRoomItem {
  room_id: string
  room_number: string
  floor_id: string
  floor_number: number
  room_type_id: string
  room_type_code: string
  room_type_name: string
  effective_capacity: number
  effective_base_rate: string
  operational_state: OperationalState
  is_date_available: boolean
}

export interface AvailabilityResponse {
  check_in_date: string
  check_out_date: string
  total_active_rooms: number
  available_count: number
  rooms: AvailableRoomItem[]
}

export interface DashboardSummaryResponse {
  as_of: string
  hotel_date: string
  total_rooms: number
  active_rooms: number
  inactive_rooms: number
  operational_ready: number
  operational_cleaning: number
  operational_maintenance: number
  occupied_tonight: number
  reserved_arrivals_today: number
  expected_departures_today: number
  unallocated_ready_rooms: number
}

// Payments
export interface PaymentResponse {
  id: string
  booking_id: string
  payment_type: PaymentType
  method: PaymentMethod
  status: PaymentStatus
  amount: string
  reference_code: string | null
  related_payment_id: string | null
  reason: string | null
  notes: string | null
  idempotency_key: string | null
  recorded_by_id: string | null
  approved_by_id: string | null
  occurred_at: string
}

export interface BookingBalanceResponse {
  booking_id: string
  expected_amount: string
  total_paid: string
  total_refunded: string
  net_paid: string
  outstanding_balance: string
  payments: PaymentResponse[]
}

export interface PaymentCreate {
  booking_id: string
  method: PaymentMethod
  amount: string
  reference_code?: string | null
  notes?: string | null
}

export interface RefundOrReversalCreate {
  method?: PaymentMethod | null
  amount?: string | null
  reason: string
  reference_code?: string | null
  notes?: string | null
}

// Reports
export interface CollectionsByMethod {
  method: PaymentMethod
  collected: string
  refunded: string
  net: string
}

export interface PendingBalanceItem {
  booking_id: string
  booking_reference: string
  status: BookingStatus
  check_in_date: string
  check_out_date: string
  expected_amount: string
  net_paid: string
  outstanding_balance: string
}

export interface DailyReportResponse {
  report_date: string
  timezone: string
  check_ins_count: number
  check_outs_count: number
  total_collected: string
  total_refunded: string
  net_collections: string
  collections_by_method: CollectionsByMethod[]
}

export interface PendingBalancesReportResponse {
  total_outstanding: string
  bookings_count: number
  items: PendingBalanceItem[]
}

export interface OccupancySummaryResponse {
  from_date: string
  to_date: string
  active_rooms: number
  total_room_nights_available: number
  total_room_nights_booked: number
  occupancy_rate_percent: string
  bookings_by_status: Record<string, number>
}

// Desktop IPC Bridge Types
export interface DesktopConfig {
  apiBaseUrl: string
  theme: ThemeMode
  hasStoredSession: boolean
  appVersion: string
  encryptionAvailable: boolean
}

export interface ProxyRequest {
  method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  path: string
  query?: Record<string, string | number | boolean | undefined | null>
  body?: unknown
  idempotencyKey?: string
  skipAuth?: boolean
}

export interface ProxyResponse<T = unknown> {
  ok: boolean
  status: number
  data?: T
  error?: ErrorDetail
  idempotencyReplayed?: boolean
  correlationId?: string | null
}

export interface StayEasyDesktopAPI {
  getConfig: () => Promise<DesktopConfig>
  setApiBaseUrl: (url: string) => Promise<{ ok: boolean; apiBaseUrl?: string; error?: string }>
  setTheme: (theme: ThemeMode) => Promise<void>
  clearSession: () => Promise<void>
  apiRequest: <T = unknown>(req: ProxyRequest) => Promise<ProxyResponse<T>>
  onAuthExpired: (callback: () => void) => () => void
}
