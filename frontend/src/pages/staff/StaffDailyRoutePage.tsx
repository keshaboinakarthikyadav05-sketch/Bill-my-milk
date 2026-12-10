import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertCircle,
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  Circle,
  GripVertical,
  MapPin,
  Milk,
  Phone,
  Play,
  Plus,
  RotateCcw,
  Route as RouteIcon,
  Save,
  Search,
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
  StaffDailyRouteStop,
  StaffDailyRouteStopDelivery,
} from '../../types';
import { formatINR, todayIST } from '../../utils/format';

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
      text: `${sessionName}: Not Taken`,
      tone: 'bg-slate-100 text-slate-700 border-slate-200',
    };
  }
  const litres = Number(rec.quantity_litres);
  const formatted = Number.isNaN(litres) ? `${rec.quantity_ml} ml` : `${Number(litres.toFixed(2))} L`;
  return {
    text: `${sessionName}: ${formatted}`,
    tone: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  };
}

export const StaffDailyRoutePage: React.FC = () => {
  const { showToast } = useToast();

  const [selectedDate, setSelectedDate] = useState<string>(todayIST());
  const [routeData, setRouteData] = useState<StaffDailyRouteResponse | null>(null);
  const [orderedStops, setOrderedStops] = useState<StaffDailyRouteStop[]>([]);
  const [hasOrderChanges, setHasOrderChanges] = useState(false);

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

  const summary = routeData?.summary ?? {
    total_stops: orderedStops.length,
    completed_stops: 0,
    pending_stops: orderedStops.length,
    completion_percentage: 0,
  };
  const runStatus = routeData?.run.status ?? 'not_started';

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
              Maintain your fixed customer delivery & collection sequence. Your saved order repeats
              automatically every working day while completions reset for each date.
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

        {/* Progress Bar */}
        <div className="mt-5 rounded-xl bg-slate-50 p-3.5 sm:p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <div className="flex flex-wrap items-center gap-3">
              <span className="font-semibold text-slate-900">
                {summary.completed_stops} of {summary.total_stops} stops completed
              </span>
              <span className="text-xs font-medium text-slate-500">
                ({summary.pending_stops} pending for {selectedDate})
              </span>
            </div>
            <span className="font-bold text-brand-700">{summary.completion_percentage}%</span>
          </div>
          <div className="mt-2.5 h-2.5 w-full overflow-hidden rounded-full bg-slate-200">
            <div
              className="h-full rounded-full bg-brand-600 transition-all duration-300"
              style={{ width: `${Math.min(100, Math.max(0, summary.completion_percentage))}%` }}
            />
          </div>
        </div>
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
      ) : (
        <div className="space-y-3">
          {orderedStops.map((stop, index) => {
            const c = stop.customer;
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
                  stop.is_completed
                    ? 'border-emerald-200 bg-emerald-50/30'
                    : isDragTarget
                    ? 'border-brand-500 ring-2 ring-brand-200'
                    : 'border-slate-200'
                } ${isBeingDragged ? 'opacity-50' : ''}`}
              >
                <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
                  {/* Left: Drag Handle + Sequence + Customer Details */}
                  <div className="flex items-start gap-3">
                    <div className="flex shrink-0 flex-col items-center gap-1.5 pt-0.5">
                      <span
                        title="Route stop order"
                        className={`flex h-10 w-10 items-center justify-center rounded-xl text-base font-bold ${
                          stop.is_completed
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

                      {/* Today's milk & billing info */}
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

                  {/* Right / Bottom: One-handed Controls */}
                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 lg:justify-end lg:border-t-0 lg:pt-0">
                    {/* Move Up / Move Down */}
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => moveStopByOffset(index, -1)}
                        disabled={index === 0 || savingOrder}
                        aria-label={`Move ${c.full_name} up`}
                        title="Move up"
                        className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-35"
                      >
                        <ArrowUp className="h-4 w-4" />
                      </button>
                      <button
                        type="button"
                        onClick={() => moveStopByOffset(index, 1)}
                        disabled={index === orderedStops.length - 1 || savingOrder}
                        aria-label={`Move ${c.full_name} down`}
                        title="Move down"
                        className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-35"
                      >
                        <ArrowDown className="h-4 w-4" />
                      </button>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <Link
                        to="/staff/entry"
                        className="inline-flex min-h-[40px] items-center rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                      >
                        Enter Milk
                      </Link>

                      <button
                        type="button"
                        onClick={() => void handleToggleCompletion(stop)}
                        disabled={isToggling}
                        className={`inline-flex min-h-[40px] items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-semibold transition-colors disabled:opacity-50 ${
                          stop.is_completed
                            ? 'bg-emerald-600 text-white hover:bg-emerald-700'
                            : 'border border-brand-300 bg-brand-50 text-brand-800 hover:bg-brand-100'
                        }`}
                      >
                        {stop.is_completed ? (
                          <>
                            <CheckCircle2 className="h-4 w-4" />
                            {isToggling ? 'Updating...' : 'Completed'}
                          </>
                        ) : (
                          <>
                            <Circle className="h-4 w-4" />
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
                        className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-red-200 bg-white text-red-600 hover:bg-red-50"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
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
