import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { App } from '../App';
import { DailyConsumptionTable } from '../components/history/DailyConsumptionTable';
import { PreviousDuesCard } from '../components/history/PreviousDuesCard';
import { AuthProvider } from '../context/AuthContext';
import { ToastProvider } from '../context/ToastContext';
import { ManagerDashboardPage } from '../pages/manager/ManagerDashboardPage';
import { StaffDailyRoutePage } from '../pages/staff/StaffDailyRoutePage';
import {
  api,
  clearSessionTokens,
  CSRF_STORAGE_KEY,
  extractApiError,
  hasStoredSessionHint,
  refreshAccessTokenDetailed,
  resolveApiBaseUrl,
  setSessionTokens,
} from '../services/api';
import { formatINR, formatLitres } from '../utils/format';

describe('Bill My Milk formatting utilities', () => {
  it('formats Indian Rupees accurately', () => {
    expect(formatINR('123456.7')).toContain('1,23,456.70');
    expect(formatINR(0)).toContain('0.00');
  });

  it('formats millilitres and litres to 3 decimal places', () => {
    expect(formatLitres(1500, true)).toBe('1.500 L');
    expect(formatLitres('2.25')).toBe('2.250 L');
  });
});

describe('LoginPage & ManagerPortal validation, branding, and session persistence', () => {
  beforeEach(() => {
    clearSessionTokens();
    vi.restoreAllMocks();
  });

  it('renders Bill My Milk sign in screen with Manager Login link and validates submission', async () => {
    window.history.pushState({}, '', '/login');
    render(<App />);
    expect(await screen.findByText(/Sign in to Bill My Milk/i)).toBeInTheDocument();
    expect(screen.getAllByText(/Smart Milk Billing & Delivery Management/i).length).toBeGreaterThanOrEqual(1);

    const managerLink = screen.getByRole('link', { name: /Manager Login/i });
    expect(managerLink).toHaveAttribute('href', '/manager/login');

    const submitBtn = screen.getByRole('button', { name: /sign in/i });
    await userEvent.click(submitBtn);

    expect(
      await screen.findByText(/Username is required\./i)
    ).toBeInTheDocument();
    expect(await screen.findByText(/Password is required/i)).toBeInTheDocument();
  });

  it('renders dedicated Manager Login portal with password visibility toggle and validation', async () => {
    window.history.pushState({}, '', '/manager/login');
    render(<App />);
    expect(await screen.findByRole('heading', { name: /Manager Login/i })).toBeInTheDocument();
    expect(screen.getByText(/Authorized Manager Governance Portal Only/i)).toBeInTheDocument();

    const pwInput = screen.getByLabelText(/^Password$/i) as HTMLInputElement;
    expect(pwInput.type).toBe('password');
    const toggleBtn = screen.getByRole('button', { name: /Show password/i });
    await userEvent.click(toggleBtn);
    expect(pwInput.type).toBe('text');

    const submitBtn = screen.getByRole('button', { name: /Sign In to Manager Portal/i });
    await userEvent.click(submitBtn);
    expect(
      await screen.findByText(/Manager email or username is required/i)
    ).toBeInTheDocument();
  });

  it('preserves session hint across network error and clears only on genuine 401/403', async () => {
    setSessionTokens('mem-token', 'csrf-token-123');
    expect(localStorage.getItem(CSRF_STORAGE_KEY)).toBe('csrf-token-123');
    expect(hasStoredSessionHint()).toBe(true);

    const axiosMod = await import('axios');
    const spy = vi.spyOn(axiosMod.default, 'post').mockRejectedValueOnce(
      Object.assign(new Error('Network Error'), { isAxiosError: true })
    );

    const netRes = await refreshAccessTokenDetailed();
    expect(netRes.status).toBe('network_error');
    expect(hasStoredSessionHint()).toBe(true);

    spy.mockRejectedValueOnce(
      Object.assign(new Error('Unauthorized'), {
        isAxiosError: true,
        response: { status: 401, data: { code: 'SESSION_REVOKED' } },
      })
    );
    const authRes = await refreshAccessTokenDetailed();
    expect(authRes.status).toBe('unauthenticated');
    expect(hasStoredSessionHint()).toBe(false);
  });
});

describe('Customer monthly history components', () => {
  it('renders Delivered, Not Taken, and Missing day states and accurate previous dues', async () => {
    const onCorrect = vi.fn();
    render(
      <MemoryRouter>
        <div>
          <PreviousDuesCard
            balance={{
              year: 2026,
              month: 2,
              period_label: 'February 2026',
              opening_balance_total: '100.00',
              unpaid_opening_balance: '0.00',
              previous_month: {
                year: 2026,
                month: 1,
                label: 'January 2026',
                status: 'billed',
                invoice_number: 'DF-2026-0001',
                payment_status: 'partially_paid',
                billed_amount: '120.00',
                paid_amount: '40.00',
                due_amount: '80.00',
                unbilled_charges: '0.00',
              },
              earlier_prior_dues: '0.00',
              total_prior_dues: '80.00',
              prior_unbilled_accrued: '0.00',
              selected_month: {
                has_bill: false,
                bill_id: null,
                invoice_number: null,
                bill_status: 'unbilled',
                payment_status: 'unbilled',
                milk_charges: '90.00',
                live_accrued_charges: '90.00',
                adjustments_amount: '0.00',
                own_charges: '90.00',
                paid_allocated: '0.00',
                own_due: '90.00',
              },
              payments_in_month: '0.00',
              unallocated_advance: '0.00',
              net_payable: '170.00',
              overall_outstanding_balance: '170.00',
            }}
          />
          <DailyConsumptionTable
            canCorrect
            onCorrectDelivery={onCorrect}
            days={[
              {
                date: '2026-02-01',
                day: 1,
                weekday: 'Sun',
                in_service: true,
                is_future: false,
                morning_state: 'delivered',
                evening_state: 'not_scheduled',
                morning: {
                  id: 'del-1',
                  customer_id: 'c-1',
                  customer_name: 'Vikram Patel',
                  customer_code: 'CUST-0001',
                  area: 'North',
                  staff_id: 's-1',
                  staff_name: 'Ramesh',
                  delivery_date: '2026-02-01',
                  session: 'morning',
                  status: 'delivered',
                  quantity_ml: 1500,
                  quantity_litres: '1.500',
                  applicable_price_per_litre: '60.00',
                  charge: '90.00',
                  notes: null,
                  is_corrected: false,
                  correction_reason: null,
                  corrected_at: null,
                  created_at: null,
                },
                evening: null,
                day_total_ml: 1500,
                day_total_litres: '1.500',
                effective_price_per_litre: '60.00',
                day_charge: '90.00',
                has_correction: false,
              },
              {
                date: '2026-02-02',
                day: 2,
                weekday: 'Mon',
                in_service: true,
                is_future: false,
                morning_state: 'not_taken',
                evening_state: 'not_scheduled',
                morning: null,
                evening: null,
                day_total_ml: 0,
                day_total_litres: '0.000',
                effective_price_per_litre: '60.00',
                day_charge: '0.00',
                has_correction: false,
              },
              {
                date: '2026-02-03',
                day: 3,
                weekday: 'Tue',
                in_service: true,
                is_future: false,
                morning_state: 'missing',
                evening_state: 'not_scheduled',
                morning: null,
                evening: null,
                day_total_ml: 0,
                day_total_litres: '0.000',
                effective_price_per_litre: '60.00',
                day_charge: '0.00',
                has_correction: false,
              },
            ]}
          />
        </div>
      </MemoryRouter>
    );

    expect(screen.getByText(/January 2026 Due/i)).toBeInTheDocument();
    expect(screen.getByText(/DF-2026-0001/i)).toBeInTheDocument();
    expect(screen.getAllByText(/80\.00/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Not Taken/i)).toBeInTheDocument();
    expect(screen.getByText(/Missing/i)).toBeInTheDocument();
    expect(screen.getAllByText(/1\.500 L/).length).toBeGreaterThanOrEqual(1);

    const editBtn = screen.getByTitle('Edit / Correct delivery');
    fireEvent.click(editBtn);
    await waitFor(() => expect(onCorrect).toHaveBeenCalledTimes(1));
  });
});

describe('ManagerDashboardPage admin-only governance portal', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('displays admin governance stats without dairy business data and validates Create Admin modal', async () => {
    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url.startsWith('/manager/dashboard')) {
        return {
          data: {
            data: {
              stats: { total_admins: 2, active_admins: 1, inactive_admins: 1 },
              recent_activities: [],
            },
          },
        } as never;
      }
      if (url.startsWith('/manager/admins')) {
        return {
          data: { data: [], meta: { page: 1, per_page: 10, total: 0 } },
        } as never;
      }
      if (url.startsWith('/manager/activity-logs')) {
        return {
          data: { data: [], meta: { page: 1, per_page: 10, total: 0 } },
        } as never;
      }
      throw new Error(`Unexpected GET ${url}`);
    });

    render(
      <MemoryRouter>
        <ToastProvider>
          <AuthProvider>
            <ManagerDashboardPage />
          </AuthProvider>
        </ToastProvider>
      </MemoryRouter>
    );

    expect(await screen.findByText(/Manager Authorization Portal/i)).toBeInTheDocument();
    expect(screen.getByText(/Total Admin Accounts/i)).toBeInTheDocument();
    expect(screen.getByText(/^Active Admins$/i)).toBeInTheDocument();
    expect(screen.getByText(/^Inactive Admins$/i)).toBeInTheDocument();
    expect(screen.queryByText(/Today's Delivery/i)).not.toBeInTheDocument();

    const createBtn = screen.getAllByRole('button', { name: /Create Admin Account/i })[0];
    await userEvent.click(createBtn);

    expect(await screen.findByText(/Provision an authorized Administrator login for Bill My Milk/i)).toBeInTheDocument();

    await userEvent.type(screen.getByPlaceholderText('Karthik Yadav'), 'New Admin');
    await userEvent.type(screen.getByPlaceholderText('karthik.admin'), 'new_admin');
    await userEvent.type(screen.getByPlaceholderText('admin@example.com'), 'newadmin@billmymilk.com');
    await userEvent.type(screen.getByPlaceholderText('9876543210'), '9876543210');
    await userEvent.type(screen.getByPlaceholderText(/8\+ chars, letters & numbers/i), 'AdminPass123');
    await userEvent.type(screen.getByPlaceholderText('Re-enter password'), 'DifferentPass123');

    await userEvent.click(screen.getByRole('button', { name: /^Create Admin$/i }));
    expect(await screen.findByText(/Passwords do not match/i)).toBeInTheDocument();
  });
});

describe('Production API URL normalization & user-friendly login error messages', () => {
  beforeEach(() => {
    clearSessionTokens();
    vi.restoreAllMocks();
  });

  it('normalizes VITE_API_BASE_URL with or without trailing slash or /api/v1 suffix', () => {
    expect(resolveApiBaseUrl('')).toBe('/api/v1');
    expect(resolveApiBaseUrl('https://bill-my-milk.onrender.com')).toBe(
      'https://bill-my-milk.onrender.com/api/v1'
    );
    expect(resolveApiBaseUrl('https://bill-my-milk.onrender.com/')).toBe(
      'https://bill-my-milk.onrender.com/api/v1'
    );
    expect(resolveApiBaseUrl('https://bill-my-milk.onrender.com/api/v1/')).toBe(
      'https://bill-my-milk.onrender.com/api/v1'
    );
  });

  it('formats helpful non-secret login errors for 401, 503 cold-start, timeout, and CORS failures', async () => {
    const err401 = Object.assign(new Error('Request failed'), {
      isAxiosError: true,
      response: { status: 401, data: { error: 'Invalid username or password.' } },
    });
    expect(extractApiError(err401)).toBe('Invalid username or password.');

    const err503 = Object.assign(new Error('Service Unavailable'), {
      isAxiosError: true,
      response: { status: 503, data: '' },
    });
    expect(extractApiError(err503)).toMatch(/starting up or temporarily unavailable/i);

    const errTimeout = Object.assign(new Error('timeout'), {
      isAxiosError: true,
      code: 'ECONNABORTED',
    });
    expect(extractApiError(errTimeout)).toMatch(/timed out/i);

    const errCors = Object.assign(new Error('Network Error'), {
      isAxiosError: true,
    });
    expect(extractApiError(errCors)).toMatch(/Unable to reach the Bill My Milk server/i);

    vi.spyOn(api, 'post').mockRejectedValueOnce(err401);
    window.history.pushState({}, '', '/login');
    render(<App />);
    await userEvent.type(
      await screen.findByPlaceholderText(/Enter your username\./i),
      'test_admin'
    );
    await userEvent.type(screen.getByPlaceholderText(/Enter your password/i), 'WrongPass1');
    await userEvent.click(screen.getByRole('button', { name: /sign in/i }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid username or password.');
  });
});

describe('StaffDailyRoutePage workflow (add between, reorder, remove safely, daily completion)', () => {
  beforeEach(() => {
    clearSessionTokens();
    vi.restoreAllMocks();
  });

  const makeRoutePayload = (items: Array<{ id: string; cid: string; name: string; pos: number; completed?: boolean }>, runStatus: 'not_started' | 'in_progress' | 'completed' = 'not_started') => ({
    staff_id: 'staff-1',
    staff_name: 'Ravi Route',
    assigned_area: 'Sector 1',
    can_record_payments: false,
    route_date: '2026-12-09',
    run: {
      id: runStatus === 'not_started' ? null : 'run-1',
      status: runStatus,
      started_at: runStatus === 'not_started' ? null : '2026-12-09T06:00:00+05:30',
      completed_at: null,
    },
    summary: {
      total_stops: items.length,
      completed_stops: items.filter((i) => i.completed).length,
      pending_stops: items.filter((i) => !i.completed).length,
      completion_percentage:
        items.length > 0
          ? Math.round((items.filter((i) => i.completed).length / items.length) * 1000) / 10
          : 0,
    },
    items: items.map((i, idx) => ({
      id: i.id,
      position: idx + 1,
      sequence_number: idx + 1,
      notes: null,
      is_completed: Boolean(i.completed),
      completed_at: i.completed ? '2026-12-09T06:15:00+05:30' : null,
      completion_notes: null,
      customer: {
        id: i.cid,
        customer_code: `CUST-${i.pos}`,
        full_name: i.name,
        whatsapp_number: `987654320${i.pos}`,
        alternate_phone: null,
        address: `House ${i.pos}, Sector 1`,
        area: 'Sector 1',
        milk_type: { id: 'milk-1', name: 'Cow Milk', code: 'cow' },
        current_price_per_litre: '65.00',
        morning_enabled: true,
        evening_enabled: false,
        is_active: true,
        in_service_today: true,
        outstanding_balance: '120.00',
      },
      today_deliveries: {
        morning: {
          id: `del-${i.pos}`,
          status: 'delivered' as const,
          quantity_ml: 1000,
          quantity_litres: '1.000',
        },
        evening: null,
      },
    })),
  });

  it('supports adding between customers, Move Up reordering + Save, safe removal, Start Route, and Mark Completed', async () => {
    const initialItems = [
      { id: 'item-a', cid: 'cust-a', name: 'Customer A', pos: 1 },
      { id: 'item-b', cid: 'cust-b', name: 'Customer B', pos: 2 },
      { id: 'item-c', cid: 'cust-c', name: 'Customer C', pos: 3 },
    ];

    const getSpy = vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url === '/staff-portal/route') {
        return { data: { data: makeRoutePayload(initialItems) } } as never;
      }
      if (url === '/staff-portal/route/available-customers') {
        return {
          data: {
            data: [
              {
                id: 'cust-a',
                customer_code: 'CUST-1',
                full_name: 'Customer A',
                whatsapp_number: '9876543201',
                address: 'House 1',
                area: 'Sector 1',
                milk_type: { id: 'milk-1', name: 'Cow Milk', code: 'cow' },
                current_price_per_litre: '65.00',
                morning_enabled: true,
                evening_enabled: false,
                in_route: true,
                route_position: 1,
              },
              {
                id: 'cust-x',
                customer_code: 'CUST-9',
                full_name: 'Customer X',
                whatsapp_number: '9876543209',
                address: 'House 9',
                area: 'Sector 1',
                milk_type: { id: 'milk-1', name: 'Cow Milk', code: 'cow' },
                current_price_per_litre: '65.00',
                morning_enabled: true,
                evening_enabled: false,
                in_route: false,
                route_position: null,
              },
            ],
          },
        } as never;
      }
      throw new Error(`Unexpected GET ${url}`);
    });

    const postSpy = vi.spyOn(api, 'post').mockImplementation(async (url: string) => {
      if (url === '/staff-portal/route/items') {
        return {
          data: {
            data: makeRoutePayload([
              { id: 'item-a', cid: 'cust-a', name: 'Customer A', pos: 1 },
              { id: 'item-x', cid: 'cust-x', name: 'Customer X', pos: 9 },
              { id: 'item-b', cid: 'cust-b', name: 'Customer B', pos: 2 },
              { id: 'item-c', cid: 'cust-c', name: 'Customer C', pos: 3 },
            ]),
          },
        } as never;
      }
      if (url === '/staff-portal/route/start') {
        return {
          data: { data: makeRoutePayload(initialItems, 'in_progress') },
        } as never;
      }
      if (url === '/staff-portal/route/completions') {
        return {
          data: {
            data: makeRoutePayload(
              [
                { id: 'item-a', cid: 'cust-a', name: 'Customer A', pos: 1, completed: true },
                { id: 'item-b', cid: 'cust-b', name: 'Customer B', pos: 2 },
                { id: 'item-c', cid: 'cust-c', name: 'Customer C', pos: 3 },
              ],
              'in_progress'
            ),
          },
        } as never;
      }
      throw new Error(`Unexpected POST ${url}`);
    });

    const putSpy = vi.spyOn(api, 'put').mockResolvedValue({
      data: {
        data: makeRoutePayload([
          { id: 'item-b', cid: 'cust-b', name: 'Customer B', pos: 2 },
          { id: 'item-a', cid: 'cust-a', name: 'Customer A', pos: 1 },
          { id: 'item-c', cid: 'cust-c', name: 'Customer C', pos: 3 },
        ]),
      },
    } as never);

    const deleteSpy = vi.spyOn(api, 'delete').mockResolvedValue({
      data: {
        data: makeRoutePayload([
          { id: 'item-b', cid: 'cust-b', name: 'Customer B', pos: 2 },
          { id: 'item-c', cid: 'cust-c', name: 'Customer C', pos: 3 },
        ]),
      },
    } as never);

    render(
      <MemoryRouter>
        <ToastProvider>
          <StaffDailyRoutePage />
        </ToastProvider>
      </MemoryRouter>
    );

    expect(await screen.findByText('Customer A')).toBeInTheDocument();
    expect(screen.getByText('Customer B')).toBeInTheDocument();
    expect(screen.getByText('Customer C')).toBeInTheDocument();
    expect(getSpy).toHaveBeenCalledWith('/staff-portal/route', expect.any(Object));

    // Reorder via Move Up on Customer B -> Save Route Order
    await userEvent.click(screen.getByRole('button', { name: /Move Customer B up/i }));
    expect(await screen.findByText(/You changed your route order/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /Save Route Order/i }));
    await waitFor(() =>
      expect(putSpy).toHaveBeenCalledWith('/staff-portal/route/reorder', {
        item_ids: ['item-b', 'item-a', 'item-c'],
      })
    );

    // Start Route & Mark Completed
    await userEvent.click(screen.getByRole('button', { name: /Start Route/i }));
    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith('/staff-portal/route/start', {
        date: expect.any(String),
      })
    );
    const completeBtns = screen.getAllByRole('button', { name: /Mark Completed/i });
    await userEvent.click(completeBtns[0]);
    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith(
        '/staff-portal/route/completions',
        expect.objectContaining({ is_completed: true })
      )
    );

    // Open Add Customer modal & insert Customer X between A and B
    await userEvent.click(screen.getByRole('button', { name: /Add Customer/i }));
    const custXRow = await screen.findByText('Customer X');
    await userEvent.click(custXRow.closest('button')!);
    await userEvent.selectOptions(screen.getByLabelText(/Insert Position/i), '2');
    await userEvent.click(screen.getByRole('button', { name: /Add to Route/i }));
    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith('/staff-portal/route/items', {
        customer_id: 'cust-x',
        position: 2,
        notes: null,
      })
    );

    // Safe remove confirmation dialog check
    await userEvent.click(screen.getByRole('button', { name: /Remove Customer A from route/i }));
    expect(
      await screen.findByText(/the customer record, milk entries, bills, and payment history remain completely intact/i)
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /Remove from Route/i }));
    await waitFor(() =>
      expect(deleteSpy).toHaveBeenCalledWith('/staff-portal/route/items/item-a')
    );
  });
});

describe('Advanced Login System & Google Auth', () => {
  it('switches LOGIN USING dropdown across username, email, and WhatsApp with strict validation and payloads', async () => {
    const postSpy = vi.spyOn(api, 'post').mockResolvedValue({
      data: {
        access_token: 'tok-123',
        user: {
          id: 'u1',
          full_name: 'Customer One',
          username: 'cust1',
          email: 'cust1@example.com',
          mobile_number: '9876543210',
          role: 'customer',
          is_active: true,
          must_change_password: false,
          google_linked: false,
          google_linked_at: null,
        },
      },
    });

    window.history.pushState({}, '', '/login');
    render(<App />);

    const selector = await screen.findByLabelText(/LOGIN USING/i);
    expect(selector).toHaveValue('username');
    const usernameInput = screen.getByPlaceholderText('Enter your username.');
    expect(usernameInput).toBeInTheDocument();
    expect(screen.getByRole('separator', { name: /OR/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Continue with Google/i })).toBeDisabled();

    const passwordInput = screen.getByPlaceholderText(/Enter your password/i);
    await userEvent.type(passwordInput, 'Pass@1234');

    // Username mode rejects '@' / email addresses
    await userEvent.type(usernameInput, 'karthik@gmail.com');
    await userEvent.click(screen.getByRole('button', { name: /sign in/i }));
    expect(
      await screen.findByText(
        /Please enter your username, not an email address\. Select Email Address to log in using your email\./i
      )
    ).toBeInTheDocument();
    expect(postSpy).not.toHaveBeenCalled();

    // Switching Username -> Email clears identifier and validation error, keeps password unchanged
    await userEvent.selectOptions(selector, 'email');
    const emailInput = screen.getByPlaceholderText('Enter your registered email address.');
    expect(emailInput).toHaveValue('');
    expect(passwordInput).toHaveValue('Pass@1234');
    expect(
      screen.queryByText(/Please enter your username, not an email address/i)
    ).not.toBeInTheDocument();

    // Reject invalid email formats
    for (const badEmail of [
      'usergmail.com',
      'user@',
      '@gmail.com',
      'user@gmail',
      'user@gmail.',
      'user@@gmail.com',
      'user @gmail.com',
    ]) {
      await userEvent.clear(emailInput);
      await userEvent.type(emailInput, badEmail);
      await userEvent.click(screen.getByRole('button', { name: /sign in/i }));
      expect(
        await screen.findByText('Please enter a valid email address.')
      ).toBeInTheDocument();
      expect(postSpy).not.toHaveBeenCalled();
    }

    // Valid custom business domain email submits
    await userEvent.clear(emailInput);
    await userEvent.type(emailInput, 'staff@company.co.in');
    await userEvent.click(screen.getByRole('button', { name: /sign in/i }));

    await waitFor(() => {
      expect(postSpy).toHaveBeenCalledWith('/auth/login', {
        identifier_type: 'email',
        identifier: 'staff@company.co.in',
        password: 'Pass@1234',
        portal: 'standard',
      });
    });
  }, 15000);

  it('enforces 10-digit WhatsApp input, auto-clears identifier on dropdown change, and preserves password', async () => {
    const postSpy = vi.spyOn(api, 'post').mockResolvedValue({
      data: {
        access_token: 'tok-123',
        user: {
          id: 'u1',
          full_name: 'Customer One',
          username: 'cust1',
          email: 'cust1@example.com',
          mobile_number: '9876543210',
          role: 'customer',
          is_active: true,
          must_change_password: false,
          google_linked: false,
          google_linked_at: null,
        },
      },
    });

    window.history.pushState({}, '', '/login');
    render(<App />);

    const waSelector = await screen.findByLabelText(/LOGIN USING/i);
    await userEvent.selectOptions(waSelector, 'whatsapp');

    const waInput = screen.getByPlaceholderText('Enter your 10-digit WhatsApp number.');
    expect(waInput).toHaveAttribute('inputmode', 'numeric');
    expect(waInput).toHaveAttribute('maxlength', '10');
    expect(waInput).toHaveAttribute('pattern', '[0-9]{10}');

    const pwInput = screen.getByPlaceholderText(/Enter your password/i);
    const submitBtn = screen.getByRole('button', { name: /sign in/i });

    // Empty WhatsApp error
    await userEvent.type(pwInput, 'Pass@1234');
    await userEvent.click(submitBtn);
    expect(
      await screen.findByText('Please enter your WhatsApp number.')
    ).toBeInTheDocument();

    // Alphabet characters stripped
    await userEvent.type(waInput, '98765abc10');
    expect(waInput).toHaveValue('9876510');
    await userEvent.click(submitBtn);
    expect(
      await screen.findByText('WhatsApp number must contain exactly 10 digits.')
    ).toBeInTheDocument();
    expect(postSpy).not.toHaveBeenCalled();

    // 9 digits rejected
    await userEvent.clear(waInput);
    await userEvent.type(waInput, '987654321');
    expect(waInput).toHaveValue('987654321');
    await userEvent.click(submitBtn);
    expect(
      await screen.findByText('WhatsApp number must contain exactly 10 digits.')
    ).toBeInTheDocument();

    // '+' blocked in UI and >10 digits blocked
    await userEvent.clear(waInput);
    await userEvent.type(waInput, '+91');
    expect(waInput).toHaveValue('91');
    await userEvent.clear(waInput);
    await userEvent.type(waInput, '98765432101');
    expect(waInput).toHaveValue('9876543210');

    // Switching WhatsApp -> Username clears phone number & error while preserving password
    await userEvent.selectOptions(waSelector, 'username');
    const resetUsernameInput = screen.getByPlaceholderText('Enter your username.');
    expect(resetUsernameInput).toHaveValue('');
    expect(pwInput).toHaveValue('Pass@1234');
    expect(
      screen.queryByText('WhatsApp number must contain exactly 10 digits.')
    ).not.toBeInTheDocument();

    // Switch Username -> Email -> WhatsApp clears cleanly and submits valid 10-digit WhatsApp
    await userEvent.type(resetUsernameInput, 'karthik05');
    await userEvent.selectOptions(waSelector, 'email');
    const emailInput2 = screen.getByPlaceholderText('Enter your registered email address.');
    expect(emailInput2).toHaveValue('');
    await userEvent.type(emailInput2, 'user@gmail.com');

    await userEvent.selectOptions(waSelector, 'whatsapp');
    const waInput2 = screen.getByPlaceholderText('Enter your 10-digit WhatsApp number.');
    expect(waInput2).toHaveValue('');
    expect(pwInput).toHaveValue('Pass@1234');

    await userEvent.type(waInput2, '9876543210');
    await userEvent.click(submitBtn);

    await waitFor(() => {
      expect(postSpy).toHaveBeenCalledWith('/auth/login', {
        identifier_type: 'whatsapp',
        identifier: '9876543210',
        password: 'Pass@1234',
        portal: 'standard',
      });
    });
  }, 15000);

  it('invokes POST /auth/google when configured Google Sign-In callback returns credential', async () => {
    vi.stubEnv('VITE_GOOGLE_CLIENT_ID', 'test-client-id.apps.googleusercontent.com');
    let capturedCallback: ((response: { credential?: string }) => void) | undefined;
    (window as unknown as { google?: unknown }).google = {
      accounts: {
        id: {
          initialize: (opts: { callback: (response: { credential?: string }) => void }) => {
            capturedCallback = opts.callback;
          },
          renderButton: (el: HTMLElement) => {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.textContent = 'Continue with Google Mock';
            btn.onclick = () => capturedCallback?.({ credential: 'mock-google-id-token' });
            el.appendChild(btn);
          },
        },
      },
    };

    const postSpy = vi.spyOn(api, 'post').mockResolvedValueOnce({
      data: {
        access_token: 'gtok-123',
        user: {
          id: 'u2',
          full_name: 'Staff Google',
          username: 'staff_g',
          email: 'staff@example.com',
          mobile_number: '9876543211',
          role: 'staff',
          is_active: true,
          must_change_password: false,
          google_linked: true,
          google_linked_at: '2026-12-10T00:00:00Z',
        },
      },
    });

    try {
      window.history.pushState({}, '', '/login');
      render(<App />);

      const gBtn = await screen.findByRole('button', { name: /Continue with Google Mock/i });
      await userEvent.click(gBtn);

      await waitFor(() => {
        expect(postSpy).toHaveBeenCalledWith('/auth/google', {
          credential: 'mock-google-id-token',
          portal: 'standard',
        });
      });
    } finally {
      vi.unstubAllEnvs();
      delete (window as unknown as { google?: unknown }).google;
    }
  });

  it('automatically retries legacy username payload if backend returns 422 identifier Unknown field', async () => {
    const legacyErr = {
      isAxiosError: true,
      response: {
        status: 422,
        data: {
          success: false,
          code: 'VALIDATION_ERROR',
          error: 'Validation failed.',
          details: {
            identifier: ['Unknown field.'],
            identifier_type: ['Unknown field.'],
          },
        },
      },
    };
    const postSpy = vi
      .spyOn(api, 'post')
      .mockRejectedValueOnce(legacyErr)
      .mockResolvedValueOnce({
        data: {
          access_token: 'tok-fallback',
          user: {
            id: 'u-admin',
            full_name: 'Karthik',
            username: 'Karthik',
            email: null,
            mobile_number: null,
            role: 'admin',
            is_active: true,
            must_change_password: false,
            google_linked: false,
            google_linked_at: null,
          },
        },
      });

    window.history.pushState({}, '', '/login');
    render(<App />);

    await userEvent.type(await screen.findByPlaceholderText('Enter your username.'), 'Karthik');
    await userEvent.type(screen.getByPlaceholderText(/Enter your password/i), 'Secret@123');
    await userEvent.click(screen.getByRole('button', { name: /sign in/i }));

    await waitFor(() => {
      expect(postSpy).toHaveBeenNthCalledWith(1, '/auth/login', {
        identifier_type: 'username',
        identifier: 'Karthik',
        password: 'Secret@123',
        portal: 'standard',
      });
      expect(postSpy).toHaveBeenNthCalledWith(2, '/auth/login', {
        username: 'Karthik',
        password: 'Secret@123',
        portal: 'standard',
      });
    });
  }, 15000);
});
