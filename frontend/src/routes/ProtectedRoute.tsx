import React from 'react';
import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { PageSkeleton } from '../components/PageSkeleton';
import { useAuth } from '../context/AuthContext';
import { UserRole } from '../types';

export function getRoleHomePath(role: UserRole): string {
  if (role === 'manager') return '/manager';
  if (role === 'admin') return '/admin';
  if (role === 'staff') return '/staff';
  return '/customer';
}

export const ProtectedRoute: React.FC<{
  allowedRoles?: UserRole[];
  allowPasswordChangePending?: boolean;
}> = ({ allowedRoles, allowPasswordChangePending = false }) => {
  const { user, loading, sessionError, retrySessionRestore, logout } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="min-h-screen bg-slate-50 pt-6">
        <PageSkeleton label="Restoring your Bill My Milk session..." />
      </div>
    );
  }

  if (sessionError && !user) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 p-6">
        <div className="w-full max-w-md rounded-2xl border border-amber-200 bg-white p-6 text-center shadow-sm">
          <h2 className="text-lg font-bold text-slate-900">Connection Interrupted</h2>
          <p className="mt-2 text-sm text-slate-600">{sessionError}</p>
          <div className="mt-5 flex justify-center gap-3">
            <button
              type="button"
              onClick={() => retrySessionRestore()}
              className="rounded-xl bg-brand-700 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-800"
            >
              Retry Connection
            </button>
            <button
              type="button"
              onClick={() => logout()}
              className="rounded-xl border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              Sign In Again
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (!user) {
    const isManagerArea =
      allowedRoles?.length === 1 && allowedRoles[0] === 'manager';
    return (
      <Navigate
        to={isManagerArea ? '/manager/login' : '/login'}
        state={{ from: location }}
        replace
      />
    );
  }

  if (user.must_change_password && !allowPasswordChangePending) {
    return <Navigate to="/change-password" replace />;
  }

  if (allowedRoles && !allowedRoles.includes(user.role)) {
    return <Navigate to={getRoleHomePath(user.role)} replace />;
  }

  return <Outlet />;
};
