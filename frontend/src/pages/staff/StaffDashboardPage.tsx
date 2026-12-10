import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, ClipboardCheck, Clock, Milk, Users } from 'lucide-react';
import { LoadingSpinner } from '../../components/LoadingSpinner';
import { useToast } from '../../context/ToastContext';
import { api, extractApiError, isRequestCanceled } from '../../services/api';
import { StaffDailyStats } from '../../types';
import { formatLitres, todayIST } from '../../utils/format';

export const StaffDashboardPage: React.FC = () => {
  const { showToast } = useToast();
  const [stats, setStats] = useState<StaffDailyStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [date, setDate] = useState(todayIST());

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    api
      .get(`/staff-portal/dashboard?date=${date}`, { signal: controller.signal })
      .then((resp) => {
        if (!controller.signal.aborted) setStats(resp.data?.data ?? null);
      })
      .catch((err) => {
        if (!isRequestCanceled(err)) showToast(extractApiError(err), 'error');
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => {
      controller.abort();
    };
  }, [date, showToast]);

  if (loading) return <LoadingSpinner label="Loading route summary..." />;
  if (!stats) return null;

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">
            Hello, {stats.full_name}
          </h1>
          <p className="text-sm text-slate-500">
            Area: {stats.assigned_area || 'All Assigned Routes'} • {stats.date}
          </p>
        </div>
        <input
          type="date"
          value={date}
          onChange={(e) => setDate(e.target.value)}
          className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm"
        />
      </div>

      {/* Completion Banner */}
      <div className="rounded-2xl bg-brand-800 p-5 text-white shadow-sm">
        <div className="flex items-center justify-between">
          <div>
            <div className="text-xs font-semibold uppercase tracking-wider text-brand-200">
              Daily Route Progress
            </div>
            <div className="mt-1 text-3xl font-extrabold">
              {stats.completion_percentage}% Complete
            </div>
            <div className="mt-1 text-xs text-brand-100">
              {stats.pending_entries} pending entries remaining today
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <Link
              to="/staff/route"
              className="rounded-xl border border-white/30 bg-white/15 px-4 py-2.5 text-sm font-bold text-white shadow-sm hover:bg-white/25"
            >
              My Daily Route →
            </Link>
            <Link
              to="/staff/entry"
              className="rounded-xl bg-white px-4 py-2.5 text-sm font-bold text-brand-900 shadow-sm hover:bg-brand-50"
            >
              Enter Milk →
            </Link>
          </div>
        </div>
        <div className="mt-4 h-2.5 w-full overflow-hidden rounded-full bg-brand-950/60">
          <div
            className="h-full rounded-full bg-brand-300 transition-all"
            style={{ width: `${Math.min(100, stats.completion_percentage)}%` }}
          />
        </div>
      </div>

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>Assigned</span>
            <Users className="h-4 w-4 text-brand-700" />
          </div>
          <div className="mt-2 text-2xl font-bold">{stats.assigned_customers}</div>
          <div className="text-xs text-slate-500">Active customers</div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>Morning</span>
            <CheckCircle2 className="h-4 w-4 text-brand-700" />
          </div>
          <div className="mt-2 text-2xl font-bold">
            {stats.morning_completed}/{stats.morning_expected}
          </div>
          <div className="text-xs text-slate-500">Completed</div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>Evening</span>
            <ClipboardCheck className="h-4 w-4 text-brand-700" />
          </div>
          <div className="mt-2 text-2xl font-bold">
            {stats.evening_completed}/{stats.evening_expected}
          </div>
          <div className="text-xs text-slate-500">Completed</div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>Supplied</span>
            <Milk className="h-4 w-4 text-brand-700" />
          </div>
          <div className="mt-2 text-2xl font-bold">{formatLitres(stats.total_litres)}</div>
          <div className="flex items-center gap-1 text-xs text-amber-700">
            <Clock className="h-3 w-3" /> {stats.pending_entries} pending
          </div>
        </div>
      </div>
    </div>
  );
};
