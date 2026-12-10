import React, { useCallback, useEffect, useState } from 'react';
import { Ban, Plus } from 'lucide-react';
import { DataTable, Column } from '../../components/DataTable';
import { EmptyState } from '../../components/EmptyState';
import { LoadingSpinner } from '../../components/LoadingSpinner';
import { Modal } from '../../components/Modal';
import { StatusBadge } from '../../components/StatusBadge';
import { useToast } from '../../context/ToastContext';
import { api, extractApiError, isRequestCanceled } from '../../services/api';
import { Customer, MonthlyBill, PaginationMeta, PaymentRecord } from '../../types';
import { formatINR, todayIST } from '../../utils/format';

export const PaymentsPage: React.FC = () => {
  const { showToast } = useToast();
  const [payments, setPayments] = useState<PaymentRecord[]>([]);
  const [meta, setMeta] = useState<PaginationMeta | null>(null);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [customerBills, setCustomerBills] = useState<MonthlyBill[]>([]);
  const [loading, setLoading] = useState(true);
  const [page, setPage] = useState(1);

  const [createOpen, setCreateOpen] = useState(false);
  const [form, setForm] = useState({
    customer_id: '',
    bill_id: '',
    amount: '',
    payment_date: todayIST(),
    payment_method: 'upi' as 'cash' | 'upi' | 'bank_transfer' | 'other',
    reference_id: '',
    notes: '',
  });

  const [voidTarget, setVoidTarget] = useState<PaymentRecord | null>(null);
  const [voidReason, setVoidReason] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api
      .get('/customers?per_page=100', { signal: controller.signal })
      .then((custResp) => {
        if (controller.signal.aborted) return;
        const custs: Customer[] = custResp.data?.data ?? [];
        setCustomers(custs);
        if (custs.length > 0) {
          setForm((prev) => (prev.customer_id ? prev : { ...prev, customer_id: custs[0].id }));
        }
      })
      .catch(() => {});
    return () => {
      controller.abort();
    };
  }, []);

  const loadPayments = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      try {
        const payResp = await api.get(`/payments?page=${page}&per_page=20&include_voided=true`, {
          signal,
        });
        if (signal?.aborted) return;
        setPayments(payResp.data?.data ?? []);
        setMeta(payResp.data?.meta ?? null);
      } catch (err) {
        if (!isRequestCanceled(err)) {
          showToast(extractApiError(err), 'error');
        }
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [page, showToast]
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadPayments(controller.signal);
    return () => {
      controller.abort();
    };
  }, [loadPayments]);

  useEffect(() => {
    if (!form.customer_id || !createOpen) return;
    const controller = new AbortController();
    api
      .get(`/customers/${form.customer_id}/bills`, { signal: controller.signal })
      .then((resp) => {
        if (controller.signal.aborted) return;
        const unpaid = (resp.data?.data ?? []).filter(
          (b: MonthlyBill) => b.is_current && b.payment_status !== 'paid'
        );
        setCustomerBills(unpaid);
      })
      .catch((err) => {
        if (!isRequestCanceled(err)) setCustomerBills([]);
      });
    return () => {
      controller.abort();
    };
  }, [form.customer_id, createOpen]);

  const handleRecordPayment = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.post('/payments', {
        customer_id: form.customer_id,
        bill_id: form.bill_id || null,
        amount: form.amount,
        payment_date: form.payment_date,
        payment_method: form.payment_method,
        reference_id: form.reference_id || null,
        notes: form.notes || null,
      });
      showToast('Payment recorded and allocated.');
      setCreateOpen(false);
      setForm((prev) => ({ ...prev, amount: '', reference_id: '', notes: '', bill_id: '' }));
      loadPayments();
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const handleVoid = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!voidTarget) return;
    try {
      await api.post(`/payments/${voidTarget.id}/void`, { reason: voidReason });
      showToast('Payment voided and invoice balances recalculated.');
      setVoidTarget(null);
      setVoidReason('');
      loadPayments();
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const columns: Column<PaymentRecord>[] = [
    {
      key: 'num',
      header: 'Payment',
      render: (p) => (
        <div>
          <div className="font-semibold text-slate-900">{p.payment_number}</div>
          <div className="text-xs text-slate-500">{p.payment_date}</div>
        </div>
      ),
    },
    {
      key: 'customer',
      header: 'Customer',
      render: (p) => (
        <div>
          <div className="font-semibold text-slate-900">{p.customer_name}</div>
          <div className="text-xs text-slate-500">{p.customer_code}</div>
        </div>
      ),
    },
    {
      key: 'method',
      header: 'Method & Ref',
      render: (p) => (
        <div>
          <div className="font-medium uppercase">{p.payment_method.replace('_', ' ')}</div>
          <div className="text-xs text-slate-500">{p.reference_id || '-'}</div>
        </div>
      ),
    },
    {
      key: 'alloc',
      header: 'Allocation',
      render: (p) => (
        <div className="text-xs text-slate-600">
          {p.allocations.length > 0
            ? p.allocations.map((a) => `${a.target}: ${formatINR(a.allocated_amount)}`).join(', ')
            : `Advance credit: ${formatINR(p.unallocated_amount)}`}
        </div>
      ),
    },
    {
      key: 'amount',
      header: 'Amount',
      align: 'right',
      render: (p) => (
        <span className={`font-bold ${p.is_voided ? 'line-through text-slate-400' : 'text-brand-700'}`}>
          {formatINR(p.amount)}
        </span>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      render: (p) =>
        p.is_voided ? <StatusBadge status="voided" /> : <StatusBadge status="paid" label="Recorded" />,
    },
    {
      key: 'actions',
      header: '',
      align: 'right',
      render: (p) =>
        !p.is_voided && (
          <button
            type="button"
            onClick={() => setVoidTarget(p)}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-red-50 hover:text-red-700"
            title="Void payment"
          >
            <Ban className="h-4 w-4" />
          </button>
        ),
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Payments</h1>
          <p className="text-sm text-slate-500">
            Record Cash, UPI, and Bank Transfer payments with FIFO or invoice-specific allocation.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setCreateOpen(true)}
          className="inline-flex items-center gap-2 rounded-xl bg-brand-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-brand-800"
        >
          <Plus className="h-4 w-4" /> Record Payment
        </button>
      </div>

      {loading ? (
        <LoadingSpinner />
      ) : payments.length === 0 ? (
        <EmptyState
          title="No payments recorded yet"
          description="Record customer payments here to settle invoices and update outstanding balances."
        />
      ) : (
        <DataTable
          columns={columns}
          rows={payments}
          rowKey={(p) => p.id}
          meta={meta}
          onPageChange={setPage}
        />
      )}

      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Record Customer Payment">
        <form onSubmit={handleRecordPayment} className="space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700">Customer *</label>
            <select
              required
              value={form.customer_id}
              onChange={(e) => setForm({ ...form, customer_id: e.target.value, bill_id: '' })}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            >
              {customers.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.full_name} (Bal: {formatINR(c.outstanding_balance ?? 0)})
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              Target Invoice (Optional — blank uses FIFO oldest first)
            </label>
            <select
              value={form.bill_id}
              onChange={(e) => setForm({ ...form, bill_id: e.target.value })}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="">Auto-allocate FIFO (Oldest Balance First)</option>
              {customerBills.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.invoice_number} — Due {formatINR(b.balance_due)}
                </option>
              ))}
            </select>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700">Amount (₹) *</label>
              <input
                required
                type="number"
                step="0.01"
                min="0.01"
                value={form.amount}
                onChange={(e) => setForm({ ...form, amount: e.target.value })}
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">Payment Date *</label>
              <input
                required
                type="date"
                value={form.payment_date}
                onChange={(e) => setForm({ ...form, payment_date: e.target.value })}
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700">Method *</label>
              <select
                value={form.payment_method}
                onChange={(e) =>
                  setForm({
                    ...form,
                    payment_method: e.target.value as 'cash' | 'upi' | 'bank_transfer' | 'other',
                  })
                }
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
              >
                <option value="upi">UPI</option>
                <option value="cash">Cash</option>
                <option value="bank_transfer">Bank Transfer</option>
                <option value="other">Other</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                Transaction / Reference ID
              </label>
              <input
                value={form.reference_id}
                onChange={(e) => setForm({ ...form, reference_id: e.target.value })}
                placeholder="UPI Ref / UTR"
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">Notes</label>
            <input
              value={form.notes}
              onChange={(e) => setForm({ ...form, notes: e.target.value })}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setCreateOpen(false)}
              className="rounded-xl border border-slate-300 px-4 py-2 text-sm"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-brand-700 px-5 py-2 text-sm font-semibold text-white"
            >
              Save Payment
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(voidTarget)}
        onClose={() => setVoidTarget(null)}
        title={`Void Payment ${voidTarget?.payment_number || ''}`}
      >
        <form onSubmit={handleVoid} className="space-y-4">
          <p className="text-xs text-slate-600">
            Voiding preserves an audit trail and restores the unpaid balance on affected invoices.
          </p>
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              Mandatory Void Reason *
            </label>
            <textarea
              required
              minLength={5}
              rows={3}
              value={voidReason}
              onChange={(e) => setVoidReason(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setVoidTarget(null)}
              className="rounded-xl border border-slate-300 px-4 py-2 text-sm"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-red-600 px-4 py-2 text-sm font-semibold text-white"
            >
              Void Payment
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
