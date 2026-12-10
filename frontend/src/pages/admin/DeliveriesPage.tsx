import React, { useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ArrowRight, Check, Edit3, History, Search, X } from 'lucide-react';
import { DataTable, Column } from '../../components/DataTable';
import { EmptyState } from '../../components/EmptyState';
import { LoadingSpinner } from '../../components/LoadingSpinner';
import { Modal } from '../../components/Modal';
import { StatusBadge } from '../../components/StatusBadge';
import { useToast } from '../../context/ToastContext';
import { useDebouncedValue } from '../../hooks/useDebouncedValue';
import { api, extractApiError, isRequestCanceled } from '../../services/api';
import {
  CorrectionRequest,
  Customer,
  DeliveryRecord,
  PaginationMeta,
  StaffMember,
} from '../../types';
import { currentMonthYearIST, formatINR, formatLitres, formatMonthYear, todayIST } from '../../utils/format';

export const DeliveriesPage: React.FC = () => {
  const { showToast } = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const initialPeriod = currentMonthYearIST();

  const [tab, setTab] = useState<'customers' | 'requests' | 'records'>('customers');
  const [year, setYear] = useState(Number(searchParams.get('year')) || initialPeriod.year);
  const [month, setMonth] = useState(Number(searchParams.get('month')) || initialPeriod.month);

  // Customer-wise list state
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [custMeta, setCustMeta] = useState<PaginationMeta | null>(null);
  const [custPage, setCustPage] = useState(1);
  const [custSearch, setCustSearch] = useState('');
  const debouncedCustSearch = useDebouncedValue(custSearch, 250);
  const [custStatus, setCustStatus] = useState('all');
  const [custStaff, setCustStaff] = useState('');
  const [staffList, setStaffList] = useState<StaffMember[]>([]);

  // Flat records audit state (secondary tab)
  const [deliveries, setDeliveries] = useState<DeliveryRecord[]>([]);
  const [meta, setMeta] = useState<PaginationMeta | null>(null);
  const [requests, setRequests] = useState<CorrectionRequest[]>([]);
  const [loading, setLoading] = useState(true);

  const [dateFilter, setDateFilter] = useState(todayIST());
  const [sessionFilter, setSessionFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [page, setPage] = useState(1);

  const [correcting, setCorrecting] = useState<DeliveryRecord | null>(null);
  const [corrStatus, setCorrStatus] = useState<'delivered' | 'not_taken'>('delivered');
  const [corrMl, setCorrMl] = useState('1000');
  const [corrReason, setCorrReason] = useState('');

  const [auditModal, setAuditModal] = useState<{
    delivery: DeliveryRecord;
    history: Array<{
      id: string;
      action: string;
      reason: string | null;
      before_state: Record<string, unknown> | null;
      after_state: Record<string, unknown> | null;
      created_at: string;
    }>;
  } | null>(null);

  const [reviewingReq, setReviewingReq] = useState<CorrectionRequest | null>(null);
  const [reviewDecision, setReviewDecision] = useState<'approve' | 'reject'>('approve');
  const [reviewNotes, setReviewNotes] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api
      .get('/staff?per_page=100&include_stats=false', { signal: controller.signal })
      .then((res) => {
        if (!controller.signal.aborted) setStaffList(res.data?.data ?? []);
      })
      .catch(() => {});
    return () => {
      controller.abort();
    };
  }, []);

  const loadData = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      try {
        const custParams = new URLSearchParams({
          page: String(custPage),
          per_page: '20',
          status: custStatus,
        });
        if (debouncedCustSearch.trim()) custParams.set('q', debouncedCustSearch.trim());
        if (custStaff) custParams.set('staff_id', custStaff);

        const delParams = new URLSearchParams({
          page: String(page),
          per_page: '25',
        });
        if (dateFilter) delParams.set('date', dateFilter);
        if (sessionFilter) delParams.set('session', sessionFilter);
        if (statusFilter) delParams.set('status', statusFilter);

        const [custResp, reqResp, delResp] = await Promise.all([
          api.get(`/customers?${custParams.toString()}`, { signal }),
          api.get('/correction-requests?per_page=50', { signal }),
          tab === 'records'
            ? api.get(`/deliveries?${delParams.toString()}`, { signal })
            : Promise.resolve({ data: { data: [], meta: null } }),
        ]);
        if (signal?.aborted) return;
        setCustomers(custResp.data?.data ?? []);
        setCustMeta(custResp.data?.meta ?? null);
        setRequests(reqResp.data?.data ?? []);
        if (tab === 'records') {
          setDeliveries(delResp.data?.data ?? []);
          setMeta(delResp.data?.meta ?? null);
        }
      } catch (err) {
        if (!isRequestCanceled(err)) {
          showToast(extractApiError(err), 'error');
        }
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [
      custPage,
      custStatus,
      debouncedCustSearch,
      custStaff,
      tab,
      page,
      dateFilter,
      sessionFilter,
      statusFilter,
      showToast,
    ]
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadData(controller.signal);
    return () => {
      controller.abort();
    };
  }, [loadData]);

  const updatePeriod = (y: number, m: number) => {
    setYear(y);
    setMonth(m);
    setSearchParams({ year: String(y), month: String(m) });
  };

  const openCorrection = (r: DeliveryRecord) => {
    setCorrecting(r);
    setCorrStatus(r.status);
    setCorrMl(r.status === 'not_taken' ? '0' : String(r.quantity_ml));
    setCorrReason('');
  };

  const handleCorrectSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!correcting) return;
    try {
      await api.patch(`/deliveries/${correcting.id}/correct`, {
        status: corrStatus,
        quantity_ml: corrStatus === 'not_taken' ? 0 : Number(corrMl),
        reason: corrReason,
      });
      showToast('Delivery corrected with audit trail.');
      setCorrecting(null);
      loadData();
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const openAudit = async (r: DeliveryRecord) => {
    try {
      const resp = await api.get(`/deliveries/${r.id}/audit`);
      setAuditModal(resp.data?.data);
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const handleReviewSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reviewingReq) return;
    try {
      await api.post(`/correction-requests/${reviewingReq.id}/review`, {
        decision: reviewDecision,
        review_notes: reviewNotes,
      });
      showToast(`Correction request ${reviewDecision}d.`);
      setReviewingReq(null);
      setReviewNotes('');
      loadData();
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const customerColumns: Column<Customer>[] = [
    {
      key: 'name',
      header: 'Customer',
      render: (c) => (
        <div>
          <div className="font-semibold text-slate-900">{c.full_name}</div>
          <div className="text-xs text-slate-500">
            {c.customer_code} • {c.whatsapp_number}
          </div>
        </div>
      ),
    },
    {
      key: 'staff',
      header: 'Assigned Staff & Area',
      render: (c) => (
        <div>
          <div className="text-slate-800">{c.assigned_staff?.full_name || 'Unassigned'}</div>
          <div className="text-xs text-slate-500">{c.area || c.address}</div>
        </div>
      ),
    },
    {
      key: 'schedule',
      header: 'Milk & Schedule',
      render: (c) => (
        <div>
          <div className="font-medium text-slate-800">
            {c.milk_type?.name} • {formatINR(c.current_price_per_litre)}/L
          </div>
          <div className="text-xs text-slate-500">
            {[c.morning_enabled ? 'Morning' : null, c.evening_enabled ? 'Evening' : null]
              .filter(Boolean)
              .join(' + ')}
          </div>
        </div>
      ),
    },
    {
      key: 'balance',
      header: 'Balance Due',
      align: 'right',
      render: (c) => (
        <span className="font-semibold text-slate-900">
          {formatINR(c.outstanding_balance ?? 0)}
        </span>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      render: (c) => (
        <StatusBadge
          status={c.is_deleted ? 'archived' : c.is_active ? 'active' : 'inactive'}
          label={c.is_deleted ? 'Archived' : undefined}
        />
      ),
    },
    {
      key: 'action',
      header: 'History',
      align: 'right',
      render: (c) => (
        <Link
          to={`/admin/deliveries/customer/${c.id}?year=${year}&month=${month}`}
          className="inline-flex items-center gap-1.5 rounded-xl bg-brand-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-800"
        >
          <History className="h-3.5 w-3.5" /> View History <ArrowRight className="h-3.5 w-3.5" />
        </Link>
      ),
    },
  ];

  const columns: Column<DeliveryRecord>[] = [
    {
      key: 'date',
      header: 'Date & Session',
      render: (r) => (
        <div>
          <div className="font-semibold text-slate-900">{r.delivery_date}</div>
          <div className="text-xs capitalize text-slate-500">{r.session}</div>
        </div>
      ),
    },
    {
      key: 'customer',
      header: 'Customer',
      render: (r) => (
        <div>
          <div className="font-semibold text-slate-900">{r.customer_name}</div>
          <div className="text-xs text-slate-500">Staff: {r.staff_name || 'Admin'}</div>
        </div>
      ),
    },
    {
      key: 'qty',
      header: 'Quantity',
      render: (r) => (
        <div className="flex items-center gap-2">
          <StatusBadge status={r.status} />
          <span className="font-semibold">{formatLitres(r.quantity_litres)}</span>
          {r.is_corrected && (
            <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
              Edited
            </span>
          )}
        </div>
      ),
    },
    {
      key: 'charge',
      header: 'Charge',
      align: 'right',
      render: (r) => (
        <div>
          <div className="font-semibold">{formatINR(r.charge)}</div>
          <div className="text-xs text-slate-500">
            @{formatINR(r.applicable_price_per_litre)}/L
          </div>
        </div>
      ),
    },
    {
      key: 'actions',
      header: 'Audit & Edit',
      align: 'right',
      render: (r) => (
        <div className="flex justify-end gap-1">
          <button
            type="button"
            onClick={() => openCorrection(r)}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-brand-700"
            title="Correct quantity/status"
          >
            <Edit3 className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => openAudit(r)}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900"
            title="View audit history"
          >
            <History className="h-4 w-4" />
          </button>
        </div>
      ),
    },
  ];

  const pendingReqCount = requests.filter((r) => r.status === 'pending').length;

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div>
          <div className="text-xs font-medium text-slate-500">
            Admin Portal / Deliveries &amp; Audit
          </div>
          <h1 className="mt-0.5 text-2xl font-bold text-slate-900">Deliveries &amp; Audit</h1>
          <p className="text-sm text-slate-500">
            Inspect customer-wise monthly logs for {formatMonthYear(year, month)}, edit entries
            with audit history, or review customer correction requests.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setTab('customers')}
            className={`rounded-xl px-4 py-2 text-sm font-semibold ${
              tab === 'customers'
                ? 'bg-brand-700 text-white'
                : 'border border-slate-300 bg-white text-slate-700'
            }`}
          >
            Customer History
          </button>
          <button
            type="button"
            onClick={() => setTab('requests')}
            className={`rounded-xl px-4 py-2 text-sm font-semibold ${
              tab === 'requests'
                ? 'bg-brand-700 text-white'
                : 'border border-slate-300 bg-white text-slate-700'
            }`}
          >
            Correction Requests ({pendingReqCount})
          </button>
          <button
            type="button"
            onClick={() => setTab('records')}
            className={`rounded-xl px-4 py-2 text-sm font-semibold ${
              tab === 'records'
                ? 'bg-brand-700 text-white'
                : 'border border-slate-300 bg-white text-slate-700'
            }`}
          >
            Daily Audit Log
          </button>
        </div>
      </div>

      {tab === 'customers' && (
        <>
          <div className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-4 sm:grid-cols-5">
            <div className="relative sm:col-span-2">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
              <input
                type="text"
                value={custSearch}
                onChange={(e) => {
                  setCustPage(1);
                  setCustSearch(e.target.value);
                }}
                placeholder="Search customer name, phone, code, area..."
                className="w-full rounded-xl border border-slate-300 py-2 pl-9 pr-3 text-sm"
              />
            </div>

            <select
              aria-label="Filter status"
              value={custStatus}
              onChange={(e) => {
                setCustPage(1);
                setCustStatus(e.target.value);
              }}
              className="rounded-xl border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="all">Active &amp; Inactive</option>
              <option value="active">Active Only</option>
              <option value="inactive">Inactive Only</option>
              <option value="deleted">Archived / Deleted</option>
            </select>

            <select
              aria-label="Filter staff"
              value={custStaff}
              onChange={(e) => {
                setCustPage(1);
                setCustStaff(e.target.value);
              }}
              className="rounded-xl border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="">All Staff</option>
              {staffList.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.full_name}
                </option>
              ))}
            </select>

            <div className="flex gap-1.5">
              <select
                aria-label="History month"
                value={month}
                onChange={(e) => updatePeriod(year, Number(e.target.value))}
                className="w-full rounded-xl border border-slate-300 px-2.5 py-2 text-sm"
              >
                {Array.from({ length: 12 }, (_, idx) => idx + 1).map((m) => (
                  <option key={m} value={m}>
                    {formatMonthYear(year, m).split(' ')[0]}
                  </option>
                ))}
              </select>
              <select
                aria-label="History year"
                value={year}
                onChange={(e) => updatePeriod(Number(e.target.value), month)}
                className="w-24 rounded-xl border border-slate-300 px-2 py-2 text-sm"
              >
                {[initialPeriod.year - 1, initialPeriod.year, initialPeriod.year + 1].map((y) => (
                  <option key={y} value={y}>
                    {y}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {loading ? (
            <LoadingSpinner label="Loading customers..." />
          ) : customers.length === 0 ? (
            <EmptyState
              title="No matching customers"
              description="Try adjusting your customer search or filters."
            />
          ) : (
            <DataTable
              columns={customerColumns}
              rows={customers}
              rowKey={(c) => c.id}
              meta={custMeta}
              onPageChange={setCustPage}
            />
          )}
        </>
      )}

      {tab === 'records' && (
        <>
          <div className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-4 sm:grid-cols-4">
            <div>
              <label className="block text-xs font-medium text-slate-500">
                Date (clear for all)
              </label>
              <input
                type="date"
                value={dateFilter}
                onChange={(e) => {
                  setPage(1);
                  setDateFilter(e.target.value);
                }}
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-500">Session</label>
              <select
                value={sessionFilter}
                onChange={(e) => {
                  setPage(1);
                  setSessionFilter(e.target.value);
                }}
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-1.5 text-sm"
              >
                <option value="">All Sessions</option>
                <option value="morning">Morning</option>
                <option value="evening">Evening</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-500">Status</label>
              <select
                value={statusFilter}
                onChange={(e) => {
                  setPage(1);
                  setStatusFilter(e.target.value);
                }}
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-1.5 text-sm"
              >
                <option value="">All Statuses</option>
                <option value="delivered">Delivered</option>
                <option value="not_taken">Not Taken</option>
              </select>
            </div>
            <div className="flex items-end">
              <button
                type="button"
                onClick={() => {
                  setDateFilter('');
                  setSessionFilter('');
                  setStatusFilter('');
                  setPage(1);
                }}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
              >
                Clear Filters
              </button>
            </div>
          </div>

          {loading ? (
            <LoadingSpinner />
          ) : deliveries.length === 0 ? (
            <EmptyState
              title="No delivery records match filters"
              description="Try clearing the date filter or wait for staff to log entries."
            />
          ) : (
            <DataTable
              columns={columns}
              rows={deliveries}
              rowKey={(r) => r.id}
              meta={meta}
              onPageChange={setPage}
            />
          )}
        </>
      )}

      {tab === 'requests' && (
        <div className="space-y-3">
          {requests.length === 0 ? (
            <EmptyState
              title="No correction requests"
              description="Customer-submitted delivery correction requests will appear here."
            />
          ) : (
            requests.map((req) => (
              <div
                key={req.id}
                className="flex flex-col justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-5 sm:flex-row sm:items-center"
              >
                <div>
                  <div className="flex items-center gap-2">
                    <Link
                      to={`/admin/deliveries/customer/${req.customer_id}`}
                      className="font-bold text-slate-900 hover:text-brand-700 hover:underline"
                    >
                      {req.customer_name}
                    </Link>
                    <StatusBadge status={req.status} />
                  </div>
                  <div className="mt-1 text-sm text-slate-700">
                    {req.requested_date} ({req.session}) → Requested:{' '}
                    <strong>
                      {req.requested_status === 'not_taken'
                        ? 'Not Taken (0 ml)'
                        : `${req.requested_quantity_ml} ml`}
                    </strong>
                  </div>
                  <div className="mt-1 text-xs text-slate-500">Reason: {req.reason}</div>
                </div>
                {req.status === 'pending' && (
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        setReviewingReq(req);
                        setReviewDecision('approve');
                      }}
                      className="inline-flex items-center gap-1 rounded-xl bg-brand-700 px-3.5 py-2 text-xs font-semibold text-white"
                    >
                      <Check className="h-3.5 w-3.5" /> Approve
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setReviewingReq(req);
                        setReviewDecision('reject');
                      }}
                      className="inline-flex items-center gap-1 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2 text-xs font-semibold text-red-700"
                    >
                      <X className="h-3.5 w-3.5" /> Reject
                    </button>
                  </div>
                )}
              </div>
            ))
          )}
        </div>
      )}

      {/* Admin Correction Modal */}
      <Modal
        open={Boolean(correcting)}
        onClose={() => setCorrecting(null)}
        title="Correct Delivery Record"
        subtitle={
          correcting
            ? `${correcting.customer_name} • ${correcting.delivery_date} (${correcting.session})`
            : ''
        }
      >
        <form onSubmit={handleCorrectSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700">Status</label>
            <select
              value={corrStatus}
              onChange={(e) => {
                const st = e.target.value as 'delivered' | 'not_taken';
                setCorrStatus(st);
                if (st === 'not_taken') setCorrMl('0');
              }}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="delivered">Delivered</option>
              <option value="not_taken">Not Taken (0 ml)</option>
            </select>
          </div>
          {corrStatus === 'delivered' && (
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                Quantity (ml)
              </label>
              <input
                required
                type="number"
                min="1"
                value={corrMl}
                onChange={(e) => setCorrMl(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          )}
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              Mandatory Correction Reason *
            </label>
            <textarea
              required
              minLength={5}
              rows={3}
              value={corrReason}
              onChange={(e) => setCorrReason(e.target.value)}
              placeholder="Explain why this entry is being corrected..."
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setCorrecting(null)}
              className="rounded-xl border border-slate-300 px-4 py-2 text-sm font-medium"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-brand-700 px-5 py-2 text-sm font-semibold text-white"
            >
              Save Audited Correction
            </button>
          </div>
        </form>
      </Modal>

      {/* Audit History Modal */}
      <Modal
        open={Boolean(auditModal)}
        onClose={() => setAuditModal(null)}
        title="Delivery Audit History"
        maxWidthClass="max-w-2xl"
      >
        {auditModal && (
          <div className="space-y-3 text-xs">
            {auditModal.history.map((h) => (
              <div key={h.id} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                <div className="flex items-center justify-between font-semibold text-slate-900">
                  <span>{h.action}</span>
                  <span className="text-slate-500">{h.created_at}</span>
                </div>
                {h.reason && <div className="mt-1 text-slate-700">Reason: {h.reason}</div>}
                {h.before_state && (
                  <div className="mt-1 text-slate-600">
                    Before: <code>{JSON.stringify(h.before_state)}</code>
                  </div>
                )}
                {h.after_state && (
                  <div className="mt-0.5 text-slate-600">
                    After: <code>{JSON.stringify(h.after_state)}</code>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </Modal>

      {/* Review Correction Request Modal */}
      <Modal
        open={Boolean(reviewingReq)}
        onClose={() => setReviewingReq(null)}
        title={`${reviewDecision === 'approve' ? 'Approve' : 'Reject'} Correction Request`}
      >
        <form onSubmit={handleReviewSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              Review Notes *
            </label>
            <textarea
              required
              minLength={3}
              rows={3}
              value={reviewNotes}
              onChange={(e) => setReviewNotes(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setReviewingReq(null)}
              className="rounded-xl border border-slate-300 px-4 py-2 text-sm font-medium"
            >
              Cancel
            </button>
            <button
              type="submit"
              className={`rounded-xl px-5 py-2 text-sm font-semibold text-white ${
                reviewDecision === 'reject' ? 'bg-red-600' : 'bg-brand-700'
              }`}
            >
              Confirm {reviewDecision === 'approve' ? 'Approval' : 'Rejection'}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
