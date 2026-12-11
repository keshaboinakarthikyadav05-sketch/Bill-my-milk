export type UserRole = 'manager' | 'admin' | 'staff' | 'customer';
export type LoginIdentifierType = 'username' | 'email' | 'whatsapp';

export interface User {
  id: string;
  username: string;
  display_name: string;
  full_name?: string;
  email?: string | null;
  mobile_number?: string | null;
  role: UserRole;
  must_change_password: boolean;
  is_active: boolean;
  created_by?: string | null;
  created_by_name?: string | null;
  google_linked?: boolean;
  google_linked_at?: string | null;
  last_login_at: string | null;
  created_at: string | null;
  updated_at?: string | null;
  staff_profile?: {
    id: string;
    full_name: string;
    phone: string;
    assigned_area: string | null;
    can_record_payments: boolean;
  };
  customer_profile?: {
    id: string;
    customer_code: string;
    full_name: string;
    whatsapp_number: string;
  };
}

export interface PaginationMeta {
  page: number;
  per_page: number;
  total: number;
  pages: number;
  has_next: boolean;
  has_prev: boolean;
}

export interface MilkType {
  id: string;
  code: string;
  name: string;
  default_price_per_litre: string;
  is_active: boolean;
}

export interface Customer {
  id: string;
  user_id: string;
  customer_code: string;
  username: string;
  email?: string | null;
  full_name: string;
  whatsapp_number: string;
  alternate_phone: string | null;
  address: string;
  area: string | null;
  milk_type_id: string;
  milk_type: MilkType | null;
  regular_milk_quantity_litres?: string | null;
  regular_milk_quantity_ml?: number | null;
  current_price_per_litre: string;
  service_start_date: string;
  service_end_date: string | null;
  morning_enabled: boolean;
  evening_enabled: boolean;
  is_active: boolean;
  is_deleted?: boolean;
  deleted_at?: string | null;
  deletion_reason?: string | null;
  whatsapp_opt_in: boolean;
  opening_balance: string;
  outstanding_balance?: string;
  notes: string | null;
  assigned_staff: {
    id: string;
    full_name: string;
    phone: string;
    assigned_area: string | null;
  } | null;
  must_change_password: boolean;
  created_at: string | null;
}

export interface MilkPriceHistory {
  id: string;
  customer_id: string;
  price_per_litre: string;
  effective_from: string;
  effective_to: string | null;
  reason: string | null;
  created_at: string | null;
}

export interface StaffDailyStats {
  staff_id: string;
  full_name: string;
  assigned_area: string | null;
  date: string;
  assigned_customers: number;
  morning_expected: number;
  morning_completed: number;
  evening_expected: number;
  evening_completed: number;
  pending_entries: number;
  total_ml: number;
  total_litres: string;
  completion_percentage: number;
  can_record_payments?: boolean;
}

export interface StaffMember {
  id: string;
  user_id: string;
  username: string;
  email?: string | null;
  full_name: string;
  phone: string;
  address: string | null;
  assigned_area: string | null;
  joining_date: string;
  is_active: boolean;
  can_record_payments: boolean;
  today_stats?: StaffDailyStats;
  assigned_customers?: Customer[];
  created_at: string | null;
}

export interface DeliveryRecord {
  id: string;
  customer_id: string;
  customer_name: string | null;
  customer_code: string | null;
  area: string | null;
  staff_id: string | null;
  staff_name: string | null;
  delivery_date: string;
  session: 'morning' | 'evening';
  status: 'delivered' | 'not_taken';
  entry_type?: 'REGULAR' | 'ADD' | 'NOT_TAKEN';
  quantity_ml: number;
  quantity_litres: string;
  applicable_price_per_litre: string;
  amount?: string;
  charge: string;
  notes: string | null;
  is_corrected: boolean;
  correction_reason: string | null;
  corrected_at: string | null;
  created_at: string | null;
}

export interface CorrectionRequest {
  id: string;
  customer_id: string;
  customer_name: string | null;
  customer_code: string | null;
  consumption_id: string | null;
  requested_date: string;
  session: 'morning' | 'evening';
  requested_status: 'delivered' | 'not_taken';
  requested_quantity_ml: number;
  reason: string;
  status: 'pending' | 'approved' | 'rejected';
  review_notes: string | null;
  reviewed_at: string | null;
  created_at: string | null;
}

export interface BillItem {
  id: string;
  delivery_date: string;
  morning_ml: number;
  evening_ml: number;
  total_ml: number;
  morning_status: string | null;
  evening_status: string | null;
  applicable_price_per_litre: string;
  daily_charge: string;
}

export interface MonthlyBill {
  id: string;
  invoice_number: string;
  customer_id: string;
  customer_name: string | null;
  customer_code: string | null;
  whatsapp_number: string | null;
  billing_year: number;
  billing_month: number;
  version: number;
  is_current: boolean;
  parent_bill_id: string | null;
  status: 'draft' | 'finalized' | 'revised' | 'adjusted';
  total_milk_ml: number;
  total_litres: string;
  milk_charges: string;
  previous_balance: string;
  adjustments_amount: string;
  payments_credited: string;
  total_payable: string;
  amount_paid: string;
  balance_due: string;
  payment_status: 'pending' | 'partially_paid' | 'paid' | 'overdue';
  due_date: string;
  finalized_at: string | null;
  has_pdf: boolean;
  notes: string | null;
  items?: BillItem[];
  adjustments?: Array<{
    id: string;
    amount: string;
    reason: string;
    created_at: string | null;
  }>;
}

export interface PaymentRecord {
  id: string;
  payment_number: string;
  customer_id: string;
  customer_name: string | null;
  customer_code: string | null;
  bill_id: string | null;
  invoice_number: string | null;
  amount: string;
  allocated_amount: string;
  unallocated_amount: string;
  payment_date: string;
  payment_method: 'cash' | 'upi' | 'bank_transfer' | 'other';
  reference_id: string | null;
  notes: string | null;
  is_voided: boolean;
  void_reason: string | null;
  allocations: Array<{
    id: string;
    bill_id: string | null;
    target: string;
    allocated_amount: string;
  }>;
  created_at: string | null;
}

export interface WhatsAppLog {
  id: string;
  customer_id: string;
  customer_name: string | null;
  bill_id: string | null;
  invoice_number: string | null;
  billing_year?: number | null;
  billing_month?: number | null;
  recipient_phone: string;
  message_type: string;
  message_body: string;
  media_filename: string | null;
  provider: string;
  provider_message_id: string | null;
  status: 'queued' | 'sent' | 'delivered' | 'read' | 'failed' | 'not_configured';
  error_code: string | null;
  error_message: string | null;
  attempt_count: number;
  max_attempts: number;
  next_retry_at?: string | null;
  sent_at: string | null;
  delivered_at: string | null;
  read_at: string | null;
  created_at: string | null;
}

export interface WhatsAppStatusInfo {
  provider: string;
  configured: boolean;
  mode: string;
  reason: string | null;
}

export interface BusinessSettings {
  dairy_name: string;
  tagline: string;
  phone: string;
  email: string;
  address: string;
  gst_number: string | null;
  upi_id: string | null;
  upi_payee_name: string | null;
  bank_details: string | null;
  payment_instructions: string;
  invoice_prefix: string;
  default_due_days: number;
  timezone: string;
  whatsapp_default_template: string;
}

export interface AuditLogEntry {
  id: string;
  actor_user_id: string | null;
  actor_role: string | null;
  action: string;
  entity_type: string;
  entity_id: string;
  reason: string | null;
  before_state: Record<string, unknown> | null;
  after_state: Record<string, unknown> | null;
  ip_address: string | null;
  created_at: string;
}

export interface AvailableMonthItem {
  year: number;
  month: number;
  label: string;
  total_ml: number;
  total_litres: string;
  deliveries_count: number;
  has_bill: boolean;
  bill_status: string | null;
  bill_payment_status: string | null;
}

export interface CustomerBalanceBreakdown {
  year: number;
  month: number;
  period_label: string;
  opening_balance_total: string;
  unpaid_opening_balance: string;
  previous_month: {
    year: number;
    month: number;
    label: string;
    status: 'billed' | 'unbilled' | 'no_activity';
    invoice_number: string | null;
    payment_status: string | null;
    billed_amount: string;
    paid_amount: string;
    due_amount: string;
    unbilled_charges: string;
  };
  earlier_prior_dues: string;
  total_prior_dues: string;
  prior_unbilled_accrued: string;
  selected_month: {
    has_bill: boolean;
    bill_id: string | null;
    invoice_number: string | null;
    bill_status: string;
    payment_status: string;
    milk_charges: string;
    live_accrued_charges: string;
    adjustments_amount: string;
    own_charges: string;
    paid_allocated: string;
    own_due: string;
  };
  payments_in_month: string;
  unallocated_advance: string;
  net_payable: string;
  overall_outstanding_balance: string;
}

export type SessionDayState =
  | 'delivered'
  | 'not_taken'
  | 'missing'
  | 'upcoming'
  | 'not_scheduled';

export interface MonthlyHistoryDayRow {
  date: string;
  day: number;
  weekday: string;
  in_service: boolean;
  is_future: boolean;
  morning_state: SessionDayState;
  evening_state: SessionDayState;
  morning: DeliveryRecord | null;
  evening: DeliveryRecord | null;
  day_total_ml: number;
  day_total_litres: string;
  effective_price_per_litre: string | null;
  day_charge: string;
  has_correction: boolean;
}

export interface CustomerMonthlyHistoryResponse {
  customer: Customer;
  period: {
    year: number;
    month: number;
    label: string;
    month_start: string;
    month_end: string;
    days_in_month: number;
  };
  summary: {
    morning_ml: number;
    morning_litres: string;
    evening_ml: number;
    evening_litres: string;
    total_ml: number;
    total_litres: string;
    delivered_days: number;
    delivered_sessions_count: number;
    not_taken_count: number;
    missing_sessions_count: number;
    scheduled_sessions_to_date: number;
    milk_charges: string;
  };
  balance_summary: CustomerBalanceBreakdown;
  available_months: AvailableMonthItem[];
  days: MonthlyHistoryDayRow[];
  selected_bill?: MonthlyBill | null;
}

export interface ManagerActivityLog {
  id: string;
  manager_user_id: string | null;
  manager_name: string | null;
  manager_username: string | null;
  action: string;
  target_admin_user_id: string | null;
  target_admin_name: string | null;
  target_admin_username: string | null;
  details: Record<string, unknown> | null;
  ip_address: string | null;
  created_at: string;
}

export interface RouteMilkTypeSummary {
  id: string;
  name: string;
  code?: string;
  is_active?: boolean;
}

export interface StaffDailyRouteRun {
  id: string | null;
  status: 'not_started' | 'in_progress' | 'completed';
  started_at: string | null;
  completed_at: string | null;
}

export interface StaffDailyRouteSummary {
  total_stops: number;
  completed_stops: number;
  pending_stops: number;
  completion_percentage: number;
}

export interface StaffDailyRouteSessionSummary {
  session: 'morning' | 'evening';
  total_customers: number;
  saved_count: number;
  delivered_count: number;
  not_taken_count: number;
  pending_count: number;
  total_ml: number;
  total_litres: string;
  progress_percentage: number;
}

export interface StaffDailyRouteStopDelivery {
  id: string;
  status: 'delivered' | 'not_taken';
  entry_type?: 'REGULAR' | 'ADD' | 'NOT_TAKEN';
  quantity_ml: number;
  quantity_litres: string;
  applicable_price_per_litre?: string;
  amount?: string;
}

export interface StaffDailyRouteStopCustomer {
  id: string;
  customer_code: string;
  full_name: string;
  whatsapp_number: string;
  alternate_phone: string | null;
  address: string;
  area: string | null;
  milk_type: RouteMilkTypeSummary | null;
  regular_milk_quantity_litres?: string | null;
  regular_milk_quantity_ml?: number | null;
  current_price_per_litre: string;
  morning_enabled: boolean;
  evening_enabled: boolean;
  is_active: boolean;
  in_service_today: boolean;
  outstanding_balance: string;
}

export interface StaffDailyRouteStop {
  id: string;
  position: number;
  sequence_number: number;
  notes: string | null;
  is_completed: boolean;
  completed_at: string | null;
  completion_notes: string | null;
  customer: StaffDailyRouteStopCustomer;
  today_deliveries: {
    morning: StaffDailyRouteStopDelivery | null;
    evening: StaffDailyRouteStopDelivery | null;
  };
}

export interface StaffDailyRouteResponse {
  staff_id: string;
  staff_name: string;
  assigned_area: string | null;
  can_record_payments: boolean;
  route_date: string;
  run: StaffDailyRouteRun;
  summary: StaffDailyRouteSummary;
  session_summary?: {
    morning: StaffDailyRouteSessionSummary;
    evening: StaffDailyRouteSessionSummary;
  };
  items: StaffDailyRouteStop[];
}

export interface StaffDailyRouteAvailableCustomer {
  id: string;
  customer_code: string;
  full_name: string;
  whatsapp_number: string;
  address: string;
  area: string | null;
  milk_type: RouteMilkTypeSummary | null;
  regular_milk_quantity_litres?: string | null;
  current_price_per_litre: string;
  morning_enabled: boolean;
  evening_enabled: boolean;
  in_route: boolean;
  route_position: number | null;
}
