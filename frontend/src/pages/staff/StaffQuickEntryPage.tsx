import React, { useCallback, useEffect, useState } from 'react';
import { Ban, Check, Layers, Search } from 'lucide-react';
import { EmptyState } from '../../components/EmptyState';
import { LoadingSpinner } from '../../components/LoadingSpinner';
import { StatusBadge } from '../../components/StatusBadge';
import { useToast } from '../../context/ToastContext';
import { api, extractApiError, isRequestCanceled } from '../../services/api';
import { Customer, DeliveryRecord } from '../../types';
import { formatLitres, todayIST } from '../../utils/format';

const QUICK_PRESETS = [
  { label: '500 ml', ml: 500 },
  { label: '750 ml', ml: 750 },
  { label: '1 L', ml: 1000 },
  { label: '1.5 L', ml: 1500 },
  { label: '2 L', ml: 2000 },
  { label: '2.5 L', ml: 2500 },
  { label: '3 L', ml: 3000 },
  { label: '3.5 L', ml: 3500 },
  { label: '4 L', ml: 4000 },
];

interface DraftEntry {
  status: 'delivered' | 'not_taken';
  quantity_ml: number;
  customMode?: boolean;
}

export const StaffQuickEntryPage: React.FC = () => {
  const { showToast } = useToast();
  const [deliveryDate, setDeliveryDate] = useState(todayIST());
  const [session, setSession] = useState<'morning' | 'evening'>('morning');
  const [search, setSearch] = useState('');
  const [pendingCustomers, setPendingCustomers] = useState<Customer[]>([]);
  const [savedRecords, setSavedRecords] = useState<DeliveryRecord[]>([]);
  const [drafts, setDrafts] = useState<Record<string, DraftEntry>>({});
  const [savingId, setSavingId] = useState<string | null>(null);
  const [bulkSaving, setBulkSaving] = useState(false);
  const [loading, setLoading] = useState(true);

  const loadWorklist = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      try {
        const [pendResp, savedResp] = await Promise.all([
          api.get(`/deliveries/pending?date=${deliveryDate}&session=${session}`, { signal }),
          api.get(`/deliveries?date=${deliveryDate}&session=${session}&per_page=100`, { signal }),
        ]);
        if (signal?.aborted) return;
        setPendingCustomers(pendResp.data?.data?.customers ?? []);
        setSavedRecords(savedResp.data?.data ?? []);
      } catch (err) {
        if (!isRequestCanceled(err)) {
          showToast(extractApiError(err), 'error');
        }
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [deliveryDate, session, showToast]
  );

  useEffect(() => {
    const controller = new AbortController();
    setDrafts({});
    void loadWorklist(controller.signal);
    return () => {
      controller.abort();
    };
  }, [loadWorklist]);

  const setCustomerDraft = (
    customerId: string,
    status: 'delivered' | 'not_taken',
    quantity_ml: number,
    customMode = false
  ) => {
    setDrafts((prev) => ({
      ...prev,
      [customerId]: { status, quantity_ml, customMode },
    }));
  };

  const saveSingleCustomer = async (
    customer: Customer,
    override?: { status: 'delivered' | 'not_taken'; quantity_ml: number }
  ) => {
    const entry = override || drafts[customer.id];
    if (!entry) {
      showToast('Select a quantity or Not Taken first.', 'error');
      return;
    }
    if (entry.status === 'delivered' && entry.quantity_ml <= 0) {
      showToast('Quantity must be greater than 0 ml.', 'error');
      return;
    }
    setSavingId(customer.id);
    try {
      await api.post('/deliveries', {
        customer_id: customer.id,
        delivery_date: deliveryDate,
        session,
        status: entry.status,
        quantity_ml: entry.status === 'not_taken' ? 0 : entry.quantity_ml,
      });
      showToast(`Saved ${customer.full_name}.`);
      setDrafts((prev) => {
        const copy = { ...prev };
        delete copy[customer.id];
        return copy;
      });
      loadWorklist();
    } catch (err) {
      showToast(extractApiError(err), 'error');
    } finally {
      setSavingId(null);
    }
  };

  const handleBulkSave = async () => {
    const entries = Object.entries(drafts)
      .filter(([, d]) => d.status === 'not_taken' || d.quantity_ml > 0)
      .map(([customer_id, d]) => ({
        customer_id,
        status: d.status,
        quantity_ml: d.status === 'not_taken' ? 0 : d.quantity_ml,
      }));

    if (entries.length === 0) {
      showToast('Select quantities for one or more customers first.', 'error');
      return;
    }

    setBulkSaving(true);
    try {
      const resp = await api.post('/deliveries/bulk', {
        delivery_date: deliveryDate,
        session,
        entries,
      });
      showToast(resp.data?.message || `Saved ${entries.length} entries.`);
      setDrafts({});
      loadWorklist();
    } catch (err) {
      showToast(extractApiError(err), 'error');
    } finally {
      setBulkSaving(false);
    }
  };

  const filteredPending = pendingCustomers.filter((c) => {
    if (!search.trim()) return true;
    const q = search.toLowerCase();
    return (
      c.full_name.toLowerCase().includes(q) ||
      c.address.toLowerCase().includes(q) ||
      c.whatsapp_number.includes(q)
    );
  });

  const selectedCount = Object.values(drafts).filter(
    (d) => d.status === 'not_taken' || d.quantity_ml > 0
  ).length;

  const totalSavedMl = savedRecords.reduce((acc, r) => acc + r.quantity_ml, 0);

  return (
    <div className="space-y-5">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Quick Delivery Entry</h1>
          <p className="text-sm text-slate-500">
            Tap a preset quantity for instant save or stage multiple customers for bulk save.
          </p>
        </div>
        {selectedCount > 0 && (
          <button
            type="button"
            disabled={bulkSaving}
            onClick={handleBulkSave}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-brand-700 px-4 py-2.5 text-sm font-bold text-white shadow-md hover:bg-brand-800 disabled:opacity-60"
          >
            <Layers className="h-4 w-4" />
            {bulkSaving ? 'Saving Bulk...' : `Bulk Save (${selectedCount})`}
          </button>
        )}
      </div>

      {/* Controls */}
      <div className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-4 sm:grid-cols-3">
        <div>
          <label className="block text-xs font-semibold text-slate-600">Date</label>
          <input
            type="date"
            value={deliveryDate}
            onChange={(e) => setDeliveryDate(e.target.value)}
            className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
          />
        </div>
        <div>
          <label className="block text-xs font-semibold text-slate-600">Session</label>
          <div className="mt-1 grid grid-cols-2 gap-2">
            {(['morning', 'evening'] as const).map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => setSession(s)}
                className={`rounded-xl py-2 text-sm font-semibold capitalize ${
                  session === s
                    ? 'bg-brand-700 text-white'
                    : 'border border-slate-300 bg-white text-slate-700'
                }`}
              >
                {s}
              </button>
            ))}
          </div>
        </div>
        <div>
          <label className="block text-xs font-semibold text-slate-600">Search</label>
          <div className="relative mt-1">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Name or address..."
              className="w-full rounded-xl border border-slate-300 py-2 pl-9 pr-3 text-sm"
            />
          </div>
        </div>
      </div>

      {/* Summary Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-brand-50 px-4 py-2.5 text-xs font-semibold text-brand-900">
        <span>Pending: {pendingCustomers.length}</span>
        <span>
          Saved ({session}): {savedRecords.length} • Total: {formatLitres(totalSavedMl, true)}
        </span>
      </div>

      {loading ? (
        <LoadingSpinner label="Loading delivery route..." />
      ) : filteredPending.length === 0 ? (
        <EmptyState
          title="All scheduled entries completed!"
          description={`No pending ${session} deliveries left for ${deliveryDate}.`}
        />
      ) : (
        <div className="space-y-4">
          {filteredPending.map((cust) => {
            const draft = drafts[cust.id];
            return (
              <div
                key={cust.id}
                className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm"
              >
                <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
                  <div>
                    <div className="text-base font-bold text-slate-900">{cust.full_name}</div>
                    <div className="text-xs text-slate-500">
                      {cust.address} • {cust.milk_type?.name} (₹{cust.current_price_per_litre}/L)
                    </div>
                  </div>
                  {draft && (
                    <span className="inline-flex w-fit items-center gap-1 rounded-full bg-brand-100 px-3 py-1 text-xs font-bold text-brand-800">
                      Selected:{' '}
                      {draft.status === 'not_taken'
                        ? 'Not Taken'
                        : `${draft.quantity_ml} ml`}
                    </span>
                  )}
                </div>

                {/* Quick Quantity Buttons */}
                <div className="mt-3 grid grid-cols-3 gap-2 sm:grid-cols-6">
                  {QUICK_PRESETS.map((p) => {
                    const active =
                      draft?.status === 'delivered' &&
                      draft.quantity_ml === p.ml &&
                      !draft.customMode;
                    return (
                      <button
                        key={p.ml}
                        type="button"
                        onClick={() => setCustomerDraft(cust.id, 'delivered', p.ml, false)}
                        className={`rounded-xl border py-2.5 text-xs font-bold transition ${
                          active
                            ? 'border-brand-700 bg-brand-700 text-white'
                            : 'border-slate-200 bg-slate-50 text-slate-800 hover:bg-brand-50'
                        }`}
                      >
                        {p.label}
                      </button>
                    );
                  })}
                  <button
                    type="button"
                    onClick={() =>
                      setCustomerDraft(
                        cust.id,
                        'delivered',
                        draft?.quantity_ml && draft.quantity_ml > 0 ? draft.quantity_ml : 1250,
                        true
                      )
                    }
                    className={`rounded-xl border py-2.5 text-xs font-bold ${
                      draft?.customMode
                        ? 'border-brand-700 bg-brand-700 text-white'
                        : 'border-slate-200 bg-slate-50 text-slate-800'
                    }`}
                  >
                    Custom
                  </button>
                  <button
                    type="button"
                    onClick={() => setCustomerDraft(cust.id, 'not_taken', 0, false)}
                    className={`inline-flex items-center justify-center gap-1 rounded-xl border py-2.5 text-xs font-bold ${
                      draft?.status === 'not_taken'
                        ? 'border-slate-800 bg-slate-800 text-white'
                        : 'border-red-200 bg-red-50 text-red-700'
                    }`}
                  >
                    <Ban className="h-3.5 w-3.5" /> Not Taken
                  </button>
                </div>

                {draft?.customMode && (
                  <div className="mt-3 flex items-center gap-2">
                    <label className="text-xs font-semibold text-slate-600">
                      Custom Quantity (ml):
                    </label>
                    <input
                      type="number"
                      min={50}
                      step={50}
                      value={draft.quantity_ml}
                      onChange={(e) =>
                        setCustomerDraft(cust.id, 'delivered', Number(e.target.value), true)
                      }
                      className="w-32 rounded-xl border border-slate-300 px-3 py-1.5 text-sm font-semibold"
                    />
                  </div>
                )}

                <div className="mt-3 flex justify-end">
                  <button
                    type="button"
                    disabled={!draft || savingId === cust.id}
                    onClick={() => saveSingleCustomer(cust)}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-brand-700 px-4 py-2 text-xs font-bold text-white disabled:opacity-40"
                  >
                    <Check className="h-4 w-4" />
                    {savingId === cust.id ? 'Saving...' : 'Save Entry'}
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Saved Entries Today */}
      {savedRecords.length > 0 && (
        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <h2 className="mb-3 text-sm font-bold text-slate-900">
            Saved {session} Entries ({savedRecords.length})
          </h2>
          <div className="divide-y divide-slate-100 text-sm">
            {savedRecords.map((r) => (
              <div key={r.id} className="flex items-center justify-between py-2">
                <div>
                  <div className="font-semibold text-slate-900">{r.customer_name}</div>
                  <div className="text-xs text-slate-500">{r.area || '-'}</div>
                </div>
                <div className="flex items-center gap-2.5">
                  <StatusBadge status={r.status} />
                  <span className="font-bold">{formatLitres(r.quantity_litres)}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
