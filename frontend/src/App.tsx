import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext';
import { ToastProvider } from './context/ToastContext';
import { DashboardLayout } from './layouts/DashboardLayout';
import { AdminDashboardPage } from './pages/admin/AdminDashboardPage';
import { AdminCustomerHistoryPage } from './pages/admin/AdminCustomerHistoryPage';
import { BillingPage } from './pages/admin/BillingPage';
import { CustomersPage } from './pages/admin/CustomersPage';
import { DeliveriesPage } from './pages/admin/DeliveriesPage';
import { PaymentsPage } from './pages/admin/PaymentsPage';
import { ReportsPage } from './pages/admin/ReportsPage';
import { SettingsPage } from './pages/admin/SettingsPage';
import { StaffPage } from './pages/admin/StaffPage';
import { WhatsAppPage } from './pages/admin/WhatsAppPage';
import { ChangePasswordPage } from './pages/auth/ChangePasswordPage';
import { LoginPage } from './pages/auth/LoginPage';
import { ManagerLoginPage } from './pages/auth/ManagerLoginPage';
import { CustomerBillsPage } from './pages/customer/CustomerBillsPage';
import { CustomerConsumptionPage } from './pages/customer/CustomerConsumptionPage';
import { CustomerDashboardPage } from './pages/customer/CustomerDashboardPage';
import { CustomerPaymentsPage } from './pages/customer/CustomerPaymentsPage';
import { ManagerDashboardPage } from './pages/manager/ManagerDashboardPage';
import { StaffCustomersPage } from './pages/staff/StaffCustomersPage';
import { StaffCustomerHistoryPage } from './pages/staff/StaffCustomerHistoryPage';
import { StaffDailyRoutePage } from './pages/staff/StaffDailyRoutePage';
import { StaffDashboardPage } from './pages/staff/StaffDashboardPage';
import { StaffHistoryPage } from './pages/staff/StaffHistoryPage';
import { StaffQuickEntryPage } from './pages/staff/StaffQuickEntryPage';
import { getRoleHomePath, ProtectedRoute } from './routes/ProtectedRoute';

const HomeRedirect: React.FC = () => {
  const { user, loading } = useAuth();
  if (loading) return null;
  if (!user) return <Navigate to="/login" replace />;
  if (user.must_change_password) return <Navigate to="/change-password" replace />;
  return <Navigate to={getRoleHomePath(user.role)} replace />;
};

export const App: React.FC = () => (
  <BrowserRouter>
    <ToastProvider>
      <AuthProvider>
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
      </AuthProvider>
    </ToastProvider>
  </BrowserRouter>
);

export default App;
