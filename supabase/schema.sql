BEGIN;

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL, 
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> 6e4fa41dbe3f

CREATE TABLE milk_types (
    id UUID NOT NULL, 
    code VARCHAR(32) NOT NULL, 
    name VARCHAR(80) NOT NULL, 
    default_price_per_litre NUMERIC(10, 2) NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_milk_types PRIMARY KEY (id), 
    CONSTRAINT ck_milk_types_positive_default_price CHECK (default_price_per_litre > 0), 
    CONSTRAINT uq_milk_types_code UNIQUE (code)
);

CREATE TYPE user_role AS ENUM ('admin', 'staff', 'customer');

CREATE TABLE users (
    id UUID NOT NULL, 
    username VARCHAR(80) NOT NULL, 
    display_name VARCHAR(120) NOT NULL, 
    role user_role NOT NULL, 
    password_hash VARCHAR(255) NOT NULL, 
    must_change_password BOOLEAN NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    failed_login_attempts INTEGER NOT NULL, 
    locked_until TIMESTAMP WITH TIME ZONE, 
    last_login_at TIMESTAMP WITH TIME ZONE, 
    password_changed_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_users PRIMARY KEY (id)
);

CREATE INDEX ix_users_is_active ON users (is_active);

CREATE INDEX ix_users_role ON users (role);

CREATE UNIQUE INDEX uq_users_username_lower ON users (lower(username));

CREATE TABLE audit_logs (
    id UUID NOT NULL, 
    actor_user_id UUID, 
    actor_role VARCHAR(32), 
    action VARCHAR(80) NOT NULL, 
    entity_type VARCHAR(64) NOT NULL, 
    entity_id VARCHAR(64) NOT NULL, 
    reason TEXT, 
    before_state JSONB, 
    after_state JSONB, 
    ip_address VARCHAR(64), 
    user_agent VARCHAR(255), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_audit_logs PRIMARY KEY (id), 
    CONSTRAINT fk_audit_logs_actor_user_id_users FOREIGN KEY(actor_user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_audit_logs_action ON audit_logs (action);

CREATE INDEX ix_audit_logs_actor_user_id ON audit_logs (actor_user_id);

CREATE INDEX ix_audit_logs_created_at ON audit_logs (created_at);

CREATE INDEX ix_audit_logs_entity_id ON audit_logs (entity_id);

CREATE INDEX ix_audit_logs_entity_type ON audit_logs (entity_type);

CREATE TABLE business_settings (
    id SERIAL NOT NULL, 
    dairy_name VARCHAR(160) NOT NULL, 
    tagline VARCHAR(200) NOT NULL, 
    phone VARCHAR(32) NOT NULL, 
    email VARCHAR(120) NOT NULL, 
    address TEXT NOT NULL, 
    gst_number VARCHAR(40), 
    upi_id VARCHAR(120), 
    upi_payee_name VARCHAR(120), 
    bank_details TEXT, 
    payment_instructions TEXT NOT NULL, 
    invoice_prefix VARCHAR(20) NOT NULL, 
    default_due_days INTEGER NOT NULL, 
    timezone VARCHAR(64) NOT NULL, 
    whatsapp_default_template VARCHAR(120) NOT NULL, 
    updated_by_user_id UUID, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_business_settings PRIMARY KEY (id), 
    CONSTRAINT fk_business_settings_updated_by_user_id_users FOREIGN KEY(updated_by_user_id) REFERENCES users (id)
);

CREATE TABLE customers (
    id UUID NOT NULL, 
    user_id UUID NOT NULL, 
    customer_code VARCHAR(24) NOT NULL, 
    full_name VARCHAR(120) NOT NULL, 
    whatsapp_number VARCHAR(20) NOT NULL, 
    alternate_phone VARCHAR(20), 
    address TEXT NOT NULL, 
    area VARCHAR(120), 
    milk_type_id UUID NOT NULL, 
    service_start_date DATE NOT NULL, 
    service_end_date DATE, 
    morning_enabled BOOLEAN NOT NULL, 
    evening_enabled BOOLEAN NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    whatsapp_opt_in BOOLEAN NOT NULL, 
    opening_balance NUMERIC(12, 2) NOT NULL, 
    notes TEXT, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_customers PRIMARY KEY (id), 
    CONSTRAINT ck_customers_valid_service_dates CHECK (service_end_date IS NULL OR service_end_date >= service_start_date), 
    CONSTRAINT fk_customers_milk_type_id_milk_types FOREIGN KEY(milk_type_id) REFERENCES milk_types (id), 
    CONSTRAINT fk_customers_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
    CONSTRAINT uq_customers_user_id UNIQUE (user_id)
);

CREATE INDEX ix_customers_area ON customers (area);

CREATE UNIQUE INDEX ix_customers_customer_code ON customers (customer_code);

CREATE INDEX ix_customers_full_name ON customers (full_name);

CREATE INDEX ix_customers_is_active ON customers (is_active);

CREATE INDEX ix_customers_milk_type_id ON customers (milk_type_id);

CREATE UNIQUE INDEX ix_customers_whatsapp_number ON customers (whatsapp_number);

CREATE TABLE staff_profiles (
    id UUID NOT NULL, 
    user_id UUID NOT NULL, 
    full_name VARCHAR(120) NOT NULL, 
    phone VARCHAR(20) NOT NULL, 
    address TEXT, 
    assigned_area VARCHAR(120), 
    joining_date DATE NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    can_record_payments BOOLEAN NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_staff_profiles PRIMARY KEY (id), 
    CONSTRAINT fk_staff_profiles_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
    CONSTRAINT uq_staff_profiles_user_id UNIQUE (user_id)
);

CREATE INDEX ix_staff_profiles_assigned_area ON staff_profiles (assigned_area);

CREATE INDEX ix_staff_profiles_full_name ON staff_profiles (full_name);

CREATE INDEX ix_staff_profiles_is_active ON staff_profiles (is_active);

CREATE UNIQUE INDEX ix_staff_profiles_phone ON staff_profiles (phone);

CREATE TABLE user_sessions (
    id UUID NOT NULL, 
    user_id UUID NOT NULL, 
    refresh_jti VARCHAR(64) NOT NULL, 
    access_jti VARCHAR(64), 
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    revoked_at TIMESTAMP WITH TIME ZONE, 
    ip_address VARCHAR(64), 
    user_agent VARCHAR(255), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_user_sessions PRIMARY KEY (id), 
    CONSTRAINT fk_user_sessions_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX ix_user_sessions_access_jti ON user_sessions (access_jti);

CREATE UNIQUE INDEX ix_user_sessions_refresh_jti ON user_sessions (refresh_jti);

CREATE INDEX ix_user_sessions_user_id ON user_sessions (user_id);

CREATE TYPE delivery_session AS ENUM ('morning', 'evening');

CREATE TYPE delivery_status AS ENUM ('delivered', 'not_taken');

CREATE TABLE daily_consumption (
    id UUID NOT NULL, 
    customer_id UUID NOT NULL, 
    staff_id UUID, 
    recorded_by_user_id UUID NOT NULL, 
    delivery_date DATE NOT NULL, 
    session delivery_session NOT NULL, 
    quantity_ml INTEGER NOT NULL, 
    status delivery_status NOT NULL, 
    applicable_price_per_litre NUMERIC(10, 2) NOT NULL, 
    notes VARCHAR(255), 
    is_corrected BOOLEAN NOT NULL, 
    corrected_by_user_id UUID, 
    corrected_at TIMESTAMP WITH TIME ZONE, 
    correction_reason TEXT, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_daily_consumption PRIMARY KEY (id), 
    CONSTRAINT ck_daily_consumption_status_matches_quantity CHECK ((status = 'not_taken' AND quantity_ml = 0) OR (status = 'delivered' AND quantity_ml > 0)), 
    CONSTRAINT ck_daily_consumption_non_negative_quantity_ml CHECK (quantity_ml >= 0), 
    CONSTRAINT fk_daily_consumption_corrected_by_user_id_users FOREIGN KEY(corrected_by_user_id) REFERENCES users (id), 
    CONSTRAINT fk_daily_consumption_customer_id_customers FOREIGN KEY(customer_id) REFERENCES customers (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_daily_consumption_recorded_by_user_id_users FOREIGN KEY(recorded_by_user_id) REFERENCES users (id), 
    CONSTRAINT fk_daily_consumption_staff_id_staff_profiles FOREIGN KEY(staff_id) REFERENCES staff_profiles (id) ON DELETE SET NULL, 
    CONSTRAINT uq_daily_consumption_customer_date_session UNIQUE (customer_id, delivery_date, session)
);

CREATE INDEX ix_daily_consumption_customer_date ON daily_consumption (customer_id, delivery_date);

CREATE INDEX ix_daily_consumption_customer_id ON daily_consumption (customer_id);

CREATE INDEX ix_daily_consumption_date_session ON daily_consumption (delivery_date, session);

CREATE INDEX ix_daily_consumption_delivery_date ON daily_consumption (delivery_date);

CREATE INDEX ix_daily_consumption_staff_id ON daily_consumption (staff_id);

CREATE TABLE milk_price_history (
    id UUID NOT NULL, 
    customer_id UUID NOT NULL, 
    price_per_litre NUMERIC(10, 2) NOT NULL, 
    effective_from DATE NOT NULL, 
    effective_to DATE, 
    created_by_user_id UUID NOT NULL, 
    reason VARCHAR(255), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_milk_price_history PRIMARY KEY (id), 
    CONSTRAINT ck_milk_price_history_valid_price_effective_range CHECK (effective_to IS NULL OR effective_to >= effective_from), 
    CONSTRAINT ck_milk_price_history_positive_milk_price CHECK (price_per_litre > 0), 
    CONSTRAINT fk_milk_price_history_created_by_user_id_users FOREIGN KEY(created_by_user_id) REFERENCES users (id), 
    CONSTRAINT fk_milk_price_history_customer_id_customers FOREIGN KEY(customer_id) REFERENCES customers (id) ON DELETE CASCADE, 
    CONSTRAINT uq_price_customer_effective_from UNIQUE (customer_id, effective_from)
);

CREATE INDEX ix_milk_price_history_customer_id ON milk_price_history (customer_id);

CREATE INDEX ix_milk_price_history_effective_from ON milk_price_history (effective_from);

CREATE UNIQUE INDEX uq_open_price_per_customer ON milk_price_history (customer_id) WHERE effective_to IS NULL;

CREATE TYPE bill_status AS ENUM ('draft', 'finalized', 'revised', 'adjusted');

CREATE TYPE bill_payment_status AS ENUM ('pending', 'partially_paid', 'paid', 'overdue');

CREATE TABLE monthly_bills (
    id UUID NOT NULL, 
    invoice_number VARCHAR(40) NOT NULL, 
    customer_id UUID NOT NULL, 
    billing_year INTEGER NOT NULL, 
    billing_month INTEGER NOT NULL, 
    version INTEGER NOT NULL, 
    is_current BOOLEAN NOT NULL, 
    parent_bill_id UUID, 
    status bill_status NOT NULL, 
    total_milk_ml INTEGER NOT NULL, 
    total_litres NUMERIC(12, 3) NOT NULL, 
    milk_charges NUMERIC(12, 2) NOT NULL, 
    previous_balance NUMERIC(12, 2) NOT NULL, 
    adjustments_amount NUMERIC(12, 2) NOT NULL, 
    payments_credited NUMERIC(12, 2) NOT NULL, 
    total_payable NUMERIC(12, 2) NOT NULL, 
    amount_paid NUMERIC(12, 2) NOT NULL, 
    balance_due NUMERIC(12, 2) NOT NULL, 
    payment_status bill_payment_status NOT NULL, 
    due_date DATE NOT NULL, 
    finalized_at TIMESTAMP WITH TIME ZONE, 
    finalized_by_user_id UUID, 
    customer_snapshot JSONB, 
    business_snapshot JSONB, 
    frozen_snapshot JSONB, 
    notes TEXT, 
    created_by_user_id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_monthly_bills PRIMARY KEY (id), 
    CONSTRAINT ck_monthly_bills_valid_billing_month CHECK (billing_month >= 1 AND billing_month <= 12), 
    CONSTRAINT ck_monthly_bills_positive_bill_version CHECK (version >= 1), 
    CONSTRAINT fk_monthly_bills_created_by_user_id_users FOREIGN KEY(created_by_user_id) REFERENCES users (id), 
    CONSTRAINT fk_monthly_bills_customer_id_customers FOREIGN KEY(customer_id) REFERENCES customers (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_monthly_bills_finalized_by_user_id_users FOREIGN KEY(finalized_by_user_id) REFERENCES users (id), 
    CONSTRAINT fk_monthly_bills_parent_bill_id_monthly_bills FOREIGN KEY(parent_bill_id) REFERENCES monthly_bills (id)
);

CREATE INDEX ix_monthly_bills_customer_id ON monthly_bills (customer_id);

CREATE UNIQUE INDEX ix_monthly_bills_invoice_number ON monthly_bills (invoice_number);

CREATE INDEX ix_monthly_bills_is_current ON monthly_bills (is_current);

CREATE INDEX ix_monthly_bills_payment_status ON monthly_bills (payment_status);

CREATE INDEX ix_monthly_bills_period_status ON monthly_bills (billing_year, billing_month, payment_status);

CREATE INDEX ix_monthly_bills_status ON monthly_bills (status);

CREATE UNIQUE INDEX uq_current_bill_customer_period ON monthly_bills (customer_id, billing_year, billing_month) WHERE is_current = true;

CREATE TABLE staff_assignments (
    id UUID NOT NULL, 
    customer_id UUID NOT NULL, 
    staff_id UUID NOT NULL, 
    assigned_by_user_id UUID NOT NULL, 
    effective_from DATE NOT NULL, 
    effective_to DATE, 
    is_active BOOLEAN NOT NULL, 
    notes VARCHAR(255), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_staff_assignments PRIMARY KEY (id), 
    CONSTRAINT fk_staff_assignments_assigned_by_user_id_users FOREIGN KEY(assigned_by_user_id) REFERENCES users (id), 
    CONSTRAINT fk_staff_assignments_customer_id_customers FOREIGN KEY(customer_id) REFERENCES customers (id) ON DELETE CASCADE, 
    CONSTRAINT fk_staff_assignments_staff_id_staff_profiles FOREIGN KEY(staff_id) REFERENCES staff_profiles (id) ON DELETE RESTRICT
);

CREATE INDEX ix_staff_assignments_customer_id ON staff_assignments (customer_id);

CREATE INDEX ix_staff_assignments_is_active ON staff_assignments (is_active);

CREATE INDEX ix_staff_assignments_staff_id ON staff_assignments (staff_id);

CREATE UNIQUE INDEX uq_active_staff_assignment_per_customer ON staff_assignments (customer_id) WHERE is_active = true;

CREATE TABLE bill_adjustments (
    id UUID NOT NULL, 
    bill_id UUID NOT NULL, 
    amount NUMERIC(12, 2) NOT NULL, 
    reason TEXT NOT NULL, 
    created_by_user_id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_bill_adjustments PRIMARY KEY (id), 
    CONSTRAINT fk_bill_adjustments_bill_id_monthly_bills FOREIGN KEY(bill_id) REFERENCES monthly_bills (id) ON DELETE CASCADE, 
    CONSTRAINT fk_bill_adjustments_created_by_user_id_users FOREIGN KEY(created_by_user_id) REFERENCES users (id)
);

CREATE INDEX ix_bill_adjustments_bill_id ON bill_adjustments (bill_id);

CREATE TABLE bill_items (
    id UUID NOT NULL, 
    bill_id UUID NOT NULL, 
    delivery_date DATE NOT NULL, 
    morning_ml INTEGER NOT NULL, 
    evening_ml INTEGER NOT NULL, 
    total_ml INTEGER NOT NULL, 
    morning_status VARCHAR(20), 
    evening_status VARCHAR(20), 
    applicable_price_per_litre NUMERIC(10, 2) NOT NULL, 
    daily_charge NUMERIC(12, 2) NOT NULL, 
    CONSTRAINT pk_bill_items PRIMARY KEY (id), 
    CONSTRAINT fk_bill_items_bill_id_monthly_bills FOREIGN KEY(bill_id) REFERENCES monthly_bills (id) ON DELETE CASCADE, 
    CONSTRAINT uq_bill_item_bill_date UNIQUE (bill_id, delivery_date)
);

CREATE INDEX ix_bill_items_bill_id ON bill_items (bill_id);

CREATE TYPE correction_request_status AS ENUM ('pending', 'approved', 'rejected');

CREATE TABLE customer_correction_requests (
    id UUID NOT NULL, 
    customer_id UUID NOT NULL, 
    consumption_id UUID, 
    requested_date DATE NOT NULL, 
    session delivery_session NOT NULL, 
    requested_status delivery_status NOT NULL, 
    requested_quantity_ml INTEGER NOT NULL, 
    reason TEXT NOT NULL, 
    status correction_request_status NOT NULL, 
    reviewed_by_user_id UUID, 
    review_notes TEXT, 
    reviewed_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_customer_correction_requests PRIMARY KEY (id), 
    CONSTRAINT ck_customer_correction_requests_req_status_matches_quantity CHECK ((requested_status = 'not_taken' AND requested_quantity_ml = 0) OR (requested_status = 'delivered' AND requested_quantity_ml > 0)), 
    CONSTRAINT ck_customer_correction_requests_non_negative_req_ml CHECK (requested_quantity_ml >= 0), 
    CONSTRAINT fk_customer_correction_requests_consumption_id_daily_co_bab9 FOREIGN KEY(consumption_id) REFERENCES daily_consumption (id) ON DELETE SET NULL, 
    CONSTRAINT fk_customer_correction_requests_customer_id_customers FOREIGN KEY(customer_id) REFERENCES customers (id) ON DELETE CASCADE, 
    CONSTRAINT fk_customer_correction_requests_reviewed_by_user_id_users FOREIGN KEY(reviewed_by_user_id) REFERENCES users (id)
);

CREATE INDEX ix_customer_correction_requests_customer_id ON customer_correction_requests (customer_id);

CREATE INDEX ix_customer_correction_requests_requested_date ON customer_correction_requests (requested_date);

CREATE INDEX ix_customer_correction_requests_status ON customer_correction_requests (status);

CREATE TABLE invoice_file_records (
    id UUID NOT NULL, 
    bill_id UUID NOT NULL, 
    storage_backend VARCHAR(32) NOT NULL, 
    object_key VARCHAR(500) NOT NULL, 
    file_name VARCHAR(255) NOT NULL, 
    content_type VARCHAR(100) NOT NULL, 
    file_size_bytes INTEGER NOT NULL, 
    sha256_checksum VARCHAR(64) NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_invoice_file_records PRIMARY KEY (id), 
    CONSTRAINT fk_invoice_file_records_bill_id_monthly_bills FOREIGN KEY(bill_id) REFERENCES monthly_bills (id) ON DELETE CASCADE, 
    CONSTRAINT uq_invoice_file_records_bill_id UNIQUE (bill_id)
);

CREATE TYPE payment_method AS ENUM ('cash', 'upi', 'bank_transfer', 'other');

CREATE TABLE payments (
    id UUID NOT NULL, 
    payment_number VARCHAR(40) NOT NULL, 
    customer_id UUID NOT NULL, 
    bill_id UUID, 
    amount NUMERIC(12, 2) NOT NULL, 
    payment_date DATE NOT NULL, 
    payment_method payment_method NOT NULL, 
    reference_id VARCHAR(100), 
    received_by_user_id UUID NOT NULL, 
    notes TEXT, 
    is_voided BOOLEAN NOT NULL, 
    void_reason TEXT, 
    voided_by_user_id UUID, 
    voided_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_payments PRIMARY KEY (id), 
    CONSTRAINT ck_payments_positive_payment_amount CHECK (amount > 0), 
    CONSTRAINT fk_payments_bill_id_monthly_bills FOREIGN KEY(bill_id) REFERENCES monthly_bills (id) ON DELETE SET NULL, 
    CONSTRAINT fk_payments_customer_id_customers FOREIGN KEY(customer_id) REFERENCES customers (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_payments_received_by_user_id_users FOREIGN KEY(received_by_user_id) REFERENCES users (id), 
    CONSTRAINT fk_payments_voided_by_user_id_users FOREIGN KEY(voided_by_user_id) REFERENCES users (id)
);

CREATE INDEX ix_payments_bill_id ON payments (bill_id);

CREATE INDEX ix_payments_customer_id ON payments (customer_id);

CREATE INDEX ix_payments_is_voided ON payments (is_voided);

CREATE INDEX ix_payments_payment_date ON payments (payment_date);

CREATE UNIQUE INDEX ix_payments_payment_number ON payments (payment_number);

CREATE TYPE whatsapp_status AS ENUM ('queued', 'sent', 'delivered', 'read', 'failed', 'not_configured');

CREATE TABLE whatsapp_logs (
    id UUID NOT NULL, 
    customer_id UUID NOT NULL, 
    bill_id UUID, 
    recipient_phone VARCHAR(24) NOT NULL, 
    message_type VARCHAR(32) NOT NULL, 
    message_body TEXT NOT NULL, 
    media_filename VARCHAR(255), 
    provider VARCHAR(32) NOT NULL, 
    provider_message_id VARCHAR(120), 
    status whatsapp_status NOT NULL, 
    error_code VARCHAR(64), 
    error_message TEXT, 
    attempt_count INTEGER NOT NULL, 
    max_attempts INTEGER NOT NULL, 
    next_retry_at TIMESTAMP WITH TIME ZONE, 
    idempotency_key VARCHAR(120), 
    sent_at TIMESTAMP WITH TIME ZONE, 
    delivered_at TIMESTAMP WITH TIME ZONE, 
    read_at TIMESTAMP WITH TIME ZONE, 
    created_by_user_id UUID, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_whatsapp_logs PRIMARY KEY (id), 
    CONSTRAINT fk_whatsapp_logs_bill_id_monthly_bills FOREIGN KEY(bill_id) REFERENCES monthly_bills (id) ON DELETE SET NULL, 
    CONSTRAINT fk_whatsapp_logs_created_by_user_id_users FOREIGN KEY(created_by_user_id) REFERENCES users (id), 
    CONSTRAINT fk_whatsapp_logs_customer_id_customers FOREIGN KEY(customer_id) REFERENCES customers (id) ON DELETE CASCADE, 
    CONSTRAINT uq_whatsapp_logs_idempotency_key UNIQUE (idempotency_key)
);

CREATE INDEX ix_whatsapp_logs_bill_id ON whatsapp_logs (bill_id);

CREATE INDEX ix_whatsapp_logs_customer_id ON whatsapp_logs (customer_id);

CREATE INDEX ix_whatsapp_logs_provider_message_id ON whatsapp_logs (provider_message_id);

CREATE INDEX ix_whatsapp_logs_status ON whatsapp_logs (status);

CREATE TABLE payment_allocations (
    id UUID NOT NULL, 
    payment_id UUID NOT NULL, 
    bill_id UUID, 
    allocated_amount NUMERIC(12, 2) NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_payment_allocations PRIMARY KEY (id), 
    CONSTRAINT ck_payment_allocations_positive_allocated_amount CHECK (allocated_amount > 0), 
    CONSTRAINT fk_payment_allocations_bill_id_monthly_bills FOREIGN KEY(bill_id) REFERENCES monthly_bills (id) ON DELETE CASCADE, 
    CONSTRAINT fk_payment_allocations_payment_id_payments FOREIGN KEY(payment_id) REFERENCES payments (id) ON DELETE CASCADE
);

CREATE INDEX ix_payment_allocations_bill_id ON payment_allocations (bill_id);

CREATE INDEX ix_payment_allocations_payment_id ON payment_allocations (payment_id);

INSERT INTO alembic_version (version_num) VALUES ('6e4fa41dbe3f') RETURNING alembic_version.version_num;

-- Running upgrade 6e4fa41dbe3f -> d7322b8bab37

ALTER TABLE customers ADD COLUMN is_deleted BOOLEAN DEFAULT false NOT NULL;

ALTER TABLE customers ADD COLUMN deleted_at TIMESTAMP WITH TIME ZONE;

ALTER TABLE customers ADD COLUMN deleted_by_user_id UUID;

ALTER TABLE customers ADD COLUMN deletion_reason TEXT;

CREATE INDEX ix_customers_is_deleted ON customers (is_deleted);

ALTER TABLE customers ADD CONSTRAINT fk_customers_deleted_by_user_id_users FOREIGN KEY(deleted_by_user_id) REFERENCES users (id) ON DELETE SET NULL;

ALTER TABLE user_sessions ADD COLUMN previous_refresh_jti VARCHAR(64);

ALTER TABLE user_sessions ADD COLUMN previous_access_jti VARCHAR(64);

ALTER TABLE user_sessions ADD COLUMN rotated_at TIMESTAMP WITH TIME ZONE;

ALTER TABLE user_sessions ADD COLUMN last_seen_at TIMESTAMP WITH TIME ZONE;

CREATE INDEX ix_user_sessions_previous_access_jti ON user_sessions (previous_access_jti);

CREATE INDEX ix_user_sessions_previous_refresh_jti ON user_sessions (previous_refresh_jti);

ALTER TABLE users ADD COLUMN email VARCHAR(160);

CREATE INDEX ix_users_email ON users (email);

UPDATE alembic_version SET version_num='d7322b8bab37' WHERE alembic_version.version_num = '6e4fa41dbe3f';

-- Running upgrade d7322b8bab37 -> fb4864bf4097

COMMIT;

ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'manager';

BEGIN;

CREATE TABLE manager_activity_logs (
    id UUID NOT NULL, 
    manager_user_id UUID, 
    action VARCHAR(80) NOT NULL, 
    target_admin_user_id UUID, 
    details JSONB, 
    ip_address VARCHAR(64), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_manager_activity_logs PRIMARY KEY (id), 
    CONSTRAINT fk_manager_activity_logs_manager_user_id_users FOREIGN KEY(manager_user_id) REFERENCES users (id) ON DELETE SET NULL, 
    CONSTRAINT fk_manager_activity_logs_target_admin_user_id_users FOREIGN KEY(target_admin_user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_manager_activity_logs_action ON manager_activity_logs (action);

CREATE INDEX ix_manager_activity_logs_created_at ON manager_activity_logs (created_at);

CREATE INDEX ix_manager_activity_logs_manager_user_id ON manager_activity_logs (manager_user_id);

CREATE INDEX ix_manager_activity_logs_target_admin_user_id ON manager_activity_logs (target_admin_user_id);

ALTER TABLE users ADD COLUMN mobile_number VARCHAR(20);

ALTER TABLE users ADD COLUMN created_by UUID;

CREATE INDEX ix_users_created_by ON users (created_by);

CREATE INDEX ix_users_mobile_number ON users (mobile_number);

CREATE UNIQUE INDEX uq_users_email_lower ON users (lower(email)) WHERE email IS NOT NULL;

ALTER TABLE users ADD CONSTRAINT fk_users_created_by_users FOREIGN KEY(created_by) REFERENCES users (id) ON DELETE SET NULL;

UPDATE business_settings SET dairy_name = 'Bill My Milk',     tagline = 'Smart Milk Billing & Delivery Management' WHERE dairy_name = 'DairyFlow Dairy Farm';

UPDATE alembic_version SET version_num='fb4864bf4097' WHERE alembic_version.version_num = 'd7322b8bab37';

-- Running upgrade fb4864bf4097 -> 405c1b2c0e9f

CREATE TABLE stored_files (
    id UUID NOT NULL, 
    object_key VARCHAR(500) NOT NULL, 
    content_type VARCHAR(100) NOT NULL, 
    file_size_bytes INTEGER NOT NULL, 
    sha256_checksum VARCHAR(64) NOT NULL, 
    content BYTEA NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_stored_files PRIMARY KEY (id), 
    CONSTRAINT ck_stored_files_positive_stored_file_size CHECK (file_size_bytes > 0)
);

CREATE UNIQUE INDEX ix_stored_files_object_key ON stored_files (object_key);

UPDATE alembic_version SET version_num='405c1b2c0e9f' WHERE alembic_version.version_num = 'fb4864bf4097';

-- Running upgrade 405c1b2c0e9f -> 20b163c3c928

CREATE TABLE staff_daily_route_completions (
    id UUID NOT NULL, 
    staff_id UUID NOT NULL, 
    customer_id UUID NOT NULL, 
    route_date DATE NOT NULL, 
    is_completed BOOLEAN NOT NULL, 
    completed_at TIMESTAMP WITH TIME ZONE, 
    completed_by_user_id UUID, 
    notes VARCHAR(255), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_staff_daily_route_completions PRIMARY KEY (id), 
    CONSTRAINT fk_staff_daily_route_completions_completed_by_user_id_users FOREIGN KEY(completed_by_user_id) REFERENCES users (id) ON DELETE SET NULL, 
    CONSTRAINT fk_staff_daily_route_completions_customer_id_customers FOREIGN KEY(customer_id) REFERENCES customers (id) ON DELETE CASCADE, 
    CONSTRAINT fk_staff_daily_route_completions_staff_id_staff_profiles FOREIGN KEY(staff_id) REFERENCES staff_profiles (id) ON DELETE CASCADE, 
    CONSTRAINT uq_staff_route_completion_staff_cust_date UNIQUE (staff_id, customer_id, route_date)
);

CREATE INDEX ix_staff_daily_route_completions_customer_id ON staff_daily_route_completions (customer_id);

CREATE INDEX ix_staff_daily_route_completions_route_date ON staff_daily_route_completions (route_date);

CREATE INDEX ix_staff_daily_route_completions_staff_id ON staff_daily_route_completions (staff_id);

CREATE INDEX ix_staff_route_completion_staff_date ON staff_daily_route_completions (staff_id, route_date);

CREATE TABLE staff_daily_route_items (
    id UUID NOT NULL, 
    staff_id UUID NOT NULL, 
    customer_id UUID NOT NULL, 
    position INTEGER NOT NULL, 
    notes VARCHAR(255), 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_staff_daily_route_items PRIMARY KEY (id), 
    CONSTRAINT ck_staff_daily_route_items_positive_route_position CHECK (position >= 1), 
    CONSTRAINT fk_staff_daily_route_items_customer_id_customers FOREIGN KEY(customer_id) REFERENCES customers (id) ON DELETE CASCADE, 
    CONSTRAINT fk_staff_daily_route_items_staff_id_staff_profiles FOREIGN KEY(staff_id) REFERENCES staff_profiles (id) ON DELETE CASCADE, 
    CONSTRAINT uq_staff_route_staff_customer UNIQUE (staff_id, customer_id), 
    CONSTRAINT uq_staff_route_staff_position UNIQUE (staff_id, position)
);

CREATE INDEX ix_staff_daily_route_items_customer_id ON staff_daily_route_items (customer_id);

CREATE INDEX ix_staff_daily_route_items_staff_id ON staff_daily_route_items (staff_id);

CREATE INDEX ix_staff_route_staff_position ON staff_daily_route_items (staff_id, position);

CREATE TABLE staff_daily_route_runs (
    id UUID NOT NULL, 
    staff_id UUID NOT NULL, 
    route_date DATE NOT NULL, 
    status VARCHAR(20) NOT NULL, 
    started_at TIMESTAMP WITH TIME ZONE, 
    completed_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_staff_daily_route_runs PRIMARY KEY (id), 
    CONSTRAINT ck_staff_daily_route_runs_valid_route_run_status CHECK (status IN ('not_started', 'in_progress', 'completed')), 
    CONSTRAINT fk_staff_daily_route_runs_staff_id_staff_profiles FOREIGN KEY(staff_id) REFERENCES staff_profiles (id) ON DELETE CASCADE, 
    CONSTRAINT uq_staff_route_run_staff_date UNIQUE (staff_id, route_date)
);

CREATE INDEX ix_staff_daily_route_runs_route_date ON staff_daily_route_runs (route_date);

CREATE INDEX ix_staff_daily_route_runs_staff_id ON staff_daily_route_runs (staff_id);

UPDATE alembic_version SET version_num='20b163c3c928' WHERE alembic_version.version_num = '405c1b2c0e9f';

-- Running upgrade 20b163c3c928 -> 79b909306111

CREATE INDEX ix_customers_deleted_active_name ON customers (is_deleted, is_active, full_name);

DROP INDEX ix_daily_consumption_customer_id;

DROP INDEX ix_daily_consumption_delivery_date;

DROP INDEX ix_daily_consumption_staff_id;

CREATE INDEX ix_daily_consumption_staff_date ON daily_consumption (staff_id, delivery_date);

CREATE INDEX ix_milk_price_customer_from ON milk_price_history (customer_id, effective_from);

CREATE INDEX ix_monthly_bills_current_created ON monthly_bills (created_at) WHERE is_current = true;

CREATE INDEX ix_monthly_bills_customer_current_period ON monthly_bills (customer_id, is_current, billing_year, billing_month);

CREATE INDEX ix_payments_active_date_created ON payments (payment_date, created_at) WHERE is_voided = false;

CREATE INDEX ix_payments_customer_voided ON payments (customer_id, is_voided);

CREATE INDEX ix_staff_assignments_staff_active_customer ON staff_assignments (staff_id, customer_id) WHERE is_active = true;

DROP INDEX ix_staff_daily_route_completions_staff_id;

DROP INDEX ix_staff_daily_route_items_staff_id;

DROP INDEX ix_staff_route_staff_position;

DROP INDEX ix_staff_daily_route_runs_staff_id;

CREATE INDEX ix_user_sessions_active_user ON user_sessions (user_id) WHERE revoked_at IS NULL;

UPDATE alembic_version SET version_num='79b909306111' WHERE alembic_version.version_num = '20b163c3c928';

-- Running upgrade 79b909306111 -> 7c4f3a07319e

ALTER TABLE users ADD COLUMN google_sub VARCHAR(128);

ALTER TABLE users ADD COLUMN google_linked_at TIMESTAMP WITH TIME ZONE;

CREATE UNIQUE INDEX uq_users_google_sub ON users (google_sub) WHERE google_sub IS NOT NULL;

UPDATE alembic_version SET version_num='7c4f3a07319e' WHERE alembic_version.version_num = '79b909306111';

-- Running upgrade 7c4f3a07319e -> cdcf43807203

ALTER TABLE customers ADD COLUMN regular_milk_quantity_litres NUMERIC(6, 3);

ALTER TABLE customers ADD CONSTRAINT ck_customers_positive_regular_milk_quantity CHECK (regular_milk_quantity_litres IS NULL OR regular_milk_quantity_litres > 0);

ALTER TABLE daily_consumption ADD COLUMN entry_type VARCHAR(20);

ALTER TABLE daily_consumption ADD COLUMN amount NUMERIC(12, 2);

ALTER TABLE daily_consumption ADD CONSTRAINT ck_daily_consumption_valid_delivery_entry_type CHECK (entry_type IS NULL OR entry_type IN ('REGULAR', 'ADD', 'NOT_TAKEN'));

ALTER TABLE daily_consumption ADD CONSTRAINT ck_daily_consumption_non_negative_delivery_amount CHECK (amount IS NULL OR amount >= 0);

UPDATE alembic_version SET version_num='cdcf43807203' WHERE alembic_version.version_num = '7c4f3a07319e';

COMMIT;

