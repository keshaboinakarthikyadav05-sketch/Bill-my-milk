import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  Copy,
  Edit3,
  Eye,
  History,
  KeyRound,
  Plus,
  Power,
  RotateCcw,
  Search,
  Tag,
  Trash2,
} from 'lucide-react';
import { ConfirmDialog } from '../../components/ConfirmDialog';
import { DataTable, Column } from '../../components/DataTable';
import { EmptyState } from '../../components/EmptyState';
import { LoadingSpinner } from '../../components/LoadingSpinner';
import { Modal } from '../../components/Modal';
import { StatusBadge } from '../../components/StatusBadge';
import { useToast } from '../../context/ToastContext';
import { useDebouncedValue } from '../../hooks/useDebouncedValue';
import { api, extractApiError, isRequestCanceled } from '../../services/api';
import {
  Customer,
  DeliveryRecord,
  MilkPriceHistory,
  MilkType,
  MonthlyBill,
  PaginationMeta,
  PaymentRecord,
  StaffMember,
} from '../../types';
import { formatINR, formatLitres, todayIST } from '../../utils/format';

const STRICT_TEN_DIGIT_RE = /^[0-9]{10}$/;
const POSITIVE_DECIMAL_RE = /^(?:[0-9]+(?:\.[0-9]{1,3})?|\.[0-9]{1,3})$/;

function parsePositiveLitres(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed || !POSITIVE_DECIMAL_RE.test(trimmed)) return null;
  const num = Number(trimmed);
  if (!Number.isFinite(num) || num <= 0 || num > 100) return null;
  return num;
}

function formatRegularQtyLabel(raw: string | null | undefined): string {
  if (!raw) return '';
  const n = Number(raw);
  return Number.isFinite(n) ? `${Number(n.toFixed(3))} L` : `${raw} L`;
}

export const CustomersPage: React.FC = () => {
  const { showToast } = useToast();
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [meta, setMeta] = useState<PaginationMeta | null>(null);
  const [milkTypes, setMilkTypes] = useState<MilkType[]>([]);
  const [staffList, setStaffList] = useState<StaffMember[]>([]);
  const [loading, setLoading] = useState(true);

  const [search, setSearch] = useState('');
  const debouncedSearch = useDebouncedValue(search, 250);
  const [statusFilter, setStatusFilter] = useState('all');
  const [staffFilter, setStaffFilter] = useState('');
  const [page, setPage] = useState(1);

  const [formModalOpen, setFormModalOpen] = useState(false);
  const [editingCustomer, setEditingCustomer] = useState<Customer | null>(null);
  const [whatsappError, setWhatsappError] = useState<string | null>(null);
  const [regularQtyError, setRegularQtyError] = useState<string | null>(null);

  const [bulkQtyOpen, setBulkQtyOpen] = useState(false);
  const [bulkQtyLoading, setBulkQtyLoading] = useState(false);
  const [bulkQtySaving, setBulkQtySaving] = useState(false);
  const [bulkQtyOnlyMissing, setBulkQtyOnlyMissing] = useState(true);
  const [bulkQtySearch, setBulkQtySearch] = useState('');
  const [bulkQtyError, setBulkQtyError] = useState<string | null>(null);
  const [bulkQtyCustomers, setBulkQtyCustomers] = useState<Customer[]>([]);
  const [bulkQtyDrafts, setBulkQtyDrafts] = useState<Record<string, string>>({});

  const [tempPasswordInfo, setTempPasswordInfo] = useState<{
    name: string;
    username: string;
    password: string;
  } | null>(null);

  const [detailCustomer, setDetailCustomer] = useState<Customer | null>(null);
  const [detailTab, setDetailTab] = useState<'deliveries' | 'bills' | 'payments' | 'prices'>('deliveries');
  const [detailDeliveries, setDetailDeliveries] = useState<DeliveryRecord[]>([]);
  const [detailBills, setDetailBills] = useState<MonthlyBill[]>([]);
  const [detailPayments, setDetailPayments] = useState<PaymentRecord[]>([]);
  const [detailPrices, setDetailPrices] = useState<MilkPriceHistory[]>([]);

  const [newPriceVal, setNewPriceVal] = useState('');
  const [newPriceDate, setNewPriceDate] = useState(todayIST());
  const [newPriceReason, setNewPriceReason] = useState('');

  const [toggleTarget, setToggleTarget] = useState<Customer | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Customer | null>(null);
  const [deleteSummary, setDeleteSummary] = useState<{
    deliveries_count: number;
    invoices_count: number;
    payments_count: number;
    outstanding_balance: string;
  } | null>(null);
  const [deleteSummaryLoading, setDeleteSummaryLoading] = useState(false);
  const [deleteReason, setDeleteReason] = useState('');
  const [deletingCustomer, setDeletingCustomer] = useState(false);
  const [restoreTarget, setRestoreTarget] = useState<Customer | null>(null);

  const [form, setForm] = useState({
    full_name: '',
    whatsapp_number: '',
    email: '',
    alternate_phone: '',
    address: '',
    area: '',
    milk_type_id: '',
    regular_milk_quantity_litres: '1.0',
    price_per_litre: '60.00',
    service_start_date: todayIST(),
    service_end_date: '',
    assigned_staff_id: '',
    morning_enabled: true,
    evening_enabled: false,
    whatsapp_opt_in: true,
    opening_balance: '0.00',
  });

  const loadMetadata = useCallback(async (signal?: AbortSignal) => {
    try {
      const [mtResp, stResp] = await Promise.all([
        api.get('/milk-types?active_only=true', { signal }),
        api.get('/staff?per_page=100&include_stats=false', { signal }),
      ]);
      if (signal?.aborted) return;
      const mts: MilkType[] = mtResp.data?.data ?? [];
      setMilkTypes(mts);
      setStaffList(stResp.data?.data ?? []);
      if (mts.length > 0) {
        setForm((prev) => ({
          ...prev,
          milk_type_id: prev.milk_type_id || mts[0].id,
          price_per_litre: prev.price_per_litre || mts[0].default_price_per_litre,
        }));
      }
    } catch {
      // handled on main load
    }
  }, []);

  const loadCustomers = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      try {
        const params = new URLSearchParams({
          page: String(page),
          per_page: '15',
          status: statusFilter,
        });
        if (debouncedSearch.trim()) params.set('q', debouncedSearch.trim());
        if (staffFilter) params.set('staff_id', staffFilter);
        const resp = await api.get(`/customers?${params.toString()}`, { signal });
        if (signal?.aborted) return;
        setCustomers(resp.data?.data ?? []);
        setMeta(resp.data?.meta ?? null);
      } catch (err) {
        if (!isRequestCanceled(err)) {
          showToast(extractApiError(err, 'Failed to load customers.'), 'error');
        }
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [page, statusFilter, debouncedSearch, staffFilter, showToast]
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadMetadata(controller.signal);
    return () => {
      controller.abort();
    };
  }, [loadMetadata]);

  useEffect(() => {
    const controller = new AbortController();
    void loadCustomers(controller.signal);
    return () => {
      controller.abort();
    };
  }, [loadCustomers]);

  const openCreateModal = () => {
    setEditingCustomer(null);
    setWhatsappError(null);
    setRegularQtyError(null);
    const defaultMt = milkTypes[0];
    setForm({
      full_name: '',
      whatsapp_number: '',
      email: '',
      alternate_phone: '',
      address: '',
      area: '',
      milk_type_id: defaultMt?.id || '',
      regular_milk_quantity_litres: '',
      price_per_litre: defaultMt?.default_price_per_litre || '60.00',
      service_start_date: todayIST(),
      service_end_date: '',
      assigned_staff_id: '',
      morning_enabled: true,
      evening_enabled: false,
      whatsapp_opt_in: true,
      opening_balance: '0.00',
    });
    setFormModalOpen(true);
  };

  const openEditModal = (c: Customer) => {
    setEditingCustomer(c);
    setWhatsappError(null);
    setRegularQtyError(null);
    const qtyNum = c.regular_milk_quantity_litres ? Number(c.regular_milk_quantity_litres) : null;
    setForm({
      full_name: c.full_name,
      whatsapp_number: c.whatsapp_number,
      email: c.email || '',
      alternate_phone: c.alternate_phone || '',
      address: c.address,
      area: c.area || '',
      milk_type_id: c.milk_type_id,
      regular_milk_quantity_litres:
        qtyNum !== null && Number.isFinite(qtyNum) ? String(Number(qtyNum.toFixed(3))) : '',
      price_per_litre: c.current_price_per_litre,
      service_start_date: c.service_start_date,
      service_end_date: c.service_end_date || '',
      assigned_staff_id: c.assigned_staff?.id || '',
      morning_enabled: c.morning_enabled,
      evening_enabled: c.evening_enabled,
      whatsapp_opt_in: c.whatsapp_opt_in,
      opening_balance: c.opening_balance,
    });
    setFormModalOpen(true);
  };

  const handleWhatsappInputChange = (rawValue: string) => {
    const digitsOnly = rawValue.replace(/\D/g, '').slice(0, 10);
    setForm((prev) => ({ ...prev, whatsapp_number: digitsOnly }));
    if (!digitsOnly) {
      setWhatsappError('WhatsApp number is required.');
    } else if (!STRICT_TEN_DIGIT_RE.test(digitsOnly)) {
      setWhatsappError('WhatsApp number must contain exactly 10 digits (0-9 only).');
    } else {
      setWhatsappError(null);
    }
  };

  const handleRegularQtyChange = (rawValue: string) => {
    setForm((prev) => ({ ...prev, regular_milk_quantity_litres: rawValue }));
    const trimmed = rawValue.trim();
    if (!trimmed) {
      setRegularQtyError('Regular daily milk quantity (Liters) is required.');
    } else if (parsePositiveLitres(trimmed) === null) {
      setRegularQtyError('Enter a valid positive number in liters (e.g., 0.5, 1.0, 1.5).');
    } else {
      setRegularQtyError(null);
    }
  };

  const openBulkRegularQtyModal = async () => {
    setBulkQtyOpen(true);
    setBulkQtyLoading(true);
    setBulkQtySearch('');
    setBulkQtyError(null);
    try {
      const allActive: Customer[] = [];
      let currentPage = 1;
      let hasNext = true;
      while (hasNext && currentPage <= 25) {
        const resp = await api.get(`/customers?per_page=100&page=${currentPage}&status=active`);
        const pageItems: Customer[] = resp.data?.data ?? [];
        const pageMeta: PaginationMeta | undefined = resp.data?.meta;
        allActive.push(...pageItems);
        hasNext = Boolean(pageMeta?.has_next);
        currentPage += 1;
      }

      setBulkQtyCustomers(allActive);
      const initialDrafts: Record<string, string> = {};
      for (const c of allActive) {
        if (c.regular_milk_quantity_litres) {
          const n = Number(c.regular_milk_quantity_litres);
          initialDrafts[c.id] = Number.isFinite(n) ? String(Number(n.toFixed(3))) : '';
        } else {
          initialDrafts[c.id] = '';
        }
      }
      setBulkQtyDrafts(initialDrafts);
      const hasMissing = allActive.some((c) => !c.regular_milk_quantity_litres);
      setBulkQtyOnlyMissing(hasMissing);
    } catch (err) {
      showToast(extractApiError(err, 'Failed to load customers for bulk update.'), 'error');
      setBulkQtyOpen(false);
    } finally {
      setBulkQtyLoading(false);
    }
  };

  const handleBulkSaveRegularQty = async (e: React.FormEvent) => {
    e.preventDefault();
    setBulkQtyError(null);
    const updates: Array<{ customer_id: string; regular_milk_quantity_litres: string }> = [];
    for (const c of bulkQtyCustomers) {
      const raw = (bulkQtyDrafts[c.id] ?? '').trim();
      if (!raw) continue;
      const existingNum = c.regular_milk_quantity_litres ? Number(c.regular_milk_quantity_litres) : null;
      const parsed = parsePositiveLitres(raw);
      if (parsed === null) {
        const msg = `Invalid regular quantity for ${c.full_name}. Enter a positive number in liters.`;
        setBulkQtyError(msg);
        showToast(msg, 'error');
        return;
      }
      if (existingNum === null || Math.abs(parsed - existingNum) > 0.0001) {
        updates.push({
          customer_id: c.id,
          regular_milk_quantity_litres: parsed.toFixed(3),
        });
      }
    }

    if (updates.length === 0) {
      const msg = 'Enter or modify at least one customer regular quantity before saving.';
      setBulkQtyError(msg);
      showToast(msg, 'error');
      return;
    }

    setBulkQtySaving(true);
    try {
      await api.patch('/customers/bulk-regular-quantity', { updates });
      showToast(`Updated regular milk quantity for ${updates.length} customer(s).`);
      setBulkQtyOpen(false);
      loadCustomers();
    } catch (err) {
      const rawData =
        typeof err === 'object' &&
        err !== null &&
        'response' in err &&
        (err as { response?: { status?: number; data?: { code?: string } } }).response;
      const errCode = rawData ? rawData.data?.code : undefined;
      const errStatus = rawData ? rawData.status : undefined;
      const msg =
        errStatus === 422 && errCode === 'INVALID_UUID'
          ? 'Your backend server on Render has not deployed the bulk regular quantity endpoint yet. Please deploy the latest backend commit on Render (and run migrations), then click Save again.'
          : extractApiError(err, 'Failed to bulk update regular quantities.');
      setBulkQtyError(msg);
      showToast(msg, 'error');
    } finally {
      setBulkQtySaving(false);
    }
  };

  const handleSaveCustomer = async (e: React.FormEvent) => {
    e.preventDefault();

    const whatsappUnchangedLegacy =
      Boolean(editingCustomer) && form.whatsapp_number === editingCustomer?.whatsapp_number;
    if (!whatsappUnchangedLegacy && !STRICT_TEN_DIGIT_RE.test(form.whatsapp_number)) {
      const msg = 'WhatsApp number must contain exactly 10 digits (0-9 only, no +91 or spaces).';
      setWhatsappError(msg);
      showToast(msg, 'error');
      return;
    }

    const regTrimmed = form.regular_milk_quantity_litres.trim();
    const parsedReg = parsePositiveLitres(regTrimmed);
    if (!editingCustomer || regTrimmed.length > 0) {
      if (parsedReg === null) {
        const msg = 'Regular daily milk quantity must be a valid positive number in liters (e.g., 0.5, 1.5).';
        setRegularQtyError(msg);
        showToast(msg, 'error');
        return;
      }
    }

    try {
      if (editingCustomer) {
        const patchBody: Record<string, unknown> = {
          full_name: form.full_name,
          email: form.email.trim() || null,
          alternate_phone: form.alternate_phone || null,
          address: form.address,
          area: form.area || null,
          milk_type_id: form.milk_type_id,
          service_start_date: form.service_start_date,
          service_end_date: form.service_end_date || null,
          morning_enabled: form.morning_enabled,
          evening_enabled: form.evening_enabled,
          whatsapp_opt_in: form.whatsapp_opt_in,
        };
        if (!whatsappUnchangedLegacy) {
          patchBody.whatsapp_number = form.whatsapp_number;
        }
        if (parsedReg !== null) {
          patchBody.regular_milk_quantity_litres = parsedReg.toFixed(3);
        }
        await api.patch(`/customers/${editingCustomer.id}`, patchBody);
        if (form.assigned_staff_id && form.assigned_staff_id !== editingCustomer.assigned_staff?.id) {
          await api.post('/assignments', {
            staff_id: form.assigned_staff_id,
            customer_ids: [editingCustomer.id],
          });
        }
        showToast('Customer updated successfully.');
        setFormModalOpen(false);
      } else {
        const resp = await api.post('/customers', {
          ...form,
          regular_milk_quantity_litres: parsedReg!.toFixed(3),
          email: form.email.trim() || null,
          alternate_phone: form.alternate_phone || null,
          area: form.area || null,
          service_end_date: form.service_end_date || null,
          assigned_staff_id: form.assigned_staff_id || null,
        });
        const created = resp.data?.data;
        setFormModalOpen(false);
        setTempPasswordInfo({
          name: created.customer.full_name,
          username: created.customer.username,
          password: created.temporary_password,
        });
        showToast('Customer created.');
      }
      loadCustomers();
    } catch (err) {
      showToast(extractApiError(err, 'Failed to save customer.'), 'error');
    }
  };

  const openDetails = async (c: Customer) => {
    setDetailCustomer(c);
    setDetailTab('deliveries');
    setNewPriceVal(c.current_price_per_litre);
    setNewPriceDate(todayIST());
    try {
      const [delResp, billResp, payResp, priceResp] = await Promise.all([
        api.get(`/customers/${c.id}/deliveries?per_page=31`),
        api.get(`/customers/${c.id}/bills`),
        api.get(`/customers/${c.id}/payments`),
        api.get(`/customers/${c.id}/prices`),
      ]);
      setDetailDeliveries(delResp.data?.data ?? []);
      setDetailBills(billResp.data?.data ?? []);
      setDetailPayments(payResp.data?.data ?? []);
      setDetailPrices(priceResp.data?.data ?? []);
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const handleAddPrice = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detailCustomer) return;
    try {
      await api.post(`/customers/${detailCustomer.id}/prices`, {
        price_per_litre: newPriceVal,
        effective_from: newPriceDate,
        reason: newPriceReason || 'Rate revision',
      });
      showToast('Price history updated.');
      setNewPriceReason('');
      const priceResp = await api.get(`/customers/${detailCustomer.id}/prices`);
      setDetailPrices(priceResp.data?.data ?? []);
      loadCustomers();
    } catch (err) {
      showToast(extractApiError(err, 'Failed to update price.'), 'error');
    }
  };

  const handleResetPassword = async (c: Customer) => {
    try {
      const resp = await api.post(`/customers/${c.id}/reset-password`, {
        require_change_on_login: true,
      });
      setTempPasswordInfo({
        name: c.full_name,
        username: c.username,
        password: resp.data?.data?.temporary_password,
      });
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const handleToggleStatus = async () => {
    if (!toggleTarget) return;
    try {
      const action = toggleTarget.is_active ? 'deactivate' : 'reactivate';
      await api.post(`/customers/${toggleTarget.id}/${action}`);
      showToast(
        `${toggleTarget.full_name} ${toggleTarget.is_active ? 'deactivated' : 'reactivated'}.`
      );
      setToggleTarget(null);
      loadCustomers();
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const openDeleteModal = async (c: Customer) => {
    setDeleteTarget(c);
    setDeleteSummary(null);
    setDeleteReason('');
    setDeleteSummaryLoading(true);
    try {
      const resp = await api.get(`/customers/${c.id}/deletion-summary`);
      setDeleteSummary(resp.data?.data ?? null);
    } catch (err) {
      showToast(extractApiError(err, 'Failed to load customer records summary.'), 'error');
      setDeleteTarget(null);
    } finally {
      setDeleteSummaryLoading(false);
    }
  };

  const handleConfirmDelete = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!deleteTarget) return;
    setDeletingCustomer(true);
    try {
      await api.delete(`/customers/${deleteTarget.id}`, {
        data: { reason: deleteReason.trim() || undefined },
      });
      showToast(
        `${deleteTarget.full_name} archived safely. Deliveries, invoices, and payment history preserved.`
      );
      setDeleteTarget(null);
      loadCustomers();
    } catch (err) {
      showToast(extractApiError(err, 'Failed to archive customer.'), 'error');
    } finally {
      setDeletingCustomer(false);
    }
  };

  const handleRestoreCustomer = async () => {
    if (!restoreTarget) return;
    try {
      await api.post(`/customers/${restoreTarget.id}/restore`, { reactivate: true });
      showToast(`${restoreTarget.full_name} restored to active customers.`);
      setRestoreTarget(null);
      loadCustomers();
    } catch (err) {
      showToast(extractApiError(err, 'Failed to restore customer.'), 'error');
    }
  };

  const columns: Column<Customer>[] = [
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
      key: 'area',
      header: 'Area & Staff',
      render: (c) => (
        <div>
          <div className="text-slate-800">{c.area || '-'}</div>
          <div className="text-xs text-slate-500">
            Staff: {c.assigned_staff?.full_name || 'Unassigned'}
          </div>
        </div>
      ),
    },
    {
      key: 'plan',
      header: 'Milk & Rate',
      render: (c) => (
        <div>
          <div className="font-medium text-slate-800">
            {c.milk_type?.name} • {formatINR(c.current_price_per_litre)}/L
          </div>
          <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-slate-500">
              {[c.morning_enabled ? 'Morning' : null, c.evening_enabled ? 'Evening' : null]
                .filter(Boolean)
                .join(' + ')}
            </span>
            {c.regular_milk_quantity_litres ? (
              <span className="inline-flex rounded-md bg-brand-50 px-1.5 py-0.5 font-semibold text-brand-800">
                Regular: {formatRegularQtyLabel(c.regular_milk_quantity_litres)}
              </span>
            ) : (
              <span className="inline-flex rounded-md bg-amber-50 px-1.5 py-0.5 font-semibold text-amber-800">
                Regular quantity not configured
              </span>
            )}
          </div>
        </div>
      ),
    },
    {
      key: 'balance',
      header: 'Balance',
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
      key: 'actions',
      header: 'Actions',
      align: 'right',
      render: (c) => (
        <div className="flex justify-end gap-1">
          <Link
            to={`/admin/deliveries/customer/${c.id}`}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-brand-700"
            title="Full monthly history & billing ledger"
          >
            <History className="h-4 w-4" />
          </Link>
          <button
            type="button"
            onClick={() => openDetails(c)}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-brand-700"
            title="Quick details & pricing"
          >
            <Eye className="h-4 w-4" />
          </button>
          {c.is_deleted ? (
            <button
              type="button"
              onClick={() => setRestoreTarget(c)}
              className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2 py-1 text-xs font-semibold text-emerald-700 hover:bg-emerald-100"
              title="Restore customer"
            >
              <RotateCcw className="h-3.5 w-3.5" /> Restore
            </button>
          ) : (
            <>
              <button
                type="button"
                onClick={() => openEditModal(c)}
                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900"
                title="Edit customer"
              >
                <Edit3 className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => handleResetPassword(c)}
                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-amber-700"
                title="Reset password"
              >
                <KeyRound className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => setToggleTarget(c)}
                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-amber-700"
                title={c.is_active ? 'Deactivate' : 'Reactivate'}
              >
                <Power className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => openDeleteModal(c)}
                className="rounded-lg p-1.5 text-red-600 hover:bg-red-50 hover:text-red-700"
                title="Delete / Archive customer"
              >
                <Trash2 className="h-4 w-4" />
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
          <h1 className="text-2xl font-bold text-slate-900">Customers</h1>
          <p className="text-sm text-slate-500">
            Manage milk subscriptions, schedules, effective-dated rates, and staff assignment.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => void openBulkRegularQtyModal()}
            className="inline-flex items-center gap-2 rounded-xl border border-brand-200 bg-brand-50 px-4 py-2.5 text-sm font-semibold text-brand-800 hover:bg-brand-100"
          >
            Bulk Set Regular Qty
          </button>
          <button
            type="button"
            onClick={openCreateModal}
            className="inline-flex items-center gap-2 rounded-xl bg-brand-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-brand-800"
          >
            <Plus className="h-4 w-4" /> Add Customer
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-4 sm:grid-cols-3">
        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            type="text"
            value={search}
            onChange={(e) => {
              setPage(1);
              setSearch(e.target.value);
            }}
            placeholder="Search name, WhatsApp, address..."
            className="w-full rounded-xl border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-brand-600 focus:outline-none"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => {
            setPage(1);
            setStatusFilter(e.target.value);
          }}
          className="rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-brand-600 focus:outline-none"
        >
          <option value="all">Active &amp; Inactive</option>
          <option value="active">Active Only</option>
          <option value="inactive">Inactive Only</option>
          <option value="deleted">Archived / Deleted</option>
        </select>
        <select
          value={staffFilter}
          onChange={(e) => {
            setPage(1);
            setStaffFilter(e.target.value);
          }}
          className="rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-brand-600 focus:outline-none"
        >
          <option value="">All Assigned Staff</option>
          {staffList.map((s) => (
            <option key={s.id} value={s.id}>
              {s.full_name}
            </option>
          ))}
        </select>
      </div>

      {loading ? (
        <LoadingSpinner label="Loading customers..." />
      ) : customers.length === 0 ? (
        <EmptyState
          title="No customers found"
          description="Add your first dairy customer or adjust your search filters."
          action={
            <button
              type="button"
              onClick={openCreateModal}
              className="rounded-xl bg-brand-700 px-4 py-2 text-sm font-semibold text-white"
            >
              Add Customer
            </button>
          }
        />
      ) : (
        <DataTable
          columns={columns}
          rows={customers}
          rowKey={(c) => c.id}
          meta={meta}
          onPageChange={setPage}
          mobileCard={(c) => (
            <div className="space-y-2">
              <div className="flex items-start justify-between">
                <div>
                  <div className="font-semibold text-slate-900">{c.full_name}</div>
                  <div className="text-xs text-slate-500">
                    {c.whatsapp_number} • {c.area || c.address}
                  </div>
                </div>
                <StatusBadge status={c.is_active ? 'active' : 'inactive'} />
              </div>
              <div className="flex items-center justify-between text-xs text-slate-600">
                <span>
                  {c.milk_type?.name} ({formatINR(c.current_price_per_litre)}/L) •{' '}
                  {c.regular_milk_quantity_litres ? (
                    <strong className="text-brand-800">
                      Reg: {formatRegularQtyLabel(c.regular_milk_quantity_litres)}
                    </strong>
                  ) : (
                    <span className="font-semibold text-amber-700">
                      Regular quantity not configured
                    </span>
                  )}
                </span>
                <span className="font-bold text-slate-900">
                  Bal: {formatINR(c.outstanding_balance ?? 0)}
                </span>
              </div>
              <div className="flex gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => openDetails(c)}
                  className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium"
                >
                  Details &amp; Price
                </button>
                <button
                  type="button"
                  onClick={() => openEditModal(c)}
                  className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium"
                >
                  Edit
                </button>
              </div>
            </div>
          )}
        />
      )}

      {/* Create / Edit Modal */}
      <Modal
        open={formModalOpen}
        onClose={() => setFormModalOpen(false)}
        title={editingCustomer ? 'Edit Customer' : 'Add New Customer'}
        maxWidthClass="max-w-2xl"
      >
        <form onSubmit={handleSaveCustomer} className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="block text-xs font-semibold text-slate-700">Full Name *</label>
            <input
              required
              value={form.full_name}
              onChange={(e) => setForm({ ...form, full_name: e.target.value })}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label
              htmlFor="customer-whatsapp-input"
              className="block text-xs font-semibold text-slate-700"
            >
              WhatsApp Number (Username) *
            </label>
            <input
              id="customer-whatsapp-input"
              required
              type="tel"
              inputMode="numeric"
              maxLength={10}
              pattern="[0-9]{10}"
              placeholder="10-digit WhatsApp number (0-9 only)"
              value={form.whatsapp_number}
              onChange={(e) => handleWhatsappInputChange(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
            {whatsappError ? (
              <p className="mt-1 text-xs text-red-600">{whatsappError}</p>
            ) : (
              <p className="mt-1 text-[11px] text-slate-500">
                Exactly 10 digits (0-9), without +91 or spaces.
              </p>
            )}
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">Alternate Phone</label>
            <input
              value={form.alternate_phone}
              onChange={(e) => setForm({ ...form, alternate_phone: e.target.value })}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div className="sm:col-span-2">
            <label className="block text-xs font-semibold text-slate-700">
              Email Address (Optional — enables Email &amp; Google login)
            </label>
            <input
              type="email"
              value={form.email}
              onChange={(e) => setForm({ ...form, email: e.target.value })}
              placeholder="customer@example.com"
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">Area / Locality</label>
            <input
              value={form.area}
              onChange={(e) => setForm({ ...form, area: e.target.value })}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div className="sm:col-span-2">
            <label className="block text-xs font-semibold text-slate-700">Address *</label>
            <input
              required
              value={form.address}
              onChange={(e) => setForm({ ...form, address: e.target.value })}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">Milk Type *</label>
            <select
              value={form.milk_type_id}
              onChange={(e) => {
                const mt = milkTypes.find((m) => m.id === e.target.value);
                setForm({
                  ...form,
                  milk_type_id: e.target.value,
                  price_per_litre:
                    !editingCustomer && mt ? mt.default_price_per_litre : form.price_per_litre,
                });
              }}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            >
              {milkTypes.map((mt) => (
                <option key={mt.id} value={mt.id}>
                  {mt.name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label
              htmlFor="customer-regular-qty-input"
              className="block text-xs font-semibold text-slate-700"
            >
              Regular Daily Milk Quantity (Liters) {editingCustomer ? '' : '*'}
            </label>
            <div className="relative mt-1">
              <input
                id="customer-regular-qty-input"
                required={!editingCustomer}
                type="number"
                step="0.05"
                min="0.05"
                max="100"
                placeholder="e.g., 1.5"
                value={form.regular_milk_quantity_litres}
                onChange={(e) => handleRegularQtyChange(e.target.value)}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 pr-14 text-sm"
              />
              <span className="pointer-events-none absolute right-3 top-2 text-xs font-semibold text-slate-500">
                Liters
              </span>
            </div>
            {regularQtyError ? (
              <p className="mt-1 text-xs text-red-600">{regularQtyError}</p>
            ) : editingCustomer && !form.regular_milk_quantity_litres.trim() ? (
              <p className="mt-1 text-xs font-medium text-amber-700">
                Regular quantity not configured — enter daily liters (e.g., 0.5, 1.0, 1.5).
              </p>
            ) : (
              <p className="mt-1 text-[11px] text-slate-500">
                Supports decimals like 0.5, 0.75, 1.25, 1.5, 2.0 Liters.
              </p>
            )}
          </div>
          {!editingCustomer && (
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                Price Per Litre (₹) *
              </label>
              <input
                required
                type="number"
                step="0.01"
                min="1"
                value={form.price_per_litre}
                onChange={(e) => setForm({ ...form, price_per_litre: e.target.value })}
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          )}
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              Service Start Date *
            </label>
            <input
              required
              type="date"
              value={form.service_start_date}
              onChange={(e) => setForm({ ...form, service_start_date: e.target.value })}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              Service End Date (optional)
            </label>
            <input
              type="date"
              value={form.service_end_date}
              onChange={(e) => setForm({ ...form, service_end_date: e.target.value })}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">Assigned Staff</label>
            <select
              value={form.assigned_staff_id}
              onChange={(e) => setForm({ ...form, assigned_staff_id: e.target.value })}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="">Unassigned</option>
              {staffList.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.full_name} {s.assigned_area ? `(${s.assigned_area})` : ''}
                </option>
              ))}
            </select>
          </div>
          {!editingCustomer && (
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                Opening Balance (₹)
              </label>
              <input
                type="number"
                step="0.01"
                value={form.opening_balance}
                onChange={(e) => setForm({ ...form, opening_balance: e.target.value })}
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          )}
          <div className="flex flex-wrap gap-5 sm:col-span-2 pt-1">
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={form.morning_enabled}
                onChange={(e) => setForm({ ...form, morning_enabled: e.target.checked })}
              />
              Morning Delivery
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={form.evening_enabled}
                onChange={(e) => setForm({ ...form, evening_enabled: e.target.checked })}
              />
              Evening Delivery
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={form.whatsapp_opt_in}
                onChange={(e) => setForm({ ...form, whatsapp_opt_in: e.target.checked })}
              />
              WhatsApp Invoice Opt-in
            </label>
          </div>
          <div className="flex justify-end gap-2 sm:col-span-2 pt-3">
            <button
              type="button"
              onClick={() => setFormModalOpen(false)}
              className="rounded-xl border border-slate-300 px-4 py-2 text-sm font-medium"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-brand-700 px-5 py-2 text-sm font-semibold text-white hover:bg-brand-800"
            >
              {editingCustomer ? 'Save Changes' : 'Create Customer'}
            </button>
          </div>
        </form>
      </Modal>

      {/* One-Time Temporary Password Display */}
      <Modal
        open={Boolean(tempPasswordInfo)}
        onClose={() => setTempPasswordInfo(null)}
        title="One-Time Temporary Credentials"
        subtitle="Displayed once only. Customer must change password at first login."
        maxWidthClass="max-w-md"
      >
        {tempPasswordInfo && (
          <div className="space-y-4">
            <div className="rounded-xl border border-brand-200 bg-brand-50 p-4 text-sm space-y-2">
              <div>
                <span className="text-slate-600">Customer:</span>{' '}
                <strong className="text-slate-900">{tempPasswordInfo.name}</strong>
              </div>
              <div>
                <span className="text-slate-600">Username:</span>{' '}
                <strong className="text-slate-900">{tempPasswordInfo.username}</strong>
              </div>
              <div className="flex items-center justify-between pt-1">
                <span>
                  <span className="text-slate-600">Temporary Password:</span>{' '}
                  <code className="rounded bg-white px-2 py-0.5 font-mono font-bold text-brand-800">
                    {tempPasswordInfo.password}
                  </code>
                </span>
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard?.writeText(tempPasswordInfo.password);
                    showToast('Password copied to clipboard.');
                  }}
                  className="inline-flex items-center gap-1 rounded-lg border border-brand-300 bg-white px-2 py-1 text-xs font-medium text-brand-800"
                >
                  <Copy className="h-3.5 w-3.5" /> Copy
                </button>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setTempPasswordInfo(null)}
              className="w-full rounded-xl bg-brand-700 py-2 text-sm font-semibold text-white"
            >
              Done
            </button>
          </div>
        )}
      </Modal>

      {/* Customer Detail + Price History Modal */}
      <Modal
        open={Boolean(detailCustomer)}
        onClose={() => setDetailCustomer(null)}
        title={detailCustomer?.full_name || 'Customer Details'}
        subtitle={
          detailCustomer
            ? `${detailCustomer.customer_code} • ${detailCustomer.whatsapp_number} • ${detailCustomer.address}`
            : ''
        }
        maxWidthClass="max-w-3xl"
      >
        {detailCustomer && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5 text-xs">
              <div>
                <span className="text-slate-500">Milk Plan:</span>{' '}
                <strong className="text-slate-900">
                  {detailCustomer.milk_type?.name} ({formatINR(detailCustomer.current_price_per_litre)}/L)
                </strong>
              </div>
              <div>
                <span className="text-slate-500">Regular Daily Milk Quantity:</span>{' '}
                {detailCustomer.regular_milk_quantity_litres ? (
                  <strong className="text-brand-800">
                    {formatRegularQtyLabel(detailCustomer.regular_milk_quantity_litres)}
                  </strong>
                ) : (
                  <span className="font-semibold text-amber-700">
                    Regular quantity not configured
                  </span>
                )}
              </div>
            </div>

            <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
              {(['deliveries', 'bills', 'payments', 'prices'] as const).map((tab) => (
                <button
                  key={tab}
                  type="button"
                  onClick={() => setDetailTab(tab)}
                  className={`rounded-xl px-3.5 py-1.5 text-xs font-semibold capitalize ${
                    detailTab === tab
                      ? 'bg-brand-700 text-white'
                      : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                  }`}
                >
                  {tab === 'prices' ? 'Price Schedule' : tab}
                </button>
              ))}
            </div>

            {detailTab === 'deliveries' && (
              <div className="max-h-72 overflow-y-auto divide-y divide-slate-100 text-sm">
                {detailDeliveries.length === 0 ? (
                  <p className="py-6 text-center text-slate-500">No delivery history yet.</p>
                ) : (
                  detailDeliveries.map((d) => (
                    <div key={d.id} className="flex items-center justify-between py-2">
                      <div>
                        <span className="font-medium">{d.delivery_date}</span> ({d.session})
                        {d.is_corrected && (
                          <span className="ml-2 text-xs text-amber-700">(Corrected)</span>
                        )}
                      </div>
                      <div className="flex items-center gap-3">
                        <StatusBadge status={d.status} />
                        <span className="font-semibold">{formatLitres(d.quantity_litres)}</span>
                        <span className="text-slate-600">{formatINR(d.charge)}</span>
                      </div>
                    </div>
                  ))
                )}
              </div>
            )}

            {detailTab === 'bills' && (
              <div className="max-h-72 overflow-y-auto divide-y divide-slate-100 text-sm">
                {detailBills.length === 0 ? (
                  <p className="py-6 text-center text-slate-500">No invoices generated yet.</p>
                ) : (
                  detailBills.map((b) => (
                    <div key={b.id} className="flex items-center justify-between py-2">
                      <div>
                        <div className="font-semibold">{b.invoice_number}</div>
                        <div className="text-xs text-slate-500">
                          {b.billing_year}-{String(b.billing_month).padStart(2, '0')} •{' '}
                          {formatLitres(b.total_litres)}
                        </div>
                      </div>
                      <div className="flex items-center gap-3">
                        <StatusBadge status={b.payment_status} />
                        <span className="font-semibold">{formatINR(b.balance_due)} due</span>
                      </div>
                    </div>
                  ))
                )}
              </div>
            )}

            {detailTab === 'payments' && (
              <div className="max-h-72 overflow-y-auto divide-y divide-slate-100 text-sm">
                {detailPayments.length === 0 ? (
                  <p className="py-6 text-center text-slate-500">No payments recorded yet.</p>
                ) : (
                  detailPayments.map((p) => (
                    <div key={p.id} className="flex items-center justify-between py-2">
                      <div>
                        <div className="font-semibold">{p.payment_number}</div>
                        <div className="text-xs text-slate-500">
                          {p.payment_date} • {p.payment_method.toUpperCase()}
                        </div>
                      </div>
                      <span className="font-bold text-brand-700">{formatINR(p.amount)}</span>
                    </div>
                  ))
                )}
              </div>
            )}

            {detailTab === 'prices' && (
              <div className="space-y-4">
                <form
                  onSubmit={handleAddPrice}
                  className="grid gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 sm:grid-cols-4"
                >
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">
                      New Rate (₹/L)
                    </label>
                    <input
                      required
                      type="number"
                      step="0.01"
                      min="1"
                      value={newPriceVal}
                      onChange={(e) => setNewPriceVal(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">
                      Effective From
                    </label>
                    <input
                      required
                      type="date"
                      value={newPriceDate}
                      onChange={(e) => setNewPriceDate(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">Reason</label>
                    <input
                      value={newPriceReason}
                      onChange={(e) => setNewPriceReason(e.target.value)}
                      placeholder="Seasonal revision"
                      className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                    />
                  </div>
                  <div className="flex items-end">
                    <button
                      type="submit"
                      className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-brand-700 px-3 py-2 text-xs font-semibold text-white hover:bg-brand-800"
                    >
                      <Tag className="h-3.5 w-3.5" /> Update Rate
                    </button>
                  </div>
                </form>

                <div className="divide-y divide-slate-100 text-sm">
                  {detailPrices.map((ph) => (
                    <div key={ph.id} className="flex items-center justify-between py-2">
                      <div>
                        <span className="font-semibold text-slate-900">
                          {formatINR(ph.price_per_litre)} / L
                        </span>
                        <span className="ml-2 text-xs text-slate-500">
                          {ph.effective_from} → {ph.effective_to || 'Ongoing'}
                        </span>
                      </div>
                      <span className="text-xs text-slate-500">{ph.reason}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </Modal>

      {/* Bulk Set Regular Daily Milk Quantity Modal */}
      <Modal
        open={bulkQtyOpen}
        onClose={() => !bulkQtySaving && setBulkQtyOpen(false)}
        title="Bulk Set Regular Daily Milk Quantity (Liters)"
        subtitle="Update regular daily milk quantities safely without affecting historical deliveries, bills, or payments."
        maxWidthClass="max-w-3xl"
      >
        {bulkQtyLoading ? (
          <LoadingSpinner label="Loading customers..." />
        ) : (
          <form onSubmit={(e) => void handleBulkSaveRegularQty(e)} className="space-y-4">
            {bulkQtyError && (
              <div
                role="alert"
                className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-800"
              >
                {bulkQtyError}
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-50 p-3 text-xs">
              <span className="font-medium text-slate-700">
                Missing configuration:{' '}
                <strong className="text-amber-700">
                  {bulkQtyCustomers.filter((c) => !c.regular_milk_quantity_litres).length}
                </strong>{' '}
                of {bulkQtyCustomers.length} active customers
              </span>
              <label className="flex items-center gap-2 font-semibold text-slate-700">
                <input
                  type="checkbox"
                  checked={bulkQtyOnlyMissing}
                  onChange={(e) => setBulkQtyOnlyMissing(e.target.checked)}
                />
                Show unconfigured only
              </label>
            </div>

            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
              <input
                type="text"
                value={bulkQtySearch}
                onChange={(e) => setBulkQtySearch(e.target.value)}
                placeholder="Search customer by name, code, WhatsApp, or address..."
                className="w-full rounded-xl border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-brand-600 focus:outline-none"
              />
            </div>

            <div className="max-h-80 divide-y divide-slate-100 overflow-y-auto rounded-xl border border-slate-200">
              {(() => {
                const q = bulkQtySearch.trim().toLowerCase();
                const visibleBulkCustomers = bulkQtyCustomers.filter((c) => {
                  if (bulkQtyOnlyMissing && c.regular_milk_quantity_litres) return false;
                  if (!q) return true;
                  return (
                    c.full_name.toLowerCase().includes(q) ||
                    c.customer_code.toLowerCase().includes(q) ||
                    c.whatsapp_number.toLowerCase().includes(q) ||
                    (c.area || '').toLowerCase().includes(q) ||
                    c.address.toLowerCase().includes(q)
                  );
                });
                if (visibleBulkCustomers.length === 0) {
                  return (
                    <div className="p-6 text-center text-sm text-slate-500">
                      {q
                        ? 'No matching active customers found.'
                        : 'All active customers already have regular quantities configured.'}
                    </div>
                  );
                }
                return visibleBulkCustomers.map((c) => (
                  <div
                    key={c.id}
                    className="flex flex-col gap-2 px-3.5 py-2.5 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div>
                      <div className="text-sm font-semibold text-slate-900">
                        {c.full_name}{' '}
                        <span className="text-xs font-normal text-slate-500">
                          ({c.customer_code} • {c.whatsapp_number})
                        </span>
                      </div>
                      <div className="text-xs text-slate-500">
                        {c.milk_type?.name} • {c.area || c.address}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <input
                        type="number"
                        step="0.05"
                        min="0.05"
                        max="100"
                        placeholder="e.g., 1.5"
                        aria-label={`Regular liters for ${c.full_name}`}
                        value={bulkQtyDrafts[c.id] ?? ''}
                        onChange={(e) => {
                          setBulkQtyError(null);
                          setBulkQtyDrafts((prev) => ({ ...prev, [c.id]: e.target.value }));
                        }}
                        className="w-28 rounded-lg border border-slate-300 px-2.5 py-1.5 text-sm"
                      />
                      <span className="text-xs font-semibold text-slate-600">Liters</span>
                    </div>
                  </div>
                ));
              })()}
            </div>

            <div className="flex justify-end gap-2 border-t border-slate-200 pt-3">
              <button
                type="button"
                disabled={bulkQtySaving}
                onClick={() => setBulkQtyOpen(false)}
                className="rounded-xl border border-slate-300 px-4 py-2 text-sm font-medium"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={bulkQtySaving}
                className="rounded-xl bg-brand-700 px-5 py-2 text-sm font-semibold text-white hover:bg-brand-800 disabled:opacity-60"
              >
                {bulkQtySaving ? 'Saving...' : 'Save Regular Quantities'}
              </button>
            </div>
          </form>
        )}
      </Modal>

      <ConfirmDialog
        open={Boolean(toggleTarget)}
        onClose={() => setToggleTarget(null)}
        onConfirm={handleToggleStatus}
        title={toggleTarget?.is_active ? 'Deactivate Customer' : 'Reactivate Customer'}
        message={
          toggleTarget?.is_active
            ? `Deactivate ${toggleTarget.full_name}? They will no longer be able to log in or receive scheduled deliveries.`
            : `Reactivate ${toggleTarget?.full_name}?`
        }
        confirmLabel={toggleTarget?.is_active ? 'Deactivate' : 'Reactivate'}
        danger={Boolean(toggleTarget?.is_active)}
      />

      <ConfirmDialog
        open={Boolean(restoreTarget)}
        onClose={() => setRestoreTarget(null)}
        onConfirm={handleRestoreCustomer}
        title="Restore Archived Customer"
        message={`Restore ${restoreTarget?.full_name} (${restoreTarget?.customer_code}) to active customers and re-enable their account?`}
        confirmLabel="Restore Customer"
      />

      <Modal
        open={Boolean(deleteTarget)}
        onClose={() => !deletingCustomer && setDeleteTarget(null)}
        title="Delete / Archive Customer"
        maxWidthClass="max-w-lg"
      >
        {deleteTarget && (
          <form onSubmit={handleConfirmDelete} className="space-y-4">
            <div className="flex items-start gap-3 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-900">
              <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-red-600" />
              <div>
                <div className="font-bold">
                  {deleteTarget.full_name} ({deleteTarget.customer_code})
                </div>
                <div className="text-xs text-red-800">
                  Phone / WhatsApp: {deleteTarget.whatsapp_number}
                </div>
              </div>
            </div>

            {deleteSummaryLoading ? (
              <LoadingSpinner label="Checking historical records..." />
            ) : (
              deleteSummary && (
                <div className="grid grid-cols-2 gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-sm sm:grid-cols-4">
                  <div>
                    <div className="text-[11px] font-medium text-slate-500">Deliveries</div>
                    <div className="font-bold text-slate-900">{deleteSummary.deliveries_count}</div>
                  </div>
                  <div>
                    <div className="text-[11px] font-medium text-slate-500">Invoices</div>
                    <div className="font-bold text-slate-900">{deleteSummary.invoices_count}</div>
                  </div>
                  <div>
                    <div className="text-[11px] font-medium text-slate-500">Payments</div>
                    <div className="font-bold text-slate-900">{deleteSummary.payments_count}</div>
                  </div>
                  <div>
                    <div className="text-[11px] font-medium text-slate-500">Balance Due</div>
                    <div className="font-bold text-red-700">
                      {formatINR(deleteSummary.outstanding_balance)}
                    </div>
                  </div>
                </div>
              )
            )}

            <p className="text-xs leading-relaxed text-slate-600">
              Archiving this customer immediately revokes their portal access and removes them
              from active delivery schedules and future bulk billing.{' '}
              <span className="font-semibold text-slate-900">
                All existing delivery logs, invoices, payments, and audit trails are safely
                preserved
              </span>{' '}
              and remain accessible in Archived Customers and Financial Reports. You can restore
              this customer anytime.
            </p>

            <div>
              <label className="block text-xs font-semibold text-slate-700">
                Reason for deletion / archival (recorded in audit log)
              </label>
              <input
                value={deleteReason}
                onChange={(e) => setDeleteReason(e.target.value)}
                placeholder="e.g. Customer moved out of delivery area"
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
              />
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                disabled={deletingCustomer}
                onClick={() => setDeleteTarget(null)}
                className="rounded-xl border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={deletingCustomer || deleteSummaryLoading}
                className="inline-flex items-center gap-1.5 rounded-xl bg-red-600 px-4 py-2 text-sm font-semibold text-white hover:bg-red-700 disabled:opacity-60"
              >
                <Trash2 className="h-4 w-4" />
                {deletingCustomer ? 'Archiving...' : 'Confirm Archive / Delete'}
              </button>
            </div>
          </form>
        )}
      </Modal>
    </div>
  );
};
