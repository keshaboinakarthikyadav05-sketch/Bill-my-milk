import React, { useMemo, useState } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import {
  Eye,
  EyeOff,
  Lock,
  Mail,
  Milk,
  Phone,
  ShieldAlert,
  ShieldCheck,
  User as UserIcon,
} from 'lucide-react';
import { GoogleSignInButton } from '../../components/GoogleSignInButton';
import { useAuth } from '../../context/AuthContext';
import { getRoleHomePath } from '../../routes/ProtectedRoute';
import { extractApiError } from '../../services/api';
import { LoginIdentifierType } from '../../types';

const EMAIL_DOMAIN_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

function isValidWhatsAppPhone(raw: string): boolean {
  const cleaned = raw.replace(/[\s\-().]/g, '').trim();
  if (!cleaned) return false;
  if (cleaned.startsWith('+')) {
    return /^\+91[0-9]{10}$/.test(cleaned);
  }
  return /^[0-9]{10}$/.test(cleaned) || /^91[0-9]{10}$/.test(cleaned);
}

const IDENTIFIER_META: Record<
  LoginIdentifierType,
  {
    optionLabel: string;
    fieldLabel: string;
    placeholder: string;
    inputType: 'text' | 'email' | 'tel';
    autoComplete: string;
    inputMode: 'text' | 'email' | 'tel';
  }
> = {
  username: {
    optionLabel: 'Username',
    fieldLabel: 'Username',
    placeholder: 'Enter your username.',
    inputType: 'text',
    autoComplete: 'username',
    inputMode: 'text',
  },
  email: {
    optionLabel: 'Email Address',
    fieldLabel: 'Email Address',
    placeholder: 'Enter your registered email address.',
    inputType: 'email',
    autoComplete: 'email',
    inputMode: 'email',
  },
  whatsapp: {
    optionLabel: 'WhatsApp Phone Number',
    fieldLabel: 'WhatsApp Phone Number',
    placeholder: 'Enter your registered WhatsApp number.',
    inputType: 'tel',
    autoComplete: 'tel',
    inputMode: 'tel',
  },
};

function buildLoginSchema(identifierType: LoginIdentifierType) {
  return z.object({
    identifier: z
      .string()
      .trim()
      .min(
        1,
        identifierType === 'email'
          ? 'Email address is required.'
          : identifierType === 'whatsapp'
          ? 'WhatsApp phone number is required.'
          : 'Username is required.'
      )
      .refine(
        (val) => {
          if (identifierType === 'email') return EMAIL_DOMAIN_REGEX.test(val);
          if (identifierType === 'whatsapp') return isValidWhatsAppPhone(val);
          return true;
        },
        {
          message:
            identifierType === 'email'
              ? 'Enter a valid email address with a domain (e.g., user@example.com).'
              : 'WhatsApp number must be 10 digits (optional +91 prefix).',
        }
      ),
    password: z.string().min(1, 'Password is required.'),
  });
}

type LoginFormValues = {
  identifier: string;
  password: string;
};

export const LoginPage: React.FC = () => {
  const { user, loading, login, loginWithGoogle } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const [identifierType, setIdentifierType] = useState<LoginIdentifierType>('username');
  const [serverError, setServerError] = useState<string | null>(null);
  const [showPassword, setShowPassword] = useState(false);
  const [googleSubmitting, setGoogleSubmitting] = useState(false);

  const schema = useMemo(() => buildLoginSchema(identifierType), [identifierType]);

  const {
    register,
    handleSubmit,
    clearErrors,
    formState: { errors, isSubmitting },
  } = useForm<LoginFormValues>({
    resolver: zodResolver(schema),
  });

  if (!loading && user) {
    if (user.must_change_password) {
      return <Navigate to="/change-password" replace />;
    }
    return <Navigate to={getRoleHomePath(user.role)} replace />;
  }

  const navigateAfterLogin = (loggedIn: { role: 'manager' | 'admin' | 'staff' | 'customer'; must_change_password: boolean }) => {
    if (loggedIn.must_change_password) {
      navigate('/change-password', { replace: true });
      return;
    }
    const fromPath = (location.state as { from?: { pathname?: string } } | null)?.from?.pathname;
    const targetHome = getRoleHomePath(loggedIn.role);
    const safeReturn = fromPath && fromPath.startsWith(targetHome) ? fromPath : targetHome;
    navigate(safeReturn, { replace: true });
  };

  const onSubmit = async (values: LoginFormValues) => {
    if (googleSubmitting) return;
    setServerError(null);
    try {
      const loggedIn = await login(
        values.identifier.trim(),
        values.password,
        'standard',
        identifierType
      );
      navigateAfterLogin(loggedIn);
    } catch (err) {
      setServerError(extractApiError(err, 'Unable to sign in. Check your credentials.'));
    }
  };

  const handleGoogleCredential = async (credential: string) => {
    if (googleSubmitting || isSubmitting) return;
    setServerError(null);
    setGoogleSubmitting(true);
    try {
      const loggedIn = await loginWithGoogle(credential);
      navigateAfterLogin(loggedIn);
    } catch (err) {
      setServerError(extractApiError(err, 'Google Sign-In failed. Please try again.'));
    } finally {
      setGoogleSubmitting(false);
    }
  };

  const meta = IDENTIFIER_META[identifierType];
  const busy = isSubmitting || googleSubmitting;

  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      {/* Brand Panel */}
      <div className="hidden flex-col justify-between bg-brand-900 p-12 text-white lg:flex">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-white/15">
            <Milk className="h-6 w-6 text-brand-200" />
          </div>
          <div>
            <div className="text-xl font-bold tracking-tight">Bill My Milk</div>
            <div className="text-xs text-brand-200">
              Smart Milk Billing &amp; Delivery Management
            </div>
          </div>
        </div>

        <div className="max-w-md space-y-6">
          <h1 className="text-4xl font-extrabold leading-tight">
            Smart Milk Billing &amp; Delivery Management
          </h1>
          <p className="text-base text-brand-100/90">
            Unified portal for dairy administrators, morning and evening delivery staff,
            and household milk subscribers.
          </p>
          <div className="space-y-3 pt-2 text-sm text-brand-100">
            <div className="flex items-center gap-2.5">
              <ShieldCheck className="h-4 w-4 text-brand-300" />
              <span>Role-isolated portals for Admin, Staff, and Customers</span>
            </div>
            <div className="flex items-center gap-2.5">
              <ShieldCheck className="h-4 w-4 text-brand-300" />
              <span>Effective-dated milk pricing and immutable PDF invoices</span>
            </div>
            <div className="flex items-center gap-2.5">
              <ShieldCheck className="h-4 w-4 text-brand-300" />
              <span>Customer-wise monthly logs, Excel exports, and WhatsApp billing</span>
            </div>
          </div>
        </div>

        <div className="text-xs text-brand-300">
          &copy; {new Date().getFullYear()} Bill My Milk &bull; Asia/Kolkata (IST)
        </div>
      </div>

      {/* Login Form */}
      <div className="flex flex-col items-center justify-center bg-slate-50 p-6 sm:p-10">
        <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
          <div className="mb-7 flex items-center gap-3 lg:hidden">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-700 text-white">
              <Milk className="h-5 w-5" />
            </div>
            <div>
              <div className="text-lg font-bold text-slate-900">Bill My Milk</div>
              <div className="text-xs text-brand-700">
                Smart Milk Billing &amp; Delivery Management
              </div>
            </div>
          </div>

          <h2 className="text-2xl font-bold text-slate-900">Sign in to Bill My Milk</h2>
          <p className="mt-1 text-sm text-slate-500">
            Sign in using your username, registered email, WhatsApp number, or Google account.
          </p>

          {serverError && (
            <div
              role="alert"
              className="mt-5 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm font-medium text-red-800"
            >
              {serverError}
            </div>
          )}

          <form onSubmit={handleSubmit(onSubmit)} className="mt-6 space-y-4" noValidate>
            <div>
              <label
                htmlFor="identifier-type"
                className="block text-xs font-semibold uppercase tracking-wider text-slate-600"
              >
                LOGIN USING
              </label>
              <select
                id="identifier-type"
                aria-label="LOGIN USING"
                value={identifierType}
                disabled={busy}
                onChange={(e) => {
                  const next = e.target.value as LoginIdentifierType;
                  setIdentifierType(next);
                  setServerError(null);
                  clearErrors('identifier');
                }}
                className="mt-1.5 w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm font-medium text-slate-900 focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-500/20 disabled:opacity-60"
              >
                <option value="username">Username</option>
                <option value="email">Email Address</option>
                <option value="whatsapp">WhatsApp Phone Number</option>
              </select>
            </div>

            <div>
              <label
                htmlFor="login-identifier"
                className="block text-sm font-medium text-slate-700"
              >
                {meta.fieldLabel}
              </label>
              <div className="relative mt-1.5">
                {identifierType === 'email' ? (
                  <Mail className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
                ) : identifierType === 'whatsapp' ? (
                  <Phone className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
                ) : (
                  <UserIcon className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
                )}
                <input
                  id="login-identifier"
                  type={meta.inputType}
                  inputMode={meta.inputMode}
                  autoComplete={meta.autoComplete}
                  placeholder={meta.placeholder}
                  disabled={busy}
                  {...register('identifier')}
                  className="w-full rounded-xl border border-slate-300 bg-white py-2.5 pl-10 pr-3.5 text-sm text-slate-900 focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-500/20 disabled:opacity-60"
                />
              </div>
              {errors.identifier && (
                <p className="mt-1 text-xs text-red-600">{errors.identifier.message}</p>
              )}
            </div>

            <div>
              <label
                htmlFor="password"
                className="block text-sm font-medium text-slate-700"
              >
                Password
              </label>
              <div className="relative mt-1.5">
                <Lock className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
                <input
                  id="password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="current-password"
                  placeholder="Enter your password"
                  disabled={busy}
                  {...register('password')}
                  className="w-full rounded-xl border border-slate-300 bg-white py-2.5 pl-10 pr-10 text-sm text-slate-900 focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-500/20 disabled:opacity-60"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  className="absolute right-3 top-2.5 text-slate-400 hover:text-slate-600"
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
              {errors.password && (
                <p className="mt-1 text-xs text-red-600">{errors.password.message}</p>
              )}
            </div>

            <button
              type="submit"
              disabled={busy}
              className="w-full rounded-xl bg-brand-700 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-800 disabled:opacity-60"
            >
              {isSubmitting ? 'Signing in...' : 'Sign In'}
            </button>
          </form>

          <div className="my-5 flex items-center gap-3" role="separator" aria-label="OR">
            <div className="h-px flex-1 bg-slate-200" />
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              OR
            </span>
            <div className="h-px flex-1 bg-slate-200" />
          </div>

          <GoogleSignInButton
            onCredential={handleGoogleCredential}
            onError={(msg) => setServerError(msg)}
            disabled={busy}
            loading={googleSubmitting}
          />

          <div className="mt-6 border-t border-slate-100 pt-5 text-center space-y-2">
            <p className="flex items-center justify-center gap-1.5 text-xs text-slate-600">
              <ShieldAlert className="h-3.5 w-3.5 text-brand-700" />
              <span>Admin account provisioning?</span>{' '}
              <Link
                to="/manager/login"
                className="font-semibold text-brand-700 hover:text-brand-800 hover:underline"
              >
                Manager Login
              </Link>
            </p>
          </div>
        </div>
        <p className="mt-6 text-center text-xs text-slate-400">
          &copy; {new Date().getFullYear()} Bill My Milk. All rights reserved.
        </p>
      </div>
    </div>
  );
};
