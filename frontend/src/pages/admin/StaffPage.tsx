import React, { useCallback, useEffect, useState } from 'react';
import { Copy, Edit3, KeyRound, Plus, UserPlus } from 'lucide-react';
import { DataTable, Column } from '../../components/DataTable';
import { EmptyState } from '../../components/EmptyState';
import { LoadingSpinner } from '../../components/LoadingSpinner';
import { Modal } from '../../components/Modal';
import { StatusBadge } from '../../components/StatusBadge';
import { useToast } from '../../context/ToastContext';
import { api, extractApiError } from '../../services/api';
import { Customer, StaffMember } from '../../types';
import { formatLitres, todayIST } from '../../utils/format';

export const StaffPage: React.FC = () => {
  const { showToast } = useToast();
  const [staffList, setStaffList] = useState<StaffMember[]>([]);
  const [allCustomers, setAllCustomers] = useState<Customer[]>([]);
  const [loading, setLoading] = useState(true);

  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<StaffMember | null>(null);
  const [assignTarget, setAssignTarget] = useState<StaffMember | null>(null);
  const [selectedCustomerIds, setSelectedCustomerIds] = useState<string[]>([]);
  const [tempCreds, setTempCreds] = useState<{
    username: string;
    password: string;
  } | null>(null);

  const [form, setForm] = useState({
    full_name: '',
    username: '',
    email: '',
    phone: '',
    address: '',
    assigned_area: '',
    joining_date: todayIST(),
    can_record_payments: false,
    is_active: true,
  });

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [stResp, cuResp] = await Promise.all([
        api.get('/staff?per_page=100'),
        api.get('/customers?per_page=100&status=active'),
      ]);
      setStaffList(stResp.data?.data ?? []);
      setAllCustomers(cuResp.data?.data ?? []);
    } catch (err) {
      showToast(extractApiError(err, 'Failed to load staff.'), 'error');
    } finally {
      setLoading(false);
    }
  }, [showToast]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const openCreate = () => {
    setEditing(null);
    setForm({
      full_name: '',
      username: '',
      email: '',
      phone: '',
      address: '',
      assigned_area: '',
      joining_date: todayIST(),
      can_record_payments: false,
      is_active: true,
    });
    setFormOpen(true);
  };

  const openEdit = (s: StaffMember) => {
    setEditing(s);
    setForm({
      full_name: s.full_name,
      username: s.username,
      email: s.email || '',
      phone: s.phone,
      address: s.address || '',
      assigned_area: s.assigned_area || '',
      joining_date: s.joining_date,
      can_record_payments: s.can_record_payments,
      is_active: s.is_active,
    });
    setFormOpen(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      if (editing) {
        await api.patch(`/staff/${editing.id}`, {
          full_name: form.full_name,
          email: form.email.trim() || null,
          phone: form.phone,
          address: form.address || null,
          assigned_area: form.assigned_area || null,
          joining_date: form.joining_date,
          can_record_payments: form.can_record_payments,
          is_active: form.is_active,
        });
        showToast('Staff member updated.');
        setFormOpen(false);
      } else {
        const resp = await api.post('/staff', {
          full_name: form.full_name,
          username: form.username,
          email: form.email.trim() || null,
          phone: form.phone,
          address: form.address || null,
          assigned_area: form.assigned_area || null,
          joining_date: form.joining_date,
          can_record_payments: form.can_record_payments,
          is_active: form.is_active,
        });
        const data = resp.data?.data;
        setFormOpen(false);
        setTempCreds({
          username: data.staff.username,
          password: data.temporary_password,
        });
        showToast('Staff member created.');
      }
      loadData();
    } catch (err) {
      showToast(extractApiError(err, 'Failed to save staff.'), 'error');
    }
  };

  const openAssignModal = (s: StaffMember) => {
    setAssignTarget(s);
    const currentIds = allCustomers
      .filter((c) => c.assigned_staff?.id === s.id)
      .map((c) => c.id);
    setSelectedCustomerIds(currentIds);
  };

  const handleAssignSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!assignTarget || selectedCustomerIds.length === 0) {
      showToast('Select at least one customer.', 'error');
      return;
    }
    try {
      await api.post('/assignments', {
        staff_id: assignTarget.id,
        customer_ids: selectedCustomerIds,
      });
      showToast('Customer assignments updated.');
      setAssignTarget(null);
      loadData();
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const handleResetPassword = async (s: StaffMember) => {
    try {
      const resp = await api.post(`/staff/${s.id}/reset-password`, {
        require_change_on_login: true,
      });
      setTempCreds({
        username: s.username,
        password: resp.data?.data?.temporary_password,
      });
    } catch (err) {
      showToast(extractApiError(err), 'error');
    }
  };

  const columns: Column<StaffMember>[] = [
    {
      key: 'name',
      header: 'Staff Member',
      render: (s) => (
        <div>
          <div className="font-semibold text-slate-900">{s.full_name}</div>
          <div className="text-xs text-slate-500">
            @{s.username} • {s.phone}
          </div>
        </div>
      ),
    },
    {
      key: 'area',
      header: 'Area',
      render: (s) => s.assigned_area || '-',
    },
    {
      key: 'stats',
      header: "Today's Completion",
      render: (s) =>
        s.today_stats ? (
          <div>
            <div className="font-semibold text-slate-900">
              {s.today_stats.completion_percentage}% ({s.today_stats.assigned_customers} customers)
            </div>
            <div className="text-xs text-slate-500">
              {formatLitres(s.today_stats.total_litres)} • {s.today_stats.pending_entries} pending
            </div>
          </div>
        ) : (
          '-'
        ),
    },
    {
      key: 'status',
      header: 'Status',
      render: (s) => (
        <div className="flex flex-col gap-1">
          <StatusBadge status={s.is_active ? 'active' : 'inactive'} />
          {s.can_record_payments && (
            <span className="text-[10px] font-semibold text-brand-700">
              Payment Entry Allowed
            </span>
          )}
        </div>
      ),
    },
    {
      key: 'actions',
      header: 'Actions',
      align: 'right',
      render: (s) => (
        <div className="flex justify-end gap-1">
          <button
            type="button"
            onClick={() => openAssignModal(s)}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-brand-700"
            title="Assign customers"
          >
            <UserPlus className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => openEdit(s)}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900"
            title="Edit staff"
          >
            <Edit3 className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => handleResetPassword(s)}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-amber-700"
            title="Reset password"
          >
            <KeyRound className="h-4 w-4" />
          </button>
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Delivery Staff</h1>
          <p className="text-sm text-slate-500">
            Manage delivery personnel, route areas, customer assignments, and permissions.
          </p>
        </div>
        <button
          type="button"
          onClick={openCreate}
          className="inline-flex items-center gap-2 rounded-xl bg-brand-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-brand-800"
        >
          <Plus className="h-4 w-4" /> Add Staff
        </button>
      </div>

      {loading ? (
        <LoadingSpinner label="Loading staff..." />
      ) : staffList.length === 0 ? (
        <EmptyState
          title="No delivery staff added yet"
          description="Create staff accounts and assign customers so they can enter morning and evening milk deliveries."
          action={
            <button
              type="button"
              onClick={openCreate}
              className="rounded-xl bg-brand-700 px-4 py-2 text-sm font-semibold text-white"
            >
              Add Staff
            </button>
          }
        />
      ) : (
        <DataTable columns={columns} rows={staffList} rowKey={(s) => s.id} />
      )}

      {/* Create / Edit Modal */}
      <Modal
        open={formOpen}
        onClose={() => setFormOpen(false)}
        title={editing ? 'Edit Staff Member' : 'Add Delivery Staff'}
      >
        <form onSubmit={handleSave} className="space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700">Full Name *</label>
            <input
              required
              value={form.full_name}
              onChange={(e) => setForm({ ...form, full_name: e.target.value })}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          {!editing && (
            <div>
              <label className="block text-xs font-semibold text-slate-700">Username *</label>
              <input
                required
                value={form.username}
                onChange={(e) => setForm({ ...form, username: e.target.value })}
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700">Phone *</label>
              <input
                required
                value={form.phone}
                onChange={(e) => setForm({ ...form, phone: e.target.value })}
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">Joining Date *</label>
              <input
                required
                type="date"
                value={form.joining_date}
                onChange={(e) => setForm({ ...form, joining_date: e.target.value })}
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              Email Address (Optional — enables Email &amp; Google login)
            </label>
            <input
              type="email"
              value={form.email}
              onChange={(e) => setForm({ ...form, email: e.target.value })}
              placeholder="staff@example.com"
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">Assigned Area</label>
            <input
              value={form.assigned_area}
              onChange={(e) => setForm({ ...form, assigned_area: e.target.value })}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">Address</label>
            <input
              value={form.address}
              onChange={(e) => setForm({ ...form, address: e.target.value })}
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div className="flex flex-wrap gap-5 pt-1">
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={form.can_record_payments}
                onChange={(e) =>
                  setForm({ ...form, can_record_payments: e.target.checked })
                }
              />
              Allow recording customer payments
            </label>
            {editing && (
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={form.is_active}
                  onChange={(e) => setForm({ ...form, is_active: e.target.checked })}
                />
                Active Account
              </label>
            )}
          </div>
          <div className="flex justify-end gap-2 pt-3">
            <button
              type="button"
              onClick={() => setFormOpen(false)}
              className="rounded-xl border border-slate-300 px-4 py-2 text-sm font-medium"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-brand-700 px-5 py-2 text-sm font-semibold text-white"
            >
              {editing ? 'Save Changes' : 'Create Staff'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Assign Customers Modal */}
      <Modal
        open={Boolean(assignTarget)}
        onClose={() => setAssignTarget(null)}
        title={`Assign Customers to ${assignTarget?.full_name || ''}`}
      >
        <form onSubmit={handleAssignSubmit} className="space-y-4">
          <div className="max-h-72 overflow-y-auto divide-y divide-slate-100 rounded-xl border border-slate-200 p-2">
            {allCustomers.map((c) => {
              const checked = selectedCustomerIds.includes(c.id);
              return (
                <label
                  key={c.id}
                  className="flex cursor-pointer items-center justify-between gap-3 rounded-lg p-2 hover:bg-slate-50"
                >
                  <div className="flex items-center gap-2.5">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={(e) => {
                        if (e.target.checked) {
                          setSelectedCustomerIds([...selectedCustomerIds, c.id]);
                        } else {
                          setSelectedCustomerIds(
                            selectedCustomerIds.filter((id) => id !== c.id)
                          );
                        }
                      }}
                    />
                    <div>
                      <div className="text-sm font-semibold text-slate-900">
                        {c.full_name}
                      </div>
                      <div className="text-xs text-slate-500">
                        {c.area || c.address}
                      </div>
                    </div>
                  </div>
                  <span className="text-xs text-slate-500">
                    {c.assigned_staff?.full_name || 'Unassigned'}
                  </span>
                </label>
              );
            })}
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setAssignTarget(null)}
              className="rounded-xl border border-slate-300 px-4 py-2 text-sm font-medium"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-brand-700 px-5 py-2 text-sm font-semibold text-white"
            >
              Save Assignments ({selectedCustomerIds.length})
            </button>
          </div>
        </form>
      </Modal>

      {/* Temporary Password Modal */}
      <Modal
        open={Boolean(tempCreds)}
        onClose={() => setTempCreds(null)}
        title="Temporary Staff Credentials"
        maxWidthClass="max-w-md"
      >
        {tempCreds && (
          <div className="space-y-4">
            <div className="rounded-xl border border-brand-200 bg-brand-50 p-4 text-sm space-y-2">
              <div>
                Username: <strong>{tempCreds.username}</strong>
              </div>
              <div className="flex items-center justify-between">
                <span>
                  Temp Password:{' '}
                  <code className="rounded bg-white px-2 py-0.5 font-mono font-bold">
                    {tempCreds.password}
                  </code>
                </span>
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard?.writeText(tempCreds.password);
                    showToast('Password copied.');
                  }}
                  className="inline-flex items-center gap-1 rounded-lg border border-brand-300 bg-white px-2 py-1 text-xs"
                >
                  <Copy className="h-3.5 w-3.5" /> Copy
                </button>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setTempCreds(null)}
              className="w-full rounded-xl bg-brand-700 py-2 text-sm font-semibold text-white"
            >
              Done
            </button>
          </div>
        )}
      </Modal>
    </div>
  );
};
