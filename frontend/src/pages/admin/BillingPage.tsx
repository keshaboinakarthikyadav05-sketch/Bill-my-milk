import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  CheckCircle2,
  Download,
  Eye,
  FilePlus2,
  GitBranch,
  Layers,
  MessageSquare,
  Plus,
  RefreshCw,
} from 'lucide-react';
import { ConfirmDialog } from '../../components/ConfirmDialog';
import { DataTable, Column } from '../../components/DataTable';
import { EmptyState } from '../../components/EmptyState';
import { LoadingSpinner } from '../../components/LoadingSpinner';
import { Modal } from '../../components/Modal';
import { StatusBadge } from '../../components/StatusBadge';
import { useToast } from '../../context/ToastContext';
import { api, downloadBlobFromApi, extractApiError, isRequestCanceled } from '../../services/api';
import { Customer, MonthlyBill, PaginationMeta } from '../../types';
import {
  currentMonthYearIST,
  formatINR,
  formatLitres,
  formatMonthYear,
  MONTH_NAMES,
} from '../../utils/format';

export const BillingPage: React.FC = () => {
  const { showToast } = useToast();
  const initialPeriod = currentMonthYearIST();
  const [year, setYear] = useState(initialPeriod.year);
  const [month, setMonth] = useState(initialPeriod.month);
  const [statusFilter, setStatusFilter] = useState('');
  const [page, setPage] = useState(1);

  const [bills, setBills] = useState<MonthlyBill[]>([]);
  const [meta, setMeta] = useState<PaginationMeta | null>(null);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [loading, setLoading] = useState(true);

  const [singleModalOpen, setSingleModalOpen] = useState(false);
  const [selectedCustomerId, setSelectedCustomerId] = useState('');
  const [previewData, setPreviewData] = useState<{
    total_litres: string;
    milk_charges: string;
    previous_balance: string;
    estimated_total_payable: string;
    items: Array<{
      delivery_date: string;
      morning_ml: number;
      evening_ml: number;
      applicable_price_per_litre: string;
      daily_charge: string;
    }>;
  } | null>(null);

  const [bulkConfirmOpen, setBulkConfirmOpen] = useState(false);
  const [bulkFinalize, setBulkFinalize] = useState(false);
  const [finalizeTarget, setFinalizeTarget] = useState<MonthlyBill | null>(null);
  const [detailBill, setDetailBill] = useState<MonthlyBill | null>(null);

  const [adjustTarget, setAdjustTarget] = useState<MonthlyBill | null>(null);
  const [adjAmount, setAdjAmount] = useState('');
  const [adjReason, setAdjReason] = useState('');

  const [reviseTarget, setReviseTarget] = useState<MonthlyBill | null>(null);
  const [reviseReason, setReviseReason] = useState('');
  const [recentFinalizedBanner, setRecentFinalizedBanner] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api
      .get('/customers?per_page=100', { signal: controller.signal })
      .then((custResp) => {
        if (controller.signal.aborted) return;
        const custs: Customer[] = custResp.data?.data ?? [];
        setCustomers(custs);
        if (custs.length > 0) {
          setSelectedCustomerId((prev) => prev || custs[0].id);
        }
      })
      .catch(() => {});
    return () => {
      controller.abort();
    };
  }, []);

  const loadBills = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      try {
        const params = new URLSearchParams({
          page: String(page),
          per_page: '20',
          year: String(year),
          month: String(month),
        });
        if (statusFilter) params.set('payment_status', statusFilter);
        const billsResp = await api.get(`/billing?${params.toString()}`, { signal });
        if (signal?.aborted) return;
        setBills(billsResp.data?.data ?? []);
        setMeta(billsResp.data?.meta ?? null);
      } catch (err) {
        if (!isRequestCanceled(err)) {
          showToast(extractApiError(err), 'error');
        }
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [page, year, month, statusFilter, showToast]
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadBills(controller.signal);
    return () => {
      controller.abort();
    };
  }, [loadBills]);

  const handlePreviewSingle = async () => {
    if (!selectedCustomerId) return;
    try {
      const resp = await api.post('/billing/preview', {
        customer_id: selectedCustomerId,
        year,
        month,
      });
      setPreviewData(resp.data?.data ?? null);
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const handleGenerateSingle = async (finalize: boolean) => {
    try {
      await api.post('/billing/generate', {
        customer_id: selectedCustomerId,
        year,
        month,
        finalize,
      });
      showToast(finalize ? 'Invoice generated & finalized.' : 'Draft bill generated.');
      if (finalize) setRecentFinalizedBanner(true);
      setSingleModalOpen(false);
      setPreviewData(null);
      loadBills();
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const handleBulkGenerate = async () => {
    try {
      const resp = await api.post('/billing/generate-bulk', {
        year,
        month,
        finalize: bulkFinalize,
      });
      showToast(resp.data?.message || 'Bulk billing complete.');
      if (bulkFinalize) setRecentFinalizedBanner(true);
      setBulkConfirmOpen(false);
      loadBills();
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const handleFinalize = async () => {
    if (!finalizeTarget) return;
    try {
      await api.post(`/billing/${finalizeTarget.id}/finalize`);
      showToast(`Invoice ${finalizeTarget.invoice_number} finalized.`);
      setRecentFinalizedBanner(true);
      setFinalizeTarget(null);
      loadBills();
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const handleRecalculate = async (bill: MonthlyBill) => {
    try {
      await api.post(`/billing/${bill.id}/recalculate`);
      showToast(`Draft ${bill.invoice_number} recalculated.`);
      loadBills();
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const handleAdjustSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!adjustTarget) return;
    try {
      await api.post(`/billing/${adjustTarget.id}/adjust`, {
        amount: adjAmount,
        reason: adjReason,
      });
      showToast('Adjustment applied to invoice.');
      setAdjustTarget(null);
      setAdjAmount('');
      setAdjReason('');
      loadBills();
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const handleReviseSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reviseTarget) return;
    try {
      await api.post(`/billing/${reviseTarget.id}/revise`, {
        reason: reviseReason,
        finalize: true,
      });
      showToast('Revised invoice created; original snapshot preserved.');
      setReviseTarget(null);
      setReviseReason('');
      loadBills();
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const openBillDetail = async (b: MonthlyBill) => {
    try {
      const resp = await api.get(`/billing/${b.id}`);
      setDetailBill(resp.data?.data ?? null);
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const handleShareWhatsApp = async (b: MonthlyBill) => {
    try {
      const resp = await api.post('/whatsapp/send-invoice', { bill_id: b.id });
      const log = resp.data?.data;
      if (log?.status === 'not_configured') {
        showToast(
          log.error_message ||
            'WhatsApp integration is not configured. Please configure your official Meta Business Cloud API credentials.',
          'info'
        );
      } else if (log?.status === 'failed') {
        showToast(log.error_message || 'WhatsApp dispatch failed.', 'error');
      } else {
        showToast(`Invoice ${b.invoice_number} shared via WhatsApp.`);
      }
    } catch (err) {
      showToast(extractApiError(err, 'Unable to share invoice via WhatsApp.'), 'error');
    }
  };

  const columns: Column<MonthlyBill>[] = [
    {
      key: 'inv',
      header: 'Invoice',
      render: (b) => (
        <div>
          <div className="font-semibold text-slate-900">{b.invoice_number}</div>
          <div className="text-xs text-slate-500">
            {b.customer_name} • v{b.version}
          </div>
        </div>
      ),
    },
    {
      key: 'litres',
      header: 'Litres',
      align: 'right',
      render: (b) => formatLitres(b.total_litres),
    },
    {
      key: 'charges',
      header: 'Charges + Prev',
      align: 'right',
      render: (b) => (
        <div>
          <div className="font-semibold">{formatINR(b.milk_charges)}</div>
          <div className="text-xs text-slate-500">Prev: {formatINR(b.previous_balance)}</div>
        </div>
      ),
    },
    {
      key: 'due',
      header: 'Balance Due',
      align: 'right',
      render: (b) => (
        <div>
          <div className="font-bold text-slate-900">{formatINR(b.balance_due)}</div>
          <div className="text-xs text-slate-500">Paid: {formatINR(b.amount_paid)}</div>
        </div>
      ),
    },
    {
      key: 'status',
      header: 'State',
      render: (b) => (
        <div className="flex flex-col gap-1">
          <StatusBadge status={b.status} />
          <StatusBadge status={b.payment_status} />
        </div>
      ),
    },
    {
      key: 'actions',
      header: 'Actions',
      align: 'right',
      render: (b) => (
        <div className="flex justify-end gap-1">
          <button
            type="button"
            onClick={() => openBillDetail(b)}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
            title="Inspect items"
          >
            <Eye className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() =>
              downloadBlobFromApi(`/invoices/${b.id}/download`, `${b.invoice_number}.pdf`).catch(
                (e) => showToast(extractApiError(e), 'error')
              )
            }
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-brand-700"
            title="Download PDF"
          >
            <Download className="h-4 w-4" />
          </button>
          {b.status === 'draft' ? (
            <>
              <button
                type="button"
                onClick={() => handleRecalculate(b)}
                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
                title="Recalculate draft"
              >
                <RefreshCw className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => setFinalizeTarget(b)}
                className="rounded-lg p-1.5 text-brand-700 hover:bg-brand-50"
                title="Finalize invoice"
              >
                <CheckCircle2 className="h-4 w-4" />
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                onClick={() => setAdjustTarget(b)}
                className="rounded-lg p-1.5 text-amber-700 hover:bg-amber-50"
                title="Add adjustment/discount"
              >
                <Plus className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => setReviseTarget(b)}
                className="rounded-lg p-1.5 text-indigo-700 hover:bg-indigo-50"
                title="Create revised invoice"
              >
                <GitBranch className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => handleShareWhatsApp(b)}
                className="rounded-lg p-1.5 text-emerald-600 hover:bg-emerald-50 hover:text-emerald-700"
                title="Share bill via WhatsApp"
              >
                <MessageSquare className="h-4 w-4" />
              </button>
            </>
          )}
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Billing &amp; Invoices</h1>
          <p className="text-sm text-slate-500">
            Monthly Decimal billing for {formatMonthYear(year, month)} with PDF snapshots.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link
            to={`/admin/whatsapp?year=${year}&month=${month}`}
            className="inline-flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2 text-sm font-semibold text-emerald-800 hover:bg-emerald-100"
          >
            <MessageSquare className="h-4 w-4" /> Share Bills on WhatsApp
          </Link>
          <button
            type="button"
            onClick={() => {
              setPreviewData(null);
              setSingleModalOpen(true);
            }}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
          >
            <FilePlus2 className="h-4 w-4" /> Single Bill
          </button>
          <button
            type="button"
            onClick={() => setBulkConfirmOpen(true)}
            className="inline-flex items-center gap-2 rounded-xl bg-brand-700 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-800"
          >
            <Layers className="h-4 w-4" /> Bulk Generate
          </button>
        </div>
      </div>

      {recentFinalizedBanner && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-950">
          <span>
            Finalized invoices for <strong>{formatMonthYear(year, month)}</strong> are ready.
          </span>
          <div className="flex items-center gap-2">
            <Link
              to={`/admin/whatsapp?year=${year}&month=${month}`}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-700 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800"
            >
              <MessageSquare className="h-3.5 w-3.5" /> Share Bills on WhatsApp
            </Link>
            <button
              type="button"
              onClick={() => setRecentFinalizedBanner(false)}
              className="rounded-lg px-2 py-1 text-xs font-medium text-emerald-800 hover:bg-emerald-100"
            >
              Dismiss
            </button>
          </div>
        </div>
      )}

      {/* Period Filters */}
      <div className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-4 sm:grid-cols-3">
        <select
          value={month}
          onChange={(e) => {
            setPage(1);
            setMonth(Number(e.target.value));
          }}
          className="rounded-xl border border-slate-300 px-3 py-2 text-sm"
        >
          {MONTH_NAMES.map((m, idx) => (
            <option key={m} value={idx + 1}>
              {m}
            </option>
          ))}
        </select>
        <input
          type="number"
          min={2020}
          max={2100}
          value={year}
          onChange={(e) => {
            setPage(1);
            setYear(Number(e.target.value));
          }}
          className="rounded-xl border border-slate-300 px-3 py-2 text-sm"
        />
        <select
          value={statusFilter}
          onChange={(e) => {
            setPage(1);
            setStatusFilter(e.target.value);
          }}
          className="rounded-xl border border-slate-300 px-3 py-2 text-sm"
        >
          <option value="">All Payment Statuses</option>
          <option value="pending">Pending</option>
          <option value="partially_paid">Partially Paid</option>
          <option value="paid">Paid</option>
          <option value="overdue">Overdue</option>
        </select>
      </div>

      {loading ? (
        <LoadingSpinner />
      ) : bills.length === 0 ? (
        <EmptyState
          title={`No invoices for ${formatMonthYear(year, month)}`}
          description="Generate an individual invoice with preview or run bulk generation for all eligible customers."
        />
      ) : (
        <DataTable
          columns={columns}
          rows={bills}
          rowKey={(b) => b.id}
          meta={meta}
          onPageChange={setPage}
        />
      )}

      {/* Single Generate + Preview Modal */}
      <Modal
        open={singleModalOpen}
        onClose={() => setSingleModalOpen(false)}
        title={`Generate Invoice (${formatMonthYear(year, month)})`}
        maxWidthClass="max-w-2xl"
      >
        <div className="space-y-4">
          <div className="flex gap-2">
            <select
              value={selectedCustomerId}
              onChange={(e) => {
                setSelectedCustomerId(e.target.value);
                setPreviewData(null);
              }}
              className="flex-1 rounded-xl border border-slate-300 px-3 py-2 text-sm"
            >
              {customers.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.full_name} ({c.customer_code})
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={handlePreviewSingle}
              className="rounded-xl border border-brand-600 px-4 py-2 text-sm font-semibold text-brand-700 hover:bg-brand-50"
            >
              Preview
            </button>
          </div>

          {previewData && (
            <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm">
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <div>
                  <span className="text-xs text-slate-500">Total Litres</span>
                  <div className="font-bold">{formatLitres(previewData.total_litres)}</div>
                </div>
                <div>
                  <span className="text-xs text-slate-500">Milk Charges</span>
                  <div className="font-bold">{formatINR(previewData.milk_charges)}</div>
                </div>
                <div>
                  <span className="text-xs text-slate-500">Previous Bal</span>
                  <div className="font-bold">{formatINR(previewData.previous_balance)}</div>
                </div>
                <div>
                  <span className="text-xs text-slate-500">Est. Payable</span>
                  <div className="font-bold text-brand-700">
                    {formatINR(previewData.estimated_total_payable)}
                  </div>
                </div>
              </div>
              <div className="max-h-44 overflow-y-auto rounded-lg border border-slate-200 bg-white">
                <table className="w-full text-xs">
                  <thead className="bg-slate-100">
                    <tr>
                      <th className="px-2 py-1.5 text-left">Date</th>
                      <th className="px-2 py-1.5 text-right">M (ml)</th>
                      <th className="px-2 py-1.5 text-right">E (ml)</th>
                      <th className="px-2 py-1.5 text-right">Rate</th>
                      <th className="px-2 py-1.5 text-right">Charge</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {previewData.items.map((it) => (
                      <tr key={it.delivery_date}>
                        <td className="px-2 py-1">{it.delivery_date}</td>
                        <td className="px-2 py-1 text-right">{it.morning_ml}</td>
                        <td className="px-2 py-1 text-right">{it.evening_ml}</td>
                        <td className="px-2 py-1 text-right">
                          {formatINR(it.applicable_price_per_litre)}
                        </td>
                        <td className="px-2 py-1 text-right font-semibold">
                          {formatINR(it.daily_charge)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => handleGenerateSingle(false)}
              className="rounded-xl border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-700"
            >
              Save as Draft
            </button>
            <button
              type="button"
              onClick={() => handleGenerateSingle(true)}
              className="rounded-xl bg-brand-700 px-4 py-2 text-sm font-semibold text-white"
            >
              Generate &amp; Finalize
            </button>
          </div>
        </div>
      </Modal>

      {/* Bulk Generate Modal */}
      <Modal
        open={bulkConfirmOpen}
        onClose={() => setBulkConfirmOpen(false)}
        title={`Bulk Generate Bills – ${formatMonthYear(year, month)}`}
        maxWidthClass="max-w-md"
      >
        <div className="space-y-4">
          <p className="text-sm text-slate-600">
            Generates bills for all active eligible customers for {formatMonthYear(year, month)}.
            Customers who already have an invoice for this period are safely skipped.
          </p>
          <label className="flex items-center gap-2 text-sm font-medium text-slate-800">
            <input
              type="checkbox"
              checked={bulkFinalize}
              onChange={(e) => setBulkFinalize(e.target.checked)}
            />
            Finalize and generate PDFs immediately
          </label>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setBulkConfirmOpen(false)}
              className="rounded-xl border border-slate-300 px-4 py-2 text-sm font-medium"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={handleBulkGenerate}
              className="rounded-xl bg-brand-700 px-4 py-2 text-sm font-semibold text-white"
            >
              Run Bulk Billing
            </button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={Boolean(finalizeTarget)}
        onClose={() => setFinalizeTarget(null)}
        onConfirm={handleFinalize}
        title="Finalize Invoice"
        message={`Finalize ${finalizeTarget?.invoice_number}? Finalized invoices preserve immutable snapshots and cannot be silently overwritten.`}
        confirmLabel="Finalize & Lock PDF"
      />

      {/* Adjustment Modal */}
      <Modal
        open={Boolean(adjustTarget)}
        onClose={() => setAdjustTarget(null)}
        title={`Add Adjustment – ${adjustTarget?.invoice_number || ''}`}
      >
        <form onSubmit={handleAdjustSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              Adjustment Amount (₹) — negative for discount, positive for surcharge
            </label>
            <input
              required
              type="number"
              step="0.01"
              value={adjAmount}
              onChange={(e) => setAdjAmount(e.target.value)}
              placeholder="-50.00"
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">Reason *</label>
            <textarea
              required
              minLength={5}
              rows={3}
              value={adjReason}
              onChange={(e) => setAdjReason(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setAdjustTarget(null)}
              className="rounded-xl border border-slate-300 px-4 py-2 text-sm"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-brand-700 px-4 py-2 text-sm font-semibold text-white"
            >
              Apply Adjustment
            </button>
          </div>
        </form>
      </Modal>

      {/* Revise Finalized Invoice Modal */}
      <Modal
        open={Boolean(reviseTarget)}
        onClose={() => setReviseTarget(null)}
        title={`Revise Finalized Invoice – ${reviseTarget?.invoice_number || ''}`}
      >
        <form onSubmit={handleReviseSubmit} className="space-y-4">
          <p className="text-xs text-slate-600">
            Preserves the original finalized invoice snapshot untouched and generates a new
            versioned invoice from current delivery records.
          </p>
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              Revision Reason *
            </label>
            <textarea
              required
              minLength={5}
              rows={3}
              value={reviseReason}
              onChange={(e) => setReviseReason(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setReviseTarget(null)}
              className="rounded-xl border border-slate-300 px-4 py-2 text-sm"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-indigo-700 px-4 py-2 text-sm font-semibold text-white"
            >
              Create Revised Invoice
            </button>
          </div>
        </form>
      </Modal>

      {/* Invoice Detail Modal */}
      <Modal
        open={Boolean(detailBill)}
        onClose={() => setDetailBill(null)}
        title={detailBill?.invoice_number || 'Invoice Details'}
        maxWidthClass="max-w-3xl"
      >
        {detailBill && (
          <div className="space-y-4 text-sm">
            <div className="grid grid-cols-2 gap-3 rounded-xl bg-slate-50 p-4 sm:grid-cols-4">
              <div>
                <div className="text-xs text-slate-500">Milk Charges</div>
                <div className="font-bold">{formatINR(detailBill.milk_charges)}</div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Previous Bal</div>
                <div className="font-bold">{formatINR(detailBill.previous_balance)}</div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Adjustments</div>
                <div className="font-bold">{formatINR(detailBill.adjustments_amount)}</div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Balance Due</div>
                <div className="font-bold text-brand-700">
                  {formatINR(detailBill.balance_due)}
                </div>
              </div>
            </div>
            <div className="max-h-64 overflow-y-auto rounded-xl border border-slate-200">
              <table className="w-full text-xs">
                <thead className="bg-slate-50">
                  <tr>
                    <th className="px-3 py-2 text-left">Date</th>
                    <th className="px-3 py-2 text-right">Morning</th>
                    <th className="px-3 py-2 text-right">Evening</th>
                    <th className="px-3 py-2 text-right">Rate/L</th>
                    <th className="px-3 py-2 text-right">Charge</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {(detailBill.items || []).map((it) => (
                    <tr key={it.id}>
                      <td className="px-3 py-1.5">{it.delivery_date}</td>
                      <td className="px-3 py-1.5 text-right">{it.morning_ml} ml</td>
                      <td className="px-3 py-1.5 text-right">{it.evening_ml} ml</td>
                      <td className="px-3 py-1.5 text-right">
                        {formatINR(it.applicable_price_per_litre)}
                      </td>
                      <td className="px-3 py-1.5 text-right font-semibold">
                        {formatINR(it.daily_charge)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
};
