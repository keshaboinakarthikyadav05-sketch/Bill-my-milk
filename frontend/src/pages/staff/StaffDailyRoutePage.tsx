import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  Circle,
  GripVertical,
  MapPin,
  Milk,
  Moon,
  Phone,
  Play,
  Plus,
  RotateCcw,
  Route as RouteIcon,
  Save,
  Search,
  Sun,
  Trash2,
} from 'lucide-react';
import { ConfirmDialog } from '../../components/ConfirmDialog';
import { EmptyState } from '../../components/EmptyState';
import { LoadingSpinner } from '../../components/LoadingSpinner';
import { Modal } from '../../components/Modal';
import { StatusBadge } from '../../components/StatusBadge';
import { useToast } from '../../context/ToastContext';
import { api, extractApiError, isRequestCanceled } from '../../services/api';
import {
  StaffDailyRouteAvailableCustomer,
  StaffDailyRouteResponse,
  StaffDailyRouteSessionSummary,
  StaffDailyRouteStop,
  StaffDailyRouteStopDelivery,
} from '../../types';
import { formatINR, todayIST } from '../../utils/format';

type RouteSession = 'morning' | 'evening';
type RouteEntryMode = 'REGULAR' | 'ADD' | 'NOT_TAKEN';
type RouteFilterMode = 'all' | 'pending' | 'saved';

interface StopDeliveryDraft {
  mode: RouteEntryMode;
  addLitres: string;
  validationError: string | null;
  saveError: string | null;
}

const ADD_QUICK_OPTIONS: Array<{ label: string; litres: string }> = [
  { label: '500 ml', litres: '0.5' },
  { label: '750 ml', litres: '0.75' },
  { label: '1 L', litres: '1' },
  { label: '1.5 L', litres: '1.5' },
  { label: '2 L', litres: '2' },
  { label: '2.5 L', litres: '2.5' },
];

const POSITIVE_LITRES_RE = /^(?:[0-9]+(?:\.[0-9]{1,3})?|\.[0-9]{1,3})$/;

function parseAddLitres(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed || !POSITIVE_LITRES_RE.test(trimmed)) return null;
  const val = Number(trimmed);
  if (!Number.isFinite(val) || val <= 0 || val > 100) return null;
  return val;
}

function formatLitreDisplay(raw: string | number | null | undefined): string {
  if (raw === null || raw === undefined || raw === '') return '';
  const n = Number(raw);
  if (!Number.isFinite(n)) return `${raw} L`;
  return `${Number(n.toFixed(3))} L`;
}

function computeClientSessionSummary(
  stops: StaffDailyRouteStop[],
  sessionName: RouteSession
): StaffDailyRouteSessionSummary {
  const eligible = stops.filter((s) =>
    sessionName === 'morning'
      ? s.customer.in_service_today && s.customer.morning_enabled
      : s.customer.in_service_today && s.customer.evening_enabled
  );
  const total_customers = eligible.length;
  let saved_count = 0;
  let delivered_count = 0;
  let not_taken_count = 0;
  let total_ml = 0;
  for (const s of eligible) {
    const rec = s.today_deliveries[sessionName];
    if (rec) {
      saved_count += 1;
      total_ml += rec.quantity_ml;
      if (rec.status === 'not_taken') not_taken_count += 1;
      else delivered_count += 1;
    }
  }
  const pending_count = Math.max(0, total_customers - saved_count);
  const progress_percentage =
    total_customers > 0 ? Number(((saved_count / total_customers) * 100).toFixed(2)) : 0;
  return {
    session: sessionName,
    total_customers,
    saved_count,
    delivered_count,
    not_taken_count,
    pending_count,
    total_ml,
    total_litres: (total_ml / 1000).toFixed(3),
    progress_percentage,
  };
}

function formatSessionDeliveryLabel(
  sessionName: string,
  enabled: boolean,
  rec: StaffDailyRouteStopDelivery | null
): { text: string; tone: string } {
  if (!enabled) {
    return { text: `${sessionName}: Off`, tone: 'bg-slate-100 text-slate-500 border-slate-200' };
  }
  if (!rec) {
    return {
      text: `${sessionName}: Pending`,
      tone: 'bg-amber-50 text-amber-800 border-amber-200',
    };
  }
  if (rec.status === 'not_taken') {
    return {
      text: `${sessionName}: Not Taken (0 L)`,
      tone: 'bg-slate-100 text-slate-700 border-slate-200',
    };
  }
  const litres = Number(rec.quantity_litres);
  const formatted = Number.isNaN(litres) ? `${rec.quantity_ml} ml` : `${Number(litres.toFixed(3))} L`;
  return {
    text: `${sessionName}: ${formatted}`,
    tone: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  };
}

export const StaffDailyRoutePage: React.FC = () => {
  const { showToast } = useToast();

  const [selectedDate, setSelectedDate] = useState<string>(todayIST());
  const [selectedSession, setSelectedSession] = useState<RouteSession | null>(null);
  const [statusFilter, setStatusFilter] = useState<RouteFilterMode>('all');
  const [routeData, setRouteData] = useState<StaffDailyRouteResponse | null>(null);
  const [orderedStops, setOrderedStops] = useState<StaffDailyRouteStop[]>([]);
  const [hasOrderChanges, setHasOrderChanges] = useState(false);

  const [drafts, setDrafts] = useState<Record<string, StopDeliveryDraft>>({});
  const [savingDeliveryKeys, setSavingDeliveryKeys] = useState<Record<string, boolean>>({});
  const savingInFlightRef = useRef<Set<string>>(new Set());

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [savingOrder, setSavingOrder] = useState(false);
  const [startingRoute, setStartingRoute] = useState(false);
  const [togglingCustomerId, setTogglingCustomerId] = useState<string | null>(null);

  // Drag & drop state
  const [draggedStopId, setDraggedStopId] = useState<string | null>(null);
  const [dragOverStopId, setDragOverStopId] = useState<string | null>(null);

  // Add Customer modal state
  const [addModalOpen, setAddModalOpen] = useState(false);
  const [availableCustomers, setAvailableCustomers] = useState<StaffDailyRouteAvailableCustomer[]>(
    []
  );
  const [loadingAvailable, setLoadingAvailable] = useState(false);
  const [customerSearch, setCustomerSearch] = useState('');
  const [selectedCustomerId, setSelectedCustomerId] = useState<string>('');
  const [insertPosition, setInsertPosition] = useState<number>(1);
  const [stopNotes, setStopNotes] = useState('');
  const [addingCustomer, setAddingCustomer] = useState(false);

  // Remove confirmation dialog state
  const [pendingRemoveStop, setPendingRemoveStop] = useState<{
    stop: StaffDailyRouteStop;
    displayPosition: number;
  } | null>(null);
  const [removingStop, setRemovingStop] = useState(false);

  const applyServerRoute = useCallback((payload: StaffDailyRouteResponse) => {
    setRouteData(payload);
    setOrderedStops(payload.items);
    setHasOrderChanges(false);
  }, []);

  const fetchRoute = useCallback(
    async (dateValue: string, signal?: AbortSignal) => {
      setLoading(true);
      setError(null);
      try {
        const res = await api.get<{ data: StaffDailyRouteResponse }>('/staff-portal/route', {
          params: { date: dateValue },
          signal,
        });
        if (signal?.aborted) return;
        applyServerRoute(res.data.data);
      } catch (err) {
        if (!isRequestCanceled(err)) {
          setError(extractApiError(err, 'Unable to load your daily route.'));
        }
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [applyServerRoute]
  );

  useEffect(() => {
    const controller = new AbortController();
    void fetchRoute(selectedDate, controller.signal);
    return () => {
      controller.abort();
    };
  }, [fetchRoute, selectedDate]);

  const fetchAvailableCustomers = useCallback(
    async (query = '') => {
      setLoadingAvailable(true);
      try {
        const res = await api.get<{ data: StaffDailyRouteAvailableCustomer[] }>(
          '/staff-portal/route/available-customers',
          {
            params: query.trim() ? { q: query.trim() } : undefined,
          }
        );
        setAvailableCustomers(res.data.data);
      } catch (err) {
        showToast(extractApiError(err, 'Failed to load assigned customers.'), 'error');
      } finally {
        setLoadingAvailable(false);
      }
    },
    [showToast]
  );

  const openAddModal = () => {
    setCustomerSearch('');
    setSelectedCustomerId('');
    setStopNotes('');
    setInsertPosition(orderedStops.length + 1);
    setAddModalOpen(true);
    void fetchAvailableCustomers('');
  };

  const filteredAvailableCustomers = useMemo(() => {
    const q = customerSearch.trim().toLowerCase();
    if (!q) return availableCustomers;
    return availableCustomers.filter(
      (c) =>
        c.full_name.toLowerCase().includes(q) ||
        c.customer_code.toLowerCase().includes(q) ||
        c.whatsapp_number.toLowerCase().includes(q) ||
        c.address.toLowerCase().includes(q) ||
        (c.area || '').toLowerCase().includes(q)
    );
  }, [availableCustomers, customerSearch]);

  const positionOptions = useMemo(() => {
    if (orderedStops.length === 0) {
      return [{ value: 1, label: 'Position 1 — First stop in route' }];
    }
    const opts: Array<{ value: number; label: string }> = [
      {
        value: 1,
        label: `Position 1 — At start (before ${orderedStops[0].customer.full_name})`,
      },
    ];
    for (let i = 1; i < orderedStops.length; i += 1) {
      opts.push({
        value: i + 1,
        label: `Position ${i + 1} — Between ${orderedStops[i - 1].customer.full_name} and ${orderedStops[i].customer.full_name}`,
      });
    }
    opts.push({
      value: orderedStops.length + 1,
      label: `Position ${orderedStops.length + 1} — At end (after ${orderedStops[orderedStops.length - 1].customer.full_name})`,
    });
    return opts;
  }, [orderedStops]);

  const handleAddCustomer = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedCustomerId) {
      showToast('Please select a customer to add.', 'error');
      return;
    }
    setAddingCustomer(true);
    try {
      const res = await api.post<{ data: StaffDailyRouteResponse }>('/staff-portal/route/items', {
        customer_id: selectedCustomerId,
        position: insertPosition,
        notes: stopNotes.trim() || null,
      });
      setAddModalOpen(false);
      showToast('Customer added to your daily route.');
      if (res.data.data.route_date === selectedDate) {
        applyServerRoute(res.data.data);
      } else {
        await fetchRoute(selectedDate);
      }
    } catch (err) {
      showToast(extractApiError(err, 'Unable to add customer to route.'), 'error');
    } finally {
      setAddingCustomer(false);
    }
  };

  const handleConfirmRemove = async () => {
    if (!pendingRemoveStop) return;
    setRemovingStop(true);
    try {
      const res = await api.delete<{ data: StaffDailyRouteResponse }>(
        `/staff-portal/route/items/${pendingRemoveStop.stop.id}`
      );
      setPendingRemoveStop(null);
      showToast('Customer removed from route. Customer records were preserved.');
      if (res.data.data.route_date === selectedDate) {
        applyServerRoute(res.data.data);
      } else {
        await fetchRoute(selectedDate);
      }
    } catch (err) {
      showToast(extractApiError(err, 'Failed to remove customer from route.'), 'error');
    } finally {
      setRemovingStop(false);
    }
  };

  const moveStopByOffset = (index: number, offset: -1 | 1) => {
    const targetIndex = index + offset;
    if (targetIndex < 0 || targetIndex >= orderedStops.length) return;
    setOrderedStops((prev) => {
      const next = [...prev];
      const [moved] = next.splice(index, 1);
      next.splice(targetIndex, 0, moved);
      return next;
    });
    setHasOrderChanges(true);
  };

  const handleDropOnStop = (targetStopId: string) => {
    if (!draggedStopId || draggedStopId === targetStopId) {
      setDraggedStopId(null);
      setDragOverStopId(null);
      return;
    }
    setOrderedStops((prev) => {
      const fromIndex = prev.findIndex((s) => s.id === draggedStopId);
      const toIndex = prev.findIndex((s) => s.id === targetStopId);
      if (fromIndex === -1 || toIndex === -1) return prev;
      const next = [...prev];
      const [moved] = next.splice(fromIndex, 1);
      next.splice(toIndex, 0, moved);
      return next;
    });
    setHasOrderChanges(true);
    setDraggedStopId(null);
    setDragOverStopId(null);
  };

  const handleDiscardOrderChanges = () => {
    if (routeData) {
      setOrderedStops(routeData.items);
    }
    setHasOrderChanges(false);
  };

  const handleSaveOrder = async () => {
    if (orderedStops.length === 0) return;
    setSavingOrder(true);
    try {
      const res = await api.put<{ data: StaffDailyRouteResponse }>('/staff-portal/route/reorder', {
        item_ids: orderedStops.map((s) => s.id),
      });
      showToast('Route order saved permanently.');
      if (res.data.data.route_date === selectedDate) {
        applyServerRoute(res.data.data);
      } else {
        await fetchRoute(selectedDate);
      }
    } catch (err) {
      showToast(extractApiError(err, 'Failed to save route order.'), 'error');
    } finally {
      setSavingOrder(false);
    }
  };

  const handleStartRoute = async () => {
    setStartingRoute(true);
    try {
      const res = await api.post<{ data: StaffDailyRouteResponse }>('/staff-portal/route/start', {
        date: selectedDate,
      });
      applyServerRoute(res.data.data);
      showToast('Daily route started.');
    } catch (err) {
      showToast(extractApiError(err, 'Unable to start daily route.'), 'error');
    } finally {
      setStartingRoute(false);
    }
  };

  const handleToggleCompletion = async (stop: StaffDailyRouteStop) => {
    const nextCompleted = !stop.is_completed;
    setTogglingCustomerId(stop.customer.id);
    try {
      const res = await api.post<{ data: StaffDailyRouteResponse }>(
        '/staff-portal/route/completions',
        {
          customer_id: stop.customer.id,
          date: selectedDate,
          is_completed: nextCompleted,
        }
      );
      if (hasOrderChanges) {
        // Keep unsaved local stop sequence while syncing server completion fields
        const serverById = new Map(res.data.data.items.map((item) => [item.id, item]));
        setRouteData(res.data.data);
        setOrderedStops((prev) =>
          prev.map((item) => {
            const fresh = serverById.get(item.id);
            return fresh ? { ...fresh, sequence_number: item.sequence_number } : item;
          })
        );
      } else {
        applyServerRoute(res.data.data);
      }
      showToast(
        nextCompleted
          ? `${stop.customer.full_name} marked completed.`
          : `${stop.customer.full_name} marked pending.`
      );
    } catch (err) {
      showToast(extractApiError(err, 'Failed to update stop completion status.'), 'error');
    } finally {
      setTogglingCustomerId(null);
    }
  };

  const getDraftKey = (dateStr: string, sess: RouteSession, customerId: string) =>
    `${dateStr}:${sess}:${customerId}`;

  const selectDeliveryOption = (
    customerId: string,
    mode: RouteEntryMode
  ) => {
    if (!selectedSession) return;
    const key = getDraftKey(selectedDate, selectedSession, customerId);
    setDrafts((prev) => {
      const existing = prev[key];
      return {
        ...prev,
        [key]: {
          mode,
          addLitres: existing?.addLitres ?? '',
          validationError: null,
          saveError: null,
        },
      };
    });
  };

  const updateAddQuantityText = (customerId: string, value: string) => {
    if (!selectedSession) return;
    const key = getDraftKey(selectedDate, selectedSession, customerId);
    let validationError: string | null = null;
    if (value.trim()) {
      const parsed = parseAddLitres(value);
      if (parsed === null) {
        validationError = 'Enter a valid positive quantity in liters (e.g., 0.5, 1.25).';
      }
    }
    setDrafts((prev) => ({
      ...prev,
      [key]: {
        mode: 'ADD',
        addLitres: value,
        validationError,
        saveError: null,
      },
    }));
  };

  const handleSaveStopDelivery = async (stop: StaffDailyRouteStop) => {
    if (!selectedSession) return;
    const c = stop.customer;
    const key = getDraftKey(selectedDate, selectedSession, c.id);
    if (savingInFlightRef.current.has(key)) {
      return;
    }

    const draft = drafts[key];
    if (!draft) {
      showToast('Select REGULAR, ADD, or NOT TAKEN before saving.', 'error');
      return;
    }

    if (draft.mode === 'REGULAR' && !c.regular_milk_quantity_litres) {
      setDrafts((prev) => ({
        ...prev,
        [key]: {
          ...draft,
          validationError: 'Regular quantity is not configured. Ask Admin to set it.',
        },
      }));
      return;
    }

    let addPayloadLitres: string | undefined;
    if (draft.mode === 'ADD') {
      const parsed = parseAddLitres(draft.addLitres);
      if (parsed === null) {
        setDrafts((prev) => ({
          ...prev,
          [key]: {
            ...draft,
            validationError: 'Enter a valid positive decimal quantity in liters (e.g., 0.75, 1.25).',
          },
        }));
        return;
      }
      addPayloadLitres = parsed.toFixed(3);
    }

    savingInFlightRef.current.add(key);
    setSavingDeliveryKeys((prev) => ({ ...prev, [key]: true }));
    try {
      const res = await api.post<{
        data: { route: StaffDailyRouteResponse };
        message?: string;
      }>('/staff-portal/route/deliveries', {
        customer_id: c.id,
        delivery_date: selectedDate,
        session: selectedSession,
        entry_type: draft.mode,
        ...(addPayloadLitres ? { quantity_litres: addPayloadLitres } : {}),
      });

      const freshRoute = res.data.data.route;
      if (hasOrderChanges) {
        const freshById = new Map(freshRoute.items.map((item) => [item.id, item]));
        setRouteData(freshRoute);
        setOrderedStops((prev) =>
          prev.map((item) => {
            const nextItem = freshById.get(item.id);
            return nextItem ? { ...nextItem, sequence_number: item.sequence_number } : item;
          })
        );
      } else {
        applyServerRoute(freshRoute);
      }

      setDrafts((prev) => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
      showToast(`Saved delivery for ${c.full_name}.`);
    } catch (err) {
      const msg = extractApiError(err, 'Failed to save delivery entry. Please retry.');
      setDrafts((prev) => ({
        ...prev,
        [key]: {
          ...draft,
          saveError: msg,
        },
      }));
      showToast(msg, 'error');
    } finally {
      savingInFlightRef.current.delete(key);
      setSavingDeliveryKeys((prev) => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
    }
  };

  const summary = routeData?.summary ?? {
    total_stops: orderedStops.length,
    completed_stops: 0,
    pending_stops: orderedStops.length,
    completion_percentage: 0,
  };
  const runStatus = routeData?.run.status ?? 'not_started';

  const morningProgress = useMemo(
    () => routeData?.session_summary?.morning ?? computeClientSessionSummary(orderedStops, 'morning'),
    [routeData, orderedStops]
  );
  const eveningProgress = useMemo(
    () => routeData?.session_summary?.evening ?? computeClientSessionSummary(orderedStops, 'evening'),
    [routeData, orderedStops]
  );
  const activeSessionProgress =
    selectedSession === 'morning'
      ? morningProgress
      : selectedSession === 'evening'
      ? eveningProgress
      : null;

  const visibleStops = useMemo(() => {
    if (!selectedSession || statusFilter === 'all') return orderedStops;
    return orderedStops.filter((stop) => {
      const saved = stop.today_deliveries[selectedSession];
      const scheduled =
        selectedSession === 'morning'
          ? stop.customer.morning_enabled
          : stop.customer.evening_enabled;
      if (statusFilter === 'saved') return Boolean(saved);
      return Boolean(stop.customer.in_service_today && scheduled && !saved);
    });
  }, [orderedStops, selectedSession, statusFilter]);

  return (
    <div className="space-y-5 pb-12">
      {/* Header & Top Action Bar */}
      <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-6">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-lg bg-brand-50 px-2.5 py-1 text-xs font-semibold text-brand-800">
                <RouteIcon className="h-3.5 w-3.5" />
                Daily Routine Route
              </span>
              {selectedSession && (
                <span
                  className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-bold uppercase tracking-wide ${
                    selectedSession === 'morning'
                      ? 'bg-amber-100 text-amber-900'
                      : 'bg-indigo-100 text-indigo-900'
                  }`}
                >
                  {selectedSession === 'morning' ? (
                    <Sun className="h-3.5 w-3.5" />
                  ) : (
                    <Moon className="h-3.5 w-3.5" />
                  )}
                  {selectedSession} Session
                </span>
              )}
              {routeData?.assigned_area && (
                <span className="inline-flex items-center gap-1 rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700">
                  <MapPin className="h-3 w-3" />
                  {routeData.assigned_area}
                </span>
              )}
              <StatusBadge
                status={
                  runStatus === 'completed'
                    ? 'delivered'
                    : runStatus === 'in_progress'
                    ? 'finalized'
                    : 'pending'
                }
                label={
                  runStatus === 'completed'
                    ? 'Route Completed'
                    : runStatus === 'in_progress'
                    ? 'Route In Progress'
                    : 'Not Started'
                }
              />
            </div>
            <h1 className="mt-2 text-2xl font-bold text-slate-900">My Daily Route</h1>
            <p className="mt-1 text-sm text-slate-500">
              Select Morning or Evening to enter regular, extra/custom, or not-taken milk deliveries
              in your saved sequence.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2">
              <label htmlFor="route-date-input" className="text-xs font-semibold text-slate-600">
                Date
              </label>
              <input
                id="route-date-input"
                type="date"
                value={selectedDate}
                onChange={(e) => setSelectedDate(e.target.value || todayIST())}
                className="bg-transparent text-sm font-medium text-slate-900 focus:outline-none"
              />
              {selectedDate !== todayIST() && (
                <button
                  type="button"
                  onClick={() => setSelectedDate(todayIST())}
                  className="rounded-lg bg-white px-2 py-0.5 text-xs font-semibold text-brand-700 shadow-sm hover:bg-brand-50"
                >
                  Today
                </button>
              )}
            </div>

            <button
              type="button"
              onClick={openAddModal}
              className="inline-flex min-h-[42px] items-center gap-1.5 rounded-xl border border-brand-200 bg-brand-50 px-4 py-2 text-sm font-semibold text-brand-800 hover:bg-brand-100"
            >
              <Plus className="h-4 w-4" />
              Add Customer
            </button>

            <button
              type="button"
              onClick={() => void handleStartRoute()}
              disabled={startingRoute || orderedStops.length === 0 || runStatus === 'completed'}
              className={`inline-flex min-h-[42px] items-center gap-1.5 rounded-xl px-4 py-2 text-sm font-semibold text-white shadow-sm disabled:cursor-not-allowed disabled:opacity-50 ${
                runStatus === 'not_started'
                  ? 'bg-brand-700 hover:bg-brand-800'
                  : 'bg-emerald-600 hover:bg-emerald-700'
              }`}
            >
              <Play className="h-4 w-4" />
              {startingRoute
                ? 'Starting...'
                : runStatus === 'not_started'
                ? 'Start Route'
                : runStatus === 'in_progress'
                ? 'Route Active'
                : 'Completed Today'}
            </button>
          </div>
        </div>

        {/* Session Selection Panel */}
        <div className="mt-5 rounded-2xl border border-slate-200 bg-slate-50/80 p-3.5 sm:p-4">
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-600">
              {selectedSession ? 'Switch Delivery Session' : 'Step 1: Select Delivery Session'}
            </span>
            <span className="text-xs text-slate-500">
              Morning and Evening counts &amp; entries are tracked separately
            </span>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <button
              type="button"
              onClick={() => {
                setSelectedSession('morning');
                setStatusFilter('all');
              }}
              aria-pressed={selectedSession === 'morning'}
              className={`flex items-center justify-between rounded-xl border-2 px-4 py-3.5 text-left transition-all ${
                selectedSession === 'morning'
                  ? 'border-brand-700 bg-brand-700 text-white shadow-sm'
                  : 'border-slate-200 bg-white text-slate-900 hover:border-brand-400 hover:bg-brand-50/40'
              }`}
            >
              <div className="flex items-center gap-3">
                <div
                  className={`flex h-11 w-11 items-center justify-center rounded-xl ${
                    selectedSession === 'morning'
                      ? 'bg-white/20 text-white'
                      : 'bg-amber-100 text-amber-700'
                  }`}
                >
                  <Sun className="h-6 w-6" />
                </div>
                <div>
                  <div className="text-base font-extrabold tracking-wide">MORNING</div>
                  <div
                    className={`text-xs ${
                      selectedSession === 'morning' ? 'text-brand-100' : 'text-slate-500'
                    }`}
                  >
                    {morningProgress.saved_count}/{morningProgress.total_customers} saved •{' '}
                    {morningProgress.pending_count} pending
                  </div>
                </div>
              </div>
              <span
                className={`rounded-lg px-2.5 py-1 text-sm font-bold ${
                  selectedSession === 'morning'
                    ? 'bg-white/20 text-white'
                    : 'bg-brand-50 text-brand-800'
                }`}
              >
                {morningProgress.progress_percentage}%
              </span>
            </button>

            <button
              type="button"
              onClick={() => {
                setSelectedSession('evening');
                setStatusFilter('all');
              }}
              aria-pressed={selectedSession === 'evening'}
              className={`flex items-center justify-between rounded-xl border-2 px-4 py-3.5 text-left transition-all ${
                selectedSession === 'evening'
                  ? 'border-brand-700 bg-brand-700 text-white shadow-sm'
                  : 'border-slate-200 bg-white text-slate-900 hover:border-brand-400 hover:bg-brand-50/40'
              }`}
            >
              <div className="flex items-center gap-3">
                <div
                  className={`flex h-11 w-11 items-center justify-center rounded-xl ${
                    selectedSession === 'evening'
                      ? 'bg-white/20 text-white'
                      : 'bg-indigo-100 text-indigo-700'
                  }`}
                >
                  <Moon className="h-6 w-6" />
                </div>
                <div>
                  <div className="text-base font-extrabold tracking-wide">EVENING</div>
                  <div
                    className={`text-xs ${
                      selectedSession === 'evening' ? 'text-brand-100' : 'text-slate-500'
                    }`}
                  >
                    {eveningProgress.saved_count}/{eveningProgress.total_customers} saved •{' '}
                    {eveningProgress.pending_count} pending
                  </div>
                </div>
              </div>
              <span
                className={`rounded-lg px-2.5 py-1 text-sm font-bold ${
                  selectedSession === 'evening'
                    ? 'bg-white/20 text-white'
                    : 'bg-brand-50 text-brand-800'
                }`}
              >
                {eveningProgress.progress_percentage}%
              </span>
            </button>
          </div>
        </div>

        {/* Selected Session Progress Bar */}
        {selectedSession && activeSessionProgress && (
          <div className="mt-4 rounded-xl bg-slate-50 p-3.5 sm:p-4">
            <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                <span className="font-bold uppercase text-brand-800">
                  {selectedSession} Progress:
                </span>
                <span className="font-semibold text-slate-900">
                  {activeSessionProgress.saved_count} of {activeSessionProgress.total_customers}{' '}
                  saved
                </span>
                <span className="text-xs font-medium text-amber-700">
                  ({activeSessionProgress.pending_count} pending)
                </span>
                <span className="text-xs font-medium text-slate-600">
                  Delivered: {activeSessionProgress.delivered_count} • Not Taken:{' '}
                  {activeSessionProgress.not_taken_count} • Total:{' '}
                  {formatLitreDisplay(activeSessionProgress.total_litres)}
                </span>
              </div>
              <span className="font-bold text-brand-700">
                {activeSessionProgress.progress_percentage}%
              </span>
            </div>
            <div className="mt-2.5 h-2.5 w-full overflow-hidden rounded-full bg-slate-200">
              <div
                className="h-full rounded-full bg-brand-600 transition-all duration-300"
                style={{
                  width: `${Math.min(100, Math.max(0, activeSessionProgress.progress_percentage))}%`,
                }}
              />
            </div>
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap gap-1.5">
                {(
                  [
                    ['all', `All (${orderedStops.length})`],
                    ['pending', `Pending (${activeSessionProgress.pending_count})`],
                    ['saved', `Saved (${activeSessionProgress.saved_count})`],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setStatusFilter(key)}
                    className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
                      statusFilter === key
                        ? 'bg-brand-700 text-white'
                        : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-100'
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <span className="text-xs text-slate-500">
                Route stops completed: {summary.completed_stops}/{summary.total_stops}
              </span>
            </div>
          </div>
        )}
      </div>

      {/* Unsaved Reorder Sticky Banner */}
      {hasOrderChanges && (
        <div
          role="region"
          aria-label="Unsaved route order"
          className="sticky top-2 z-20 flex flex-col gap-3 rounded-2xl border border-amber-300 bg-amber-50 p-4 shadow-md sm:flex-row sm:items-center sm:justify-between"
        >
          <div className="flex items-start gap-2.5">
            <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-amber-700" />
            <div>
              <p className="text-sm font-bold text-amber-950">You changed your route order</p>
              <p className="text-xs text-amber-800">
                Tap Save Route Order to update your regular sequence permanently across all devices.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleDiscardOrderChanges}
              disabled={savingOrder}
              className="inline-flex min-h-[40px] items-center gap-1.5 rounded-xl border border-amber-300 bg-white px-3.5 py-2 text-sm font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-50"
            >
              <RotateCcw className="h-4 w-4" />
              Discard
            </button>
            <button
              type="button"
              onClick={() => void handleSaveOrder()}
              disabled={savingOrder}
              className="inline-flex min-h-[40px] items-center gap-1.5 rounded-xl bg-brand-700 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-brand-800 disabled:opacity-50"
            >
              <Save className="h-4 w-4" />
              {savingOrder ? 'Saving Order...' : 'Save Route Order'}
            </button>
          </div>
        </div>
      )}

      {/* Main Content */}
      {loading ? (
        <LoadingSpinner label="Loading your daily route..." />
      ) : error ? (
        <div className="rounded-2xl border border-red-200 bg-red-50 p-5 text-sm text-red-800">
          <p className="font-semibold">{error}</p>
          <button
            type="button"
            onClick={() => void fetchRoute(selectedDate)}
            className="mt-3 rounded-xl bg-red-600 px-4 py-2 text-xs font-semibold text-white hover:bg-red-700"
          >
            Retry
          </button>
        </div>
      ) : orderedStops.length === 0 ? (
        <EmptyState
          title="No customers in your daily route yet"
          description="Add your assigned customers in the order you visit them every day. Once saved, this sequence stays ready for every morning and evening shift."
          action={
            <button
              type="button"
              onClick={openAddModal}
              className="inline-flex items-center gap-1.5 rounded-xl bg-brand-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-brand-800"
            >
              <Plus className="h-4 w-4" />
              Add Customer to Route
            </button>
          }
        />
      ) : !selectedSession ? (
        <div className="rounded-2xl border border-dashed border-brand-300 bg-white p-8 text-center shadow-sm">
          <h2 className="text-lg font-bold text-slate-900">
            Choose Morning or Evening above to start entering deliveries
          </h2>
          <p className="mx-auto mt-1 max-w-lg text-sm text-slate-500">
            You have {orderedStops.length} customer(s) in your daily route for {selectedDate}. Tap{' '}
            <strong>MORNING</strong> or <strong>EVENING</strong> to open that session&apos;s delivery
            list.
          </p>
        </div>
      ) : visibleStops.length === 0 ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-600 shadow-sm">
          No customers match the selected filter ({statusFilter}).{' '}
          <button
            type="button"
            onClick={() => setStatusFilter('all')}
            className="font-semibold text-brand-700 hover:underline"
          >
            Show all customers
          </button>
        </div>
      ) : (
        <div className="space-y-3">
          {visibleStops.map((stop) => {
            const index = orderedStops.findIndex((item) => item.id === stop.id);
            const c = stop.customer;
            const sessionEnabled =
              selectedSession === 'morning' ? c.morning_enabled : c.evening_enabled;
            const currentSessionDelivery = stop.today_deliveries[selectedSession];
            const morningChip = formatSessionDeliveryLabel(
              'Morning',
              c.morning_enabled,
              stop.today_deliveries.morning
            );
            const eveningChip = formatSessionDeliveryLabel(
              'Evening',
              c.evening_enabled,
              stop.today_deliveries.evening
            );
            const isToggling = togglingCustomerId === c.id;
            const outstandingNum = Number(c.outstanding_balance);
            const isBeingDragged = draggedStopId === stop.id;
            const isDragTarget = dragOverStopId === stop.id && draggedStopId !== stop.id;

            const draftKey = getDraftKey(selectedDate, selectedSession, c.id);
            const draft = drafts[draftKey];
            const isSavingDelivery = Boolean(savingDeliveryKeys[draftKey]);
            const hasRegularQty = Boolean(
              c.regular_milk_quantity_litres && Number(c.regular_milk_quantity_litres) > 0
            );
            const regularLabel = hasRegularQty
              ? formatLitreDisplay(c.regular_milk_quantity_litres)
              : null;

            const sessionStatusBadge = currentSessionDelivery
              ? currentSessionDelivery.status === 'not_taken'
                ? {
                    label: 'Not Taken',
                    badgeStatus: 'not_taken',
                    detail: '0 L · ₹0.00',
                  }
                : {
                    label: 'Saved',
                    badgeStatus: 'delivered',
                    detail: `${formatLitreDisplay(currentSessionDelivery.quantity_litres)} · ₹${currentSessionDelivery.amount ?? '0.00'}`,
                  }
              : !sessionEnabled
              ? {
                  label: `${selectedSession === 'morning' ? 'Morning' : 'Evening'} Off`,
                  badgeStatus: 'inactive',
                  detail: 'Not scheduled for this session',
                }
              : draft
              ? {
                  label: 'Pending Save',
                  badgeStatus: 'pending',
                  detail: 'Tap Save to record entry',
                }
              : {
                  label: 'Not Entered',
                  badgeStatus: 'pending',
                  detail: 'Pending entry',
                };

            return (
              <div
                key={stop.id}
                draggable
                onDragStart={(e) => {
                  setDraggedStopId(stop.id);
                  e.dataTransfer.effectAllowed = 'move';
                  e.dataTransfer.setData('text/plain', stop.id);
                }}
                onDragOver={(e) => {
                  e.preventDefault();
                  e.dataTransfer.dropEffect = 'move';
                  if (dragOverStopId !== stop.id) {
                    setDragOverStopId(stop.id);
                  }
                }}
                onDragLeave={() => {
                  if (dragOverStopId === stop.id) setDragOverStopId(null);
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  handleDropOnStop(stop.id);
                }}
                onDragEnd={() => {
                  setDraggedStopId(null);
                  setDragOverStopId(null);
                }}
                className={`rounded-2xl border bg-white p-4 shadow-sm transition-all sm:p-5 ${
                  currentSessionDelivery
                    ? 'border-emerald-200 bg-emerald-50/20'
                    : isDragTarget
                    ? 'border-brand-500 ring-2 ring-brand-200'
                    : 'border-slate-200'
                } ${isBeingDragged ? 'opacity-50' : ''}`}
              >
                <div className="flex flex-col gap-4">
                  <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
                    {/* Left: Drag Handle + Sequence + Customer Details */}
                    <div className="flex items-start gap-3">
                      <div className="flex shrink-0 flex-col items-center gap-1.5 pt-0.5">
                        <span
                          title="Route stop order"
                          className={`flex h-10 w-10 items-center justify-center rounded-xl text-base font-bold ${
                            currentSessionDelivery || stop.is_completed
                              ? 'bg-emerald-600 text-white'
                              : 'bg-brand-700 text-white'
                          }`}
                        >
                          {index + 1}
                        </span>
                        <span
                          className="cursor-grab text-slate-400 hover:text-slate-600"
                          title="Drag to reorder"
                          aria-hidden="true"
                        >
                          <GripVertical className="h-4 w-4" />
                        </span>
                      </div>

                      <div className="min-w-0 flex-1 space-y-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <h2 className="text-base font-bold text-slate-900">{c.full_name}</h2>
                          <span className="rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-600">
                            {c.customer_code}
                          </span>
                          {c.milk_type && (
                            <span className="inline-flex items-center gap-1 rounded-md bg-brand-50 px-2 py-0.5 text-xs font-semibold text-brand-800">
                              <Milk className="h-3 w-3" />
                              {c.milk_type.name} · ₹{c.current_price_per_litre}/L
                            </span>
                          )}
                          {regularLabel ? (
                            <span className="inline-flex items-center rounded-md bg-emerald-50 px-2 py-0.5 text-xs font-bold text-emerald-800">
                              Regular: {regularLabel}
                            </span>
                          ) : (
                            <span className="inline-flex items-center rounded-md bg-amber-50 px-2 py-0.5 text-xs font-semibold text-amber-800">
                              Regular quantity not configured
                            </span>
                          )}
                          <StatusBadge
                            status={sessionStatusBadge.badgeStatus}
                            label={sessionStatusBadge.label}
                          />
                          {!c.is_active && <StatusBadge status="inactive" label="Inactive" />}
                          {c.is_active && !c.in_service_today && (
                            <StatusBadge status="not_taken" label="Not in service today" />
                          )}
                        </div>

                        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-600">
                          {c.whatsapp_number && (
                            <a
                              href={`tel:${c.whatsapp_number}`}
                              className="inline-flex items-center gap-1 font-semibold text-brand-700 hover:underline"
                            >
                              <Phone className="h-3.5 w-3.5" />
                              {c.whatsapp_number}
                            </a>
                          )}
                          <span className="inline-flex items-center gap-1">
                            <MapPin className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                            <span>
                              {c.address}
                              {c.area ? ` (${c.area})` : ''}
                            </span>
                          </span>
                        </div>

                        {/* Session delivery summary & billing info */}
                        <div className="flex flex-wrap items-center gap-2 pt-0.5">
                          <span
                            className={`inline-flex items-center rounded-lg border px-2 py-0.5 text-xs font-medium ${morningChip.tone}`}
                          >
                            {morningChip.text}
                          </span>
                          <span
                            className={`inline-flex items-center rounded-lg border px-2 py-0.5 text-xs font-medium ${eveningChip.tone}`}
                          >
                            {eveningChip.text}
                          </span>
                          <span
                            className={`inline-flex items-center rounded-lg border px-2 py-0.5 text-xs font-semibold ${
                              outstandingNum > 0
                                ? 'border-amber-200 bg-amber-50 text-amber-800'
                                : 'border-slate-200 bg-slate-50 text-slate-600'
                            }`}
                          >
                            Due: {formatINR(c.outstanding_balance)}
                          </span>
                          {stop.notes && (
                            <span className="rounded-lg bg-slate-100 px-2 py-0.5 text-xs italic text-slate-600">
                              Note: {stop.notes}
                            </span>
                          )}
                        </div>
                      </div>
                    </div>

                    {/* Top-right route controls (Move Up/Down, Mark Completed, Remove) */}
                    <div className="flex flex-wrap items-center justify-between gap-2 lg:justify-end">
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => moveStopByOffset(index, -1)}
                          disabled={index === 0 || savingOrder}
                          aria-label={`Move ${c.full_name} up`}
                          title="Move up"
                          className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-35"
                        >
                          <ArrowUp className="h-4 w-4" />
                        </button>
                        <button
                          type="button"
                          onClick={() => moveStopByOffset(index, 1)}
                          disabled={index === orderedStops.length - 1 || savingOrder}
                          aria-label={`Move ${c.full_name} down`}
                          title="Move down"
                          className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-35"
                        >
                          <ArrowDown className="h-4 w-4" />
                        </button>
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          onClick={() => void handleToggleCompletion(stop)}
                          disabled={isToggling}
                          className={`inline-flex min-h-[36px] items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition-colors disabled:opacity-50 ${
                            stop.is_completed
                              ? 'bg-emerald-600 text-white hover:bg-emerald-700'
                              : 'border border-brand-300 bg-brand-50 text-brand-800 hover:bg-brand-100'
                          }`}
                        >
                          {stop.is_completed ? (
                            <>
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              {isToggling ? 'Updating...' : 'Completed'}
                            </>
                          ) : (
                            <>
                              <Circle className="h-3.5 w-3.5" />
                              {isToggling ? 'Updating...' : 'Mark Completed'}
                            </>
                          )}
                        </button>

                        <button
                          type="button"
                          onClick={() =>
                            setPendingRemoveStop({ stop, displayPosition: index + 1 })
                          }
                          aria-label={`Remove ${c.full_name} from route`}
                          title="Remove from route"
                          className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-red-200 bg-white text-red-600 hover:bg-red-50"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </div>
                    </div>
                  </div>

                  {/* Fast Session Delivery Entry Controls (REGULAR / ADD / NOT TAKEN + SAVE) */}
                  <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3">
                    {currentSessionDelivery ? (
                      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                        <div className="flex flex-wrap items-center gap-2">
                          <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                          <span className="font-bold text-slate-900">
                            {selectedSession === 'morning' ? 'Morning' : 'Evening'} Entry{' '}
                            {currentSessionDelivery.status === 'not_taken' ? 'Not Taken' : 'Saved'}:
                          </span>
                          <span className="font-semibold text-brand-800">
                            {sessionStatusBadge.detail}
                          </span>
                          {currentSessionDelivery.entry_type && (
                            <span className="rounded-md bg-white px-2 py-0.5 text-[11px] font-bold uppercase text-slate-600 border border-slate-200">
                              {currentSessionDelivery.entry_type.replace('_', ' ')}
                            </span>
                          )}
                        </div>
                        <span className="text-xs text-slate-500">
                          Locked for {selectedDate} ({selectedSession})
                        </span>
                      </div>
                    ) : !c.is_active || !c.in_service_today || !sessionEnabled ? (
                      <div className="text-xs font-medium text-slate-500">
                        {!c.is_active
                          ? 'Customer account is inactive.'
                          : !c.in_service_today
                          ? `Customer is outside their service start/end date on ${selectedDate}.`
                          : `${selectedSession === 'morning' ? 'Morning' : 'Evening'} delivery is disabled in this customer's schedule.`}
                      </div>
                    ) : (
                      <div className="space-y-3">
                        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                          {/* Three Mutually Exclusive Options */}
                          <div
                            className="grid flex-1 grid-cols-3 gap-2"
                            role="radiogroup"
                            aria-label={`Delivery option for ${c.full_name}`}
                          >
                            <button
                              type="button"
                              role="radio"
                              aria-checked={draft?.mode === 'REGULAR'}
                              disabled={!hasRegularQty || isSavingDelivery}
                              onClick={() => selectDeliveryOption(c.id, 'REGULAR')}
                              className={`min-h-[44px] rounded-xl border-2 px-3 py-2 text-center text-xs font-bold transition-all disabled:cursor-not-allowed disabled:opacity-45 sm:text-sm ${
                                draft?.mode === 'REGULAR'
                                  ? 'border-brand-700 bg-brand-700 text-white shadow-sm'
                                  : 'border-slate-200 bg-white text-slate-800 hover:border-brand-400'
                              }`}
                            >
                              <div>REGULAR</div>
                              <div
                                className={`text-[11px] font-medium ${
                                  draft?.mode === 'REGULAR' ? 'text-brand-100' : 'text-slate-500'
                                }`}
                              >
                                {regularLabel || 'Not Set'}
                              </div>
                            </button>

                            <button
                              type="button"
                              role="radio"
                              aria-checked={draft?.mode === 'ADD'}
                              disabled={isSavingDelivery}
                              onClick={() => selectDeliveryOption(c.id, 'ADD')}
                              className={`min-h-[44px] rounded-xl border-2 px-3 py-2 text-center text-xs font-bold transition-all disabled:opacity-50 sm:text-sm ${
                                draft?.mode === 'ADD'
                                  ? 'border-brand-700 bg-brand-700 text-white shadow-sm'
                                  : 'border-slate-200 bg-white text-slate-800 hover:border-brand-400'
                              }`}
                            >
                              <div>ADD</div>
                              <div
                                className={`text-[11px] font-medium ${
                                  draft?.mode === 'ADD' ? 'text-brand-100' : 'text-slate-500'
                                }`}
                              >
                                Custom Qty
                              </div>
                            </button>

                            <button
                              type="button"
                              role="radio"
                              aria-checked={draft?.mode === 'NOT_TAKEN'}
                              disabled={isSavingDelivery}
                              onClick={() => selectDeliveryOption(c.id, 'NOT_TAKEN')}
                              className={`min-h-[44px] rounded-xl border-2 px-3 py-2 text-center text-xs font-bold transition-all disabled:opacity-50 sm:text-sm ${
                                draft?.mode === 'NOT_TAKEN'
                                  ? 'border-slate-800 bg-slate-800 text-white shadow-sm'
                                  : 'border-slate-200 bg-white text-slate-800 hover:border-slate-400'
                              }`}
                            >
                              <div>NOT TAKEN</div>
                              <div
                                className={`text-[11px] font-medium ${
                                  draft?.mode === 'NOT_TAKEN' ? 'text-slate-200' : 'text-slate-500'
                                }`}
                              >
                                0 L · ₹0
                              </div>
                            </button>
                          </div>

                          {/* Save Button */}
                          <button
                            type="button"
                            onClick={() => void handleSaveStopDelivery(stop)}
                            disabled={
                              !draft ||
                              isSavingDelivery ||
                              Boolean(draft.validationError) ||
                              (draft.mode === 'REGULAR' && !hasRegularQty) ||
                              (draft.mode === 'ADD' && parseAddLitres(draft.addLitres) === null)
                            }
                            aria-label={`Save delivery for ${c.full_name}`}
                            className="inline-flex min-h-[44px] min-w-[112px] items-center justify-center gap-1.5 rounded-xl bg-brand-700 px-5 py-2 text-sm font-bold text-white shadow-sm transition hover:bg-brand-800 disabled:cursor-not-allowed disabled:opacity-45"
                          >
                            <Save className="h-4 w-4" />
                            {isSavingDelivery ? 'Saving...' : 'SAVE'}
                          </button>
                        </div>

                        {!hasRegularQty && (
                          <p className="text-xs font-medium text-amber-800">
                            Regular milk quantity is not configured for {c.full_name}. Ask Admin to
                            configure it, or use ADD / NOT TAKEN.
                          </p>
                        )}

                        {draft?.mode === 'REGULAR' && regularLabel && (
                          <div className="rounded-lg bg-brand-50 px-3 py-2 text-xs font-semibold text-brand-900">
                            Regular – {regularLabel} will be saved for{' '}
                            {selectedSession === 'morning' ? 'Morning' : 'Evening'} ({selectedDate}).
                          </div>
                        )}

                        {draft?.mode === 'ADD' && (
                          <div className="space-y-2 rounded-xl border border-slate-200 bg-white p-3">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="text-xs font-semibold text-slate-700">
                                Quick Select or Enter Custom Quantity (this session only)
                              </span>
                              {parseAddLitres(draft.addLitres) !== null && (
                                <span className="rounded-md bg-brand-50 px-2 py-0.5 text-xs font-bold text-brand-800">
                                  Selected: {formatLitreDisplay(parseAddLitres(draft.addLitres))}
                                </span>
                              )}
                            </div>

                            <div className="flex flex-wrap gap-1.5">
                              {ADD_QUICK_OPTIONS.map((opt) => {
                                const isOptSelected = draft.addLitres.trim() === opt.litres;
                                return (
                                  <button
                                    key={opt.litres}
                                    type="button"
                                    onClick={() => updateAddQuantityText(c.id, opt.litres)}
                                    className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition-colors ${
                                      isOptSelected
                                        ? 'border-brand-700 bg-brand-700 text-white'
                                        : 'border-slate-200 bg-slate-50 text-slate-700 hover:border-brand-400 hover:bg-brand-50'
                                    }`}
                                  >
                                    {opt.label}
                                  </button>
                                );
                              })}
                            </div>

                            <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:gap-3">
                              <label
                                htmlFor={`custom-qty-${c.id}`}
                                className="text-xs font-semibold text-slate-700"
                              >
                                Enter Custom Quantity (Liters)
                              </label>
                              <div className="relative flex-1 sm:max-w-[180px]">
                                <input
                                  id={`custom-qty-${c.id}`}
                                  type="text"
                                  inputMode="decimal"
                                  value={draft.addLitres}
                                  onChange={(e) => updateAddQuantityText(c.id, e.target.value)}
                                  placeholder="e.g. 1.25"
                                  className="w-full rounded-lg border border-slate-300 px-3 py-1.5 pr-12 text-sm text-slate-900 focus:border-brand-600 focus:outline-none"
                                />
                                <span className="pointer-events-none absolute right-2.5 top-1.5 text-xs font-medium text-slate-500">
                                  L
                                </span>
                              </div>
                            </div>
                          </div>
                        )}

                        {draft?.mode === 'NOT_TAKEN' && (
                          <div className="rounded-lg bg-slate-200/70 px-3 py-2 text-xs font-semibold text-slate-800">
                            NOT TAKEN selected: 0 L recorded with zero charge for {selectedDate} (
                            {selectedSession}).
                          </div>
                        )}

                        {(draft?.validationError || draft?.saveError) && (
                          <p role="alert" className="text-xs font-semibold text-red-700">
                            {draft.validationError || draft.saveError}
                          </p>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Add Customer to Route Modal */}
      <Modal
        open={addModalOpen}
        onClose={() => setAddModalOpen(false)}
        title="Add Customer to Daily Route"
        subtitle="Select an assigned customer and choose exactly where to insert them in your route."
        maxWidthClass="max-w-xl"
      >
        <form onSubmit={(e) => void handleAddCustomer(e)} className="space-y-4">
          {/* Search Input */}
          <div>
            <label
              htmlFor="route-customer-search"
              className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-slate-600"
            >
              Search Assigned Customers
            </label>
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                id="route-customer-search"
                type="text"
                value={customerSearch}
                onChange={(e) => setCustomerSearch(e.target.value)}
                placeholder="Search by name, code, phone, or area..."
                className="w-full rounded-xl border border-slate-300 py-2.5 pl-9 pr-3 text-sm focus:border-brand-600 focus:outline-none"
              />
            </div>
          </div>

          {/* Assigned Customer Picker */}
          <div>
            <p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-slate-600">
              Select Customer
            </p>
            <div className="max-h-60 divide-y divide-slate-100 overflow-y-auto rounded-xl border border-slate-200">
              {loadingAvailable ? (
                <div className="p-6 text-center text-sm text-slate-500">
                  Loading assigned customers...
                </div>
              ) : filteredAvailableCustomers.length === 0 ? (
                <div className="p-6 text-center text-sm text-slate-500">
                  No matching assigned customers found.
                </div>
              ) : (
                filteredAvailableCustomers.map((c) => {
                  const isSelected = selectedCustomerId === c.id;
                  return (
                    <button
                      key={c.id}
                      type="button"
                      disabled={c.in_route}
                      onClick={() => setSelectedCustomerId(c.id)}
                      className={`flex w-full items-start justify-between gap-3 px-3.5 py-2.5 text-left transition-colors ${
                        c.in_route
                          ? 'cursor-not-allowed bg-slate-50 opacity-60'
                          : isSelected
                          ? 'bg-brand-50 ring-1 ring-inset ring-brand-500'
                          : 'hover:bg-slate-50'
                      }`}
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-sm font-semibold text-slate-900">
                            {c.full_name}
                          </span>
                          <span className="text-xs text-slate-500">({c.customer_code})</span>
                        </div>
                        <p className="mt-0.5 truncate text-xs text-slate-500">
                          {c.whatsapp_number} · {c.address}
                          {c.area ? ` (${c.area})` : ''}
                        </p>
                      </div>
                      <div className="shrink-0 text-right">
                        {c.in_route ? (
                          <span className="inline-flex rounded-full bg-slate-200 px-2 py-0.5 text-[11px] font-semibold text-slate-700">
                            In Route #{c.route_position}
                          </span>
                        ) : isSelected ? (
                          <span className="inline-flex rounded-full bg-brand-700 px-2.5 py-0.5 text-[11px] font-semibold text-white">
                            Selected
                          </span>
                        ) : (
                          <span className="text-xs font-medium text-brand-700">Select</span>
                        )}
                      </div>
                    </button>
                  );
                })
              )}
            </div>
          </div>

          {/* Insert Position Dropdown */}
          <div>
            <label
              htmlFor="route-insert-position"
              className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-slate-600"
            >
              Insert Position
            </label>
            <select
              id="route-insert-position"
              value={insertPosition}
              onChange={(e) => setInsertPosition(Number(e.target.value))}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm font-medium text-slate-900 focus:border-brand-600 focus:outline-none"
            >
              {positionOptions.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
            <p className="mt-1 text-xs text-slate-500">
              Sequence numbers for following customers update automatically.
            </p>
          </div>

          {/* Optional Stop Note */}
          <div>
            <label
              htmlFor="route-stop-notes"
              className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-slate-600"
            >
              Route Note (Optional)
            </label>
            <input
              id="route-stop-notes"
              type="text"
              maxLength={255}
              value={stopNotes}
              onChange={(e) => setStopNotes(e.target.value)}
              placeholder="e.g., Gate delivery before 6:30 AM"
              className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-brand-600 focus:outline-none"
            />
          </div>

          <div className="flex justify-end gap-2.5 border-t border-slate-200 pt-4">
            <button
              type="button"
              onClick={() => setAddModalOpen(false)}
              disabled={addingCustomer}
              className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={addingCustomer || !selectedCustomerId}
              className="inline-flex items-center gap-1.5 rounded-xl bg-brand-700 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-800 disabled:opacity-50"
            >
              <Plus className="h-4 w-4" />
              {addingCustomer ? 'Adding...' : 'Add to Route'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Safe Remove Confirmation Dialog */}
      <ConfirmDialog
        open={Boolean(pendingRemoveStop)}
        onClose={() => setPendingRemoveStop(null)}
        onConfirm={() => void handleConfirmRemove()}
        title="Remove Customer from Daily Route"
        message={
          pendingRemoveStop
            ? `Remove "${pendingRemoveStop.stop.customer.full_name}" (#${pendingRemoveStop.displayPosition}) from your daily route? Only this route stop is removed — the customer record, milk entries, bills, and payment history remain completely intact.`
            : ''
        }
        confirmLabel="Remove from Route"
        danger
        loading={removingStop}
      />
    </div>
  );
};
