import React, { Suspense, useState } from 'react';
import { NavLink, Outlet, useNavigate } from 'react-router-dom';
import { PageSkeleton } from '../components/PageSkeleton';
import {
  BarChart3,
  CheckSquare,
  ClipboardList,
  FileSpreadsheet,
  FileText,
  IndianRupee,
  KeyRound,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageSquare,
  Milk,
  Route,
  Settings,
  ShieldCheck,
  Truck,
  Users,
  UserCheck,
  X,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { UserRole } from '../types';

interface NavItem {
  to: string;
  label: string;
  mobileLabel?: string;
  icon: React.ComponentType<{ className?: string }>;
  end?: boolean;
}

const NAV_BY_ROLE: Record<UserRole, NavItem[]> = {
  manager: [
    { to: '/manager', label: 'Manager Portal', icon: ShieldCheck, end: true },
  ],
  admin: [
    { to: '/admin', label: 'Dashboard', icon: LayoutDashboard, end: true },
    { to: '/admin/customers', label: 'Customers', icon: Users },
    { to: '/admin/staff', label: 'Delivery Staff', icon: UserCheck },
    { to: '/admin/deliveries', label: 'Deliveries & Audit', icon: ClipboardList },
    { to: '/admin/billing', label: 'Billing & Invoices', icon: FileText },
    { to: '/admin/payments', label: 'Payments', icon: IndianRupee },
    { to: '/admin/reports', label: 'Excel Reports', icon: FileSpreadsheet },
    { to: '/admin/whatsapp', label: 'WhatsApp', icon: MessageSquare },
    { to: '/admin/settings', label: 'Settings & Logs', icon: Settings },
  ],
  staff: [
    { to: '/staff', label: 'Today', icon: LayoutDashboard, end: true },
    { to: '/staff/route', label: 'My Daily Route', mobileLabel: 'My Route', icon: Route },
    { to: '/staff/entry', label: 'Quick Entry', icon: CheckSquare },
    { to: '/staff/customers', label: 'My Customers', icon: Users },
    { to: '/staff/history', label: 'History', icon: Truck },
  ],
  customer: [
    { to: '/customer', label: 'Overview', icon: LayoutDashboard, end: true },
    { to: '/customer/consumption', label: 'Milk Log', icon: BarChart3 },
    { to: '/customer/bills', label: 'Invoices', icon: FileText },
    { to: '/customer/payments', label: 'Payments', icon: IndianRupee },
  ],
};

export const DashboardLayout: React.FC = () => {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [mobileOpen, setMobileOpen] = useState(false);

  if (!user) return null;
  const navItems = NAV_BY_ROLE[user.role] || [];

  const handleLogout = async () => {
    const isManager = user.role === 'manager';
    await logout();
    navigate(isManager ? '/manager/login' : '/login');
  };

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900">
      {/* Desktop Sidebar */}
      <aside className="hidden w-64 shrink-0 flex-col border-r border-slate-200 bg-white lg:flex">
        <div className="flex items-center gap-3 border-b border-slate-100 px-5 py-4">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-700 text-white shadow-sm">
            <Milk className="h-5 w-5" />
          </div>
          <div>
            <div className="text-base font-bold text-slate-900">Bill My Milk</div>
            <div className="text-[11px] font-medium text-brand-700 uppercase tracking-wide">
              {user.role} Portal
            </div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 px-3 py-4" aria-label="Main navigation">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  `flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-medium transition-colors ${
                    isActive
                      ? 'bg-brand-50 text-brand-800 font-semibold'
                      : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                  }`
                }
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span>{item.label}</span>
              </NavLink>
            );
          })}
        </nav>

        <div className="border-t border-slate-100 p-4">
          <div className="mb-3 rounded-xl bg-slate-50 px-3 py-2.5">
            <div className="truncate text-sm font-semibold text-slate-900">
              {user.display_name}
            </div>
            <div className="truncate text-xs text-slate-500">@{user.username}</div>
          </div>
          <div className="flex flex-col gap-1.5">
            <NavLink
              to="/change-password"
              className="flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-medium text-slate-600 hover:bg-slate-100"
            >
              <KeyRound className="h-3.5 w-3.5" /> Change Password
            </NavLink>
            <button
              type="button"
              onClick={handleLogout}
              className="flex items-center gap-2 rounded-lg px-3 py-2 text-left text-xs font-medium text-red-600 hover:bg-red-50"
            >
              <LogOut className="h-3.5 w-3.5" /> Sign Out
            </button>
          </div>
        </div>
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-900/50"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative flex w-72 max-w-[85vw] flex-col bg-white shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
              <div className="flex items-center gap-2.5">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-brand-700 text-white">
                  <Milk className="h-5 w-5" />
                </div>
                <span className="font-bold text-slate-900">Bill My Milk</span>
              </div>
              <button
                type="button"
                onClick={() => setMobileOpen(false)}
                className="rounded-lg p-1 text-slate-500 hover:bg-slate-100"
                aria-label="Close navigation menu"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4">
              {navItems.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.end}
                    onClick={() => setMobileOpen(false)}
                    className={({ isActive }) =>
                      `flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-medium ${
                        isActive
                          ? 'bg-brand-50 text-brand-800 font-semibold'
                          : 'text-slate-600 hover:bg-slate-100'
                      }`
                    }
                  >
                    <Icon className="h-4 w-4" />
                    <span>{item.label}</span>
                  </NavLink>
                );
              })}
            </nav>
            <div className="border-t border-slate-100 p-4 space-y-1">
              <NavLink
                to="/change-password"
                onClick={() => setMobileOpen(false)}
                className="flex items-center gap-2 rounded-lg px-3 py-2 text-sm text-slate-600 hover:bg-slate-100"
              >
                <KeyRound className="h-4 w-4" /> Change Password
              </NavLink>
              <button
                type="button"
                onClick={handleLogout}
                className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-sm text-red-600 hover:bg-red-50"
              >
                <LogOut className="h-4 w-4" /> Sign Out
              </button>
            </div>
          </aside>
        </div>
      )}

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-200 bg-white/95 px-4 py-3 backdrop-blur lg:hidden">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="rounded-lg p-1.5 text-slate-600 hover:bg-slate-100"
              aria-label="Open menu"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div>
              <div className="text-sm font-bold text-slate-900">Bill My Milk</div>
              <div className="text-[11px] font-medium text-brand-700 capitalize">
                {user.display_name} ({user.role})
              </div>
            </div>
          </div>
          <button
            type="button"
            onClick={handleLogout}
            className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-600"
          >
            Sign Out
          </button>
        </header>

        <main
          className={`flex-1 p-4 sm:p-6 lg:p-8 ${
            user.role === 'staff' ? 'pb-24 lg:pb-8' : ''
          }`}
        >
          <div className="mx-auto max-w-7xl">
            <Suspense fallback={<PageSkeleton />}>
              <Outlet />
            </Suspense>
          </div>
        </main>

        <footer
          className={`border-t border-slate-200 bg-white px-6 py-3 text-center text-xs text-slate-500 ${
            user.role === 'staff' ? 'mb-16 lg:mb-0' : ''
          }`}
        >
          &copy; {new Date().getFullYear()} Bill My Milk &bull; Smart Milk Billing &amp; Delivery
          Management
        </footer>

        {/* Bottom quick-tap mobile nav specifically for outdoor delivery staff */}
        {user.role === 'staff' && (
          <nav
            aria-label="Staff mobile navigation"
            className="fixed bottom-0 left-0 right-0 z-30 grid grid-cols-5 border-t border-slate-200 bg-white lg:hidden"
          >
            {navItems.map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) =>
                    `flex flex-col items-center justify-center gap-1 py-2.5 text-[11px] font-medium ${
                      isActive ? 'text-brand-700 font-semibold' : 'text-slate-500'
                    }`
                  }
                >
                  <Icon className="h-5 w-5" />
                  <span>{item.mobileLabel || item.label}</span>
                </NavLink>
              );
            })}
          </nav>
        )}
      </div>
    </div>
  );
};
