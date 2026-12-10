import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { IndianRupee, Phone, Search } from 'lucide-react';
import { EmptyState } from '../../components/EmptyState';
import { LoadingSpinner } from '../../components/LoadingSpinner';
import { Modal } from '../../components/Modal';
import { StatusBadge } from '../../components/StatusBadge';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import { useDebouncedValue } from '../../hooks/useDebouncedValue';
import { api, extractApiError, isRequestCanceled } from '../../services/api';
import { Customer, DeliveryRecord } from '../../types';
import { formatINR, formatLitres, todayIST } from '../../utils/format';

export const StaffCustomersPage: React.FC = () => {
  const { user } = useAuth();
  const { showToast } = useToast();
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [search, setSearch] = useState('');
  const debouncedSearch = useDebouncedValue(search, 250);
  const [loading, setLoading] = useState(true);
  const [historyCust, setHistoryCust] = useState<Customer | null>(null);
  const [historyRows, setHistoryRows] = useState<DeliveryRecord[]>([]);

  const [payCust, setPayCust] = useState<Customer | null>(null);
  const [payAmount, setPayAmount] = useState('');
  const [payMethod, setPayMethod] = useState<'cash' | 'upi' | 'bank_transfer' | 'other'>('cash');
  const [payRef, setPayRef] = useState('');

  const canRecordPayments = Boolean(user?.staff_profile?.can_record_payments);

  const loadCustomers = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      try {
        const params = new URLSearchParams({ per_page: '100' });
        if (debouncedSearch.trim()) params.set('q', debouncedSearch.trim());
        const resp = await api.get(`/customers?${params.toString()}`, { signal });
        if (signal?.aborted) return;
        setCustomers(resp.data?.data ?? []);
      } catch (err) {
        if (!isRequestCanceled(err)) {
          showToast(extractApiError(err), 'error');
        }
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [debouncedSearch, showToast]
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadCustomers(controller.signal);
    return () => {
      controller.abort();
    };
  }, [loadCustomers]);

  const openHistory = async (c: Customer) => {
    setHistoryCust(c);
    try {
      const resp = await api.get(`/customers/${c.id}/deliveries?per_page=30`);
      setHistoryRows(resp.data?.data ?? []);
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const submitPayment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!payCust) return;
    try {
      await api.post('/payments', {
        customer_id: payCust.id,
        amount: payAmount,
        payment_date: todayIST(),
        payment_method: payMethod,
        reference_id: payRef || null,
      });
      showToast(`Payment recorded for ${payCust.full_name}.`);
      setPayCust(null);
      setPayAmount('');
      setPayRef('');
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">My Assigned Customers</h1>
        <p className="text-sm text-slate-500">
          Only customers explicitly assigned to your route are shown.
        </p>
      </div>

      <div className="relative">
        <Search className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search assigned customers by name, address, or phone..."
          className="w-full rounded-2xl border border-slate-300 bg-white py-2.5 pl-10 pr-4 text-sm"
        />
      </div>

      {loading ? (
        <LoadingSpinner />
      ) : customers.length === 0 ? (
        <EmptyState
          title="No assigned customers found"
          description="Ask your administrator to assign delivery customers to your account."
        />
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          {customers.map((c) => (
            <div
              key={c.id}
              className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm space-y-2"
            >
              <div className="flex items-start justify-between">
                <div>
                  <div className="font-bold text-slate-900">{c.full_name}</div>
                  <div className="text-xs text-slate-500">{c.address}</div>
                </div>
                <StatusBadge status={c.is_active ? 'active' : 'inactive'} />
              </div>
              <div className="flex items-center gap-2 text-xs text-slate-600">
                <Phone className="h-3.5 w-3.5 text-brand-700" />
                <span>{c.whatsapp_number}</span>
                <span>•</span>
                <span>
                  {c.milk_type?.name} ({formatINR(c.current_price_per_litre)}/L)
                </span>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <span className="text-xs font-medium text-brand-800">
                  Schedule:{' '}
                  {[c.morning_enabled ? 'Morning' : null, c.evening_enabled ? 'Evening' : null]
                    .filter(Boolean)
                    .join(' & ')}
                </span>
                <div className="flex gap-1.5">
                  {canRecordPayments && (
                    <button
                      type="button"
                      onClick={() => setPayCust(c)}
                      className="inline-flex items-center gap-1 rounded-lg bg-brand-700 px-2.5 py-1 text-xs font-semibold text-white"
                    >
                      <IndianRupee className="h-3 w-3" /> Collect Pay
                    </button>
                  )}
                  <Link
                    to={`/staff/history/${c.id}`}
                    className="rounded-lg border border-slate-200 px-3 py-1 text-xs font-semibold text-brand-700 hover:bg-brand-50"
                  >
                    Monthly History
                  </Link>
                  <button
                    type="button"
                    onClick={() => openHistory(c)}
                    className="rounded-lg border border-slate-200 px-3 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    Recent Log
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      <Modal
        open={Boolean(historyCust)}
        onClose={() => setHistoryCust(null)}
        title={`Delivery History – ${historyCust?.full_name || ''}`}
      >
        <div className="max-h-80 overflow-y-auto divide-y divide-slate-100 text-sm">
          {historyRows.length === 0 ? (
            <p className="py-6 text-center text-slate-500">No deliveries recorded yet.</p>
          ) : (
            historyRows.map((r) => (
              <div key={r.id} className="flex items-center justify-between py-2">
                <div>
                  <span className="font-semibold">{r.delivery_date}</span>{' '}
                  <span className="capitalize text-slate-500">({r.session})</span>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge status={r.status} />
                  <span className="font-bold">{formatLitres(r.quantity_litres)}</span>
                </div>
              </div>
            ))
          )}
        </div>
      </Modal>

      <Modal
        open={Boolean(payCust)}
        onClose={() => setPayCust(null)}
        title={`Record Payment – ${payCust?.full_name || ''}`}
      >
        <form onSubmit={submitPayment} className="space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700">Amount (₹) *</label>
            <input
              required
              type="number"
              step="0.01"
              min="0.01"
              value={payAmount}
              onChange={(e) => setPayAmount(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">Method *</label>
            <select
              value={payMethod}
              onChange={(e) =>
                setPayMethod(e.target.value as 'cash' | 'upi' | 'bank_transfer' | 'other')
              }
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="cash">Cash</option>
              <option value="upi">UPI</option>
              <option value="bank_transfer">Bank Transfer</option>
              <option value="other">Other</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">Reference ID</label>
            <input
              value={payRef}
              onChange={(e) => setPayRef(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setPayCust(null)}
              className="rounded-xl border border-slate-300 px-4 py-2 text-sm"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-brand-700 px-5 py-2 text-sm font-semibold text-white"
            >
              Record Payment
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
