import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertCircle,
  Clock,
  Download,
  IndianRupee,
  Milk,
  TrendingUp,
  UserCheck,
  Users,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { PageSkeleton } from '../../components/PageSkeleton';
import { StatusBadge } from '../../components/StatusBadge';
import { useToast } from '../../context/ToastContext';
import { api, downloadBlobFromApi, extractApiError, isRequestCanceled } from '../../services/api';
import { MonthlyBill, PaymentRecord, StaffDailyStats } from '../../types';
import { formatINR, formatLitres, formatMonthYear } from '../../utils/format';

interface AdminDashboardData {
  business_date: string;
  customers: { total: number; active: number; inactive: number };
  total_staff: number;
  today_supply: {
    morning_litres: string;
    evening_litres: string;
    total_litres: string;
  };
  current_month: {
    year: number;
    month: number;
    total_litres: string;
    accrued_amount: string;
    billed_amount: string;
  };
  financials: {
    total_collected: string;
    total_outstanding: string;
  };
  pending_deliveries: { morning: number; evening: number; total: number };
  pending_correction_requests: number;
  recent_invoices: MonthlyBill[];
  recent_payments: PaymentRecord[];
  staff_completion_stats: StaffDailyStats[];
  delivery_trend: Array<{
    date: string;
    morning_litres: number;
    evening_litres: number;
    total_litres: number;
  }>;
}

export const AdminDashboardPage: React.FC = () => {
  const [data, setData] = useState<AdminDashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const { showToast } = useToast();

  useEffect(() => {
    const controller = new AbortController();
    (async () => {
      try {
        const resp = await api.get('/admin/dashboard', { signal: controller.signal });
        if (!controller.signal.aborted) setData(resp.data?.data ?? null);
      } catch (err) {
        if (!isRequestCanceled(err) && !controller.signal.aborted) {
          setError(extractApiError(err, 'Failed to load dashboard.'));
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    })();
    return () => {
      controller.abort();
    };
  }, []);

  if (loading) return <PageSkeleton label="Loading live dairy metrics..." />;
  if (error || !data) {
    return (
      <div className="rounded-2xl border border-red-200 bg-red-50 p-6 text-sm text-red-800">
        {error || 'No dashboard data available.'}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Dairy Operations Overview</h1>
          <p className="text-sm text-slate-500">
            Live business telemetry for {data.business_date} (Asia/Kolkata)
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link
            to="/admin/deliveries"
            className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            View Deliveries
          </Link>
          <Link
            to="/admin/billing"
            className="rounded-xl bg-brand-700 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-800"
          >
            Generate Bills
          </Link>
        </div>
      </div>

      {/* KPI Grid */}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Customers
            </span>
            <Users className="h-4 w-4 text-brand-700" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900">
            {data.customers.total}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {data.customers.active} active • {data.customers.inactive} inactive •{' '}
            {data.total_staff} active staff
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Today&apos;s Milk Supply
            </span>
            <Milk className="h-4 w-4 text-brand-700" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900">
            {formatLitres(data.today_supply.total_litres)}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            Morning {formatLitres(data.today_supply.morning_litres)} • Evening{' '}
            {formatLitres(data.today_supply.evening_litres)}
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              {formatMonthYear(data.current_month.year, data.current_month.month)}
            </span>
            <TrendingUp className="h-4 w-4 text-brand-700" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900">
            {formatLitres(data.current_month.total_litres)}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            Accrued {formatINR(data.current_month.accrued_amount)} • Billed{' '}
            {formatINR(data.current_month.billed_amount)}
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Collections &amp; Balance
            </span>
            <IndianRupee className="h-4 w-4 text-brand-700" />
          </div>
          <div className="mt-2 text-2xl font-bold text-brand-700">
            {formatINR(data.financials.total_collected)}
          </div>
          <div className="mt-1 text-xs text-slate-600">
            Outstanding:{' '}
            <span className="font-semibold text-amber-700">
              {formatINR(data.financials.total_outstanding)}
            </span>
          </div>
        </div>
      </div>

      {/* Action Alerts */}
      {(data.pending_deliveries.total > 0 || data.pending_correction_requests > 0) && (
        <div className="grid gap-4 sm:grid-cols-2">
          <Link
            to="/admin/deliveries"
            className="flex items-center justify-between rounded-2xl border border-amber-200 bg-amber-50 px-5 py-4 transition hover:bg-amber-100/70"
          >
            <div className="flex items-center gap-3">
              <Clock className="h-5 w-5 text-amber-700" />
              <div>
                <div className="text-sm font-semibold text-amber-950">
                  {data.pending_deliveries.total} Pending Delivery Entries Today
                </div>
                <div className="text-xs text-amber-800">
                  Morning: {data.pending_deliveries.morning} • Evening:{' '}
                  {data.pending_deliveries.evening}
                </div>
              </div>
            </div>
            <span className="text-xs font-semibold text-amber-900">Review →</span>
          </Link>

          <Link
            to="/admin/deliveries"
            className="flex items-center justify-between rounded-2xl border border-slate-200 bg-white px-5 py-4 transition hover:bg-slate-50"
          >
            <div className="flex items-center gap-3">
              <AlertCircle className="h-5 w-5 text-brand-700" />
              <div>
                <div className="text-sm font-semibold text-slate-900">
                  {data.pending_correction_requests} Customer Correction Request(s)
                </div>
                <div className="text-xs text-slate-500">
                  Awaiting administrator review
                </div>
              </div>
            </div>
            <span className="text-xs font-semibold text-brand-700">Inspect →</span>
          </Link>
        </div>
      )}

      {/* Chart + Staff Completion */}
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm lg:col-span-2">
          <h2 className="text-base font-bold text-slate-900">
            14-Day Morning vs Evening Milk Supply (Litres)
          </h2>
          <div className="mt-4 h-72 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.delivery_trend}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis
                  dataKey="date"
                  tickFormatter={(v) => String(v).slice(5)}
                  tick={{ fontSize: 11 }}
                />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Legend />
                <Bar
                  dataKey="morning_litres"
                  name="Morning (L)"
                  stackId="a"
                  fill="#13603E"
                  radius={[0, 0, 0, 0]}
                />
                <Bar
                  dataKey="evening_litres"
                  name="Evening (L)"
                  stackId="a"
                  fill="#49B47E"
                  radius={[4, 4, 0, 0]}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-bold text-slate-900">Staff Completion Today</h2>
            <UserCheck className="h-4 w-4 text-brand-700" />
          </div>
          <div className="mt-4 space-y-4">
            {data.staff_completion_stats.length === 0 ? (
              <p className="text-sm text-slate-500">No active delivery staff yet.</p>
            ) : (
              data.staff_completion_stats.map((st) => (
                <div key={st.staff_id} className="space-y-1.5">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-slate-800">{st.full_name}</span>
                    <span className="text-slate-500">
                      {st.completion_percentage}% ({st.pending_entries} pending)
                    </span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                    <div
                      className="h-full rounded-full bg-brand-600"
                      style={{ width: `${Math.min(100, st.completion_percentage)}%` }}
                    />
                  </div>
                  <div className="text-[11px] text-slate-500">
                    {st.assigned_customers} customers • {formatLitres(st.total_litres)} delivered
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {/* Recent Invoices & Payments */}
      <div className="grid gap-6 lg:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-base font-bold text-slate-900">Recent Invoices</h2>
            <Link to="/admin/billing" className="text-xs font-semibold text-brand-700">
              All Invoices →
            </Link>
          </div>
          {data.recent_invoices.length === 0 ? (
            <p className="text-sm text-slate-500">No invoices generated yet.</p>
          ) : (
            <div className="divide-y divide-slate-100">
              {data.recent_invoices.map((bill) => (
                <div
                  key={bill.id}
                  className="flex items-center justify-between gap-2 py-2.5 text-sm"
                >
                  <div>
                    <div className="font-semibold text-slate-900">
                      {bill.invoice_number} • {bill.customer_name}
                    </div>
                    <div className="text-xs text-slate-500">
                      {formatMonthYear(bill.billing_year, bill.billing_month)} • Due{' '}
                      {formatINR(bill.balance_due)}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge status={bill.payment_status} />
                    <button
                      type="button"
                      onClick={() =>
                        downloadBlobFromApi(
                          `/invoices/${bill.id}/download`,
                          `${bill.invoice_number}.pdf`
                        ).catch((e) => showToast(extractApiError(e), 'error'))
                      }
                      className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-brand-700"
                      title="Download PDF"
                    >
                      <Download className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-base font-bold text-slate-900">Recent Payments</h2>
            <Link to="/admin/payments" className="text-xs font-semibold text-brand-700">
              All Payments →
            </Link>
          </div>
          {data.recent_payments.length === 0 ? (
            <p className="text-sm text-slate-500">No payments recorded yet.</p>
          ) : (
            <div className="divide-y divide-slate-100">
              {data.recent_payments.map((p) => (
                <div
                  key={p.id}
                  className="flex items-center justify-between gap-2 py-2.5 text-sm"
                >
                  <div>
                    <div className="font-semibold text-slate-900">
                      {p.customer_name} ({p.payment_number})
                    </div>
                    <div className="text-xs text-slate-500">
                      {p.payment_date} • {p.payment_method.toUpperCase()}
                      {p.reference_id ? ` • Ref ${p.reference_id}` : ''}
                    </div>
                  </div>
                  <div className="font-bold text-brand-700">{formatINR(p.amount)}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
