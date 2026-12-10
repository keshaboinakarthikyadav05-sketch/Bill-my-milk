import React, { lazy, Suspense } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { LoadingSpinner } from './components/LoadingSpinner';
import { PageSkeleton } from './components/PageSkeleton';
import { AuthProvider, useAuth } from './context/AuthContext';
import { ToastProvider } from './context/ToastContext';
import { DashboardLayout } from './layouts/DashboardLayout';
import { getRoleHomePath, ProtectedRoute } from './routes/ProtectedRoute';

// Route-level lazy loading keeps initial login payload minimal and isolates Recharts/admin bundles
const LoginPage = lazy(() =>
  import('./pages/auth/LoginPage').then((m) => ({ default: m.LoginPage }))
);
const ManagerLoginPage = lazy(() =>
  import('./pages/auth/ManagerLoginPage').then((m) => ({ default: m.ManagerLoginPage }))
);
const ChangePasswordPage = lazy(() =>
  import('./pages/auth/ChangePasswordPage').then((m) => ({ default: m.ChangePasswordPage }))
);

const ManagerDashboardPage = lazy(() =>
  import('./pages/manager/ManagerDashboardPage').then((m) => ({
    default: m.ManagerDashboardPage,
  }))
);

const AdminDashboardPage = lazy(() =>
  import('./pages/admin/AdminDashboardPage').then((m) => ({ default: m.AdminDashboardPage }))
);
const AdminCustomerHistoryPage = lazy(() =>
  import('./pages/admin/AdminCustomerHistoryPage').then((m) => ({
    default: m.AdminCustomerHistoryPage,
  }))
);
const BillingPage = lazy(() =>
  import('./pages/admin/BillingPage').then((m) => ({ default: m.BillingPage }))
);
const CustomersPage = lazy(() =>
  import('./pages/admin/CustomersPage').then((m) => ({ default: m.CustomersPage }))
);
const DeliveriesPage = lazy(() =>
  import('./pages/admin/DeliveriesPage').then((m) => ({ default: m.DeliveriesPage }))
);
const PaymentsPage = lazy(() =>
  import('./pages/admin/PaymentsPage').then((m) => ({ default: m.PaymentsPage }))
);
const ReportsPage = lazy(() =>
  import('./pages/admin/ReportsPage').then((m) => ({ default: m.ReportsPage }))
);
const SettingsPage = lazy(() =>
  import('./pages/admin/SettingsPage').then((m) => ({ default: m.SettingsPage }))
);
const StaffPage = lazy(() =>
  import('./pages/admin/StaffPage').then((m) => ({ default: m.StaffPage }))
);
const WhatsAppPage = lazy(() =>
  import('./pages/admin/WhatsAppPage').then((m) => ({ default: m.WhatsAppPage }))
);

const StaffDashboardPage = lazy(() =>
  import('./pages/staff/StaffDashboardPage').then((m) => ({ default: m.StaffDashboardPage }))
);
const StaffDailyRoutePage = lazy(() =>
  import('./pages/staff/StaffDailyRoutePage').then((m) => ({ default: m.StaffDailyRoutePage }))
);
const StaffQuickEntryPage = lazy(() =>
  import('./pages/staff/StaffQuickEntryPage').then((m) => ({ default: m.StaffQuickEntryPage }))
);
const StaffCustomersPage = lazy(() =>
  import('./pages/staff/StaffCustomersPage').then((m) => ({ default: m.StaffCustomersPage }))
);
const StaffHistoryPage = lazy(() =>
  import('./pages/staff/StaffHistoryPage').then((m) => ({ default: m.StaffHistoryPage }))
);
const StaffCustomerHistoryPage = lazy(() =>
  import('./pages/staff/StaffCustomerHistoryPage').then((m) => ({
    default: m.StaffCustomerHistoryPage,
  }))
);

const CustomerDashboardPage = lazy(() =>
  import('./pages/customer/CustomerDashboardPage').then((m) => ({
    default: m.CustomerDashboardPage,
  }))
);
const CustomerConsumptionPage = lazy(() =>
  import('./pages/customer/CustomerConsumptionPage').then((m) => ({
    default: m.CustomerConsumptionPage,
  }))
);
const CustomerBillsPage = lazy(() =>
  import('./pages/customer/CustomerBillsPage').then((m) => ({ default: m.CustomerBillsPage }))
);
const CustomerPaymentsPage = lazy(() =>
  import('./pages/customer/CustomerPaymentsPage').then((m) => ({
    default: m.CustomerPaymentsPage,
  }))
);

const HomeRedirect: React.FC = () => {
  const { user, loading } = useAuth();
  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50">
        <LoadingSpinner label="Restoring your Bill My Milk session..." />
      </div>
    );
  }
  if (!user) return <Navigate to="/login" replace />;
  if (user.must_change_password) return <Navigate to="/change-password" replace />;
  return <Navigate to={getRoleHomePath(user.role)} replace />;
};

export const App: React.FC = () => (
  <BrowserRouter>
    <ToastProvider>
      <AuthProvider>
        <Suspense
          fallback={
            <div className="min-h-screen bg-slate-50 pt-6">
              <PageSkeleton label="Loading Bill My Milk..." />
            </div>
          }
        >
          <Routes>
          <Route path="/" element={<HomeRedirect />} />
          <Route path="/login" element={<LoginPage />} />
          <Route path="/manager/login" element={<ManagerLoginPage />} />
          <Route path="/admin-setup" element={<Navigate to="/manager/login" replace />} />

          <Route element={<ProtectedRoute allowPasswordChangePending />}>
            <Route path="/change-password" element={<ChangePasswordPage />} />
          </Route>

          {/* Manager Portal */}
          <Route element={<ProtectedRoute allowedRoles={['manager']} />}>
            <Route path="/manager" element={<DashboardLayout />}>
              <Route index element={<ManagerDashboardPage />} />
            </Route>
          </Route>

          {/* Admin Portal */}
          <Route element={<ProtectedRoute allowedRoles={['admin']} />}>
            <Route path="/admin" element={<DashboardLayout />}>
              <Route index element={<AdminDashboardPage />} />
              <Route path="customers" element={<CustomersPage />} />
              <Route path="staff" element={<StaffPage />} />
              <Route path="deliveries" element={<DeliveriesPage />} />
              <Route path="deliveries/customer/:customerId" element={<AdminCustomerHistoryPage />} />
              <Route path="billing" element={<BillingPage />} />
              <Route path="payments" element={<PaymentsPage />} />
              <Route path="reports" element={<ReportsPage />} />
              <Route path="whatsapp" element={<WhatsAppPage />} />
              <Route path="settings" element={<SettingsPage />} />
            </Route>
          </Route>

          {/* Staff Portal */}
          <Route element={<ProtectedRoute allowedRoles={['staff']} />}>
            <Route path="/staff" element={<DashboardLayout />}>
              <Route index element={<StaffDashboardPage />} />
              <Route path="route" element={<StaffDailyRoutePage />} />
              <Route path="entry" element={<StaffQuickEntryPage />} />
              <Route path="customers" element={<StaffCustomersPage />} />
              <Route path="history" element={<StaffHistoryPage />} />
              <Route path="history/:customerId" element={<StaffCustomerHistoryPage />} />
            </Route>
          </Route>

          {/* Customer Portal */}
          <Route element={<ProtectedRoute allowedRoles={['customer']} />}>
            <Route path="/customer" element={<DashboardLayout />}>
              <Route index element={<CustomerDashboardPage />} />
              <Route path="consumption" element={<CustomerConsumptionPage />} />
              <Route path="bills" element={<CustomerBillsPage />} />
              <Route path="payments" element={<CustomerPaymentsPage />} />
            </Route>
          </Route>

          <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
      </AuthProvider>
    </ToastProvider>
  </BrowserRouter>
);

export default App;
