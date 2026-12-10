import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import axios from 'axios';
import {
  api,
  clearSessionTokens,
  CSRF_STORAGE_KEY,
  getAccessToken,
  hasStoredSessionHint,
  refreshAccessTokenDetailed,
  registerAuthFailureHandler,
  SESSION_HINT_KEY,
  setSessionTokens,
} from '../services/api';
import { LoginIdentifierType, User } from '../types';

interface AuthContextValue {
  user: User | null;
  loading: boolean;
  sessionError: string | null;
  login: (
    identifier: string,
    password: string,
    portal?: 'standard' | 'manager',
    identifierType?: LoginIdentifierType
  ) => Promise<User>;
  loginWithGoogle: (credential: string) => Promise<User>;
  completeAuthSession: (payload: {
    access_token: string;
    csrf_token: string;
    user: User;
  }) => User;
  logout: () => Promise<void>;
  changePassword: (currentPassword: string, newPassword: string) => Promise<User>;
  refreshUser: () => Promise<void>;
  retrySessionRestore: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const mountedRef = useRef(true);

  const bootstrapSession = useCallback(async () => {
    if (mountedRef.current) {
      setLoading(true);
      setSessionError(null);
    }
    try {
      if (!hasStoredSessionHint() && !getAccessToken()) {
        if (mountedRef.current) {
          setUser(null);
        }
        return;
      }

      if (getAccessToken()) {
        try {
          const resp = await api.get('/auth/me');
          if (mountedRef.current) {
            setUser(resp.data?.data?.user ?? null);
          }
          return;
        } catch {
          // fall through to silent refresh
        }
      }

      const result = await refreshAccessTokenDetailed();
      if (!mountedRef.current) return;

      if (result.status === 'ok') {
        if (result.user) {
          setUser(result.user);
        } else {
          const meResp = await api.get('/auth/me');
          if (mountedRef.current) {
            setUser(meResp.data?.data?.user ?? null);
          }
        }
      } else if (result.status === 'unauthenticated') {
        clearSessionTokens();
        setUser(null);
      } else {
        setSessionError(
          'Unable to reach the Bill My Milk server to verify your session. Your login has not been cleared.'
        );
      }
    } catch {
      if (mountedRef.current) {
        setSessionError(
          'Unable to verify your session right now. Please check your connection and retry.'
        );
      }
    } finally {
      if (mountedRef.current) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    registerAuthFailureHandler(() => {
      if (mountedRef.current) {
        setUser(null);
        setSessionError(null);
      }
    });
    bootstrapSession();

    const handleStorageChange = (event: StorageEvent) => {
      if (
        event.key === SESSION_HINT_KEY ||
        event.key === CSRF_STORAGE_KEY
      ) {
        if (!localStorage.getItem(SESSION_HINT_KEY)) {
          clearSessionTokens();
          if (mountedRef.current) {
            setUser(null);
          }
        } else if (event.newValue && mountedRef.current) {
          // Another tab refreshed or logged in; align current tab if no active user yet
          refreshAccessTokenDetailed().then((res) => {
            if (mountedRef.current && res.status === 'ok' && res.user) {
              setUser(res.user);
            }
          });
        }
      }
    };
    window.addEventListener('storage', handleStorageChange);

    return () => {
      mountedRef.current = false;
      registerAuthFailureHandler(null);
      window.removeEventListener('storage', handleStorageChange);
    };
  }, [bootstrapSession]);

  const completeAuthSession = useCallback(
    (payload: { access_token: string; csrf_token: string; user: User }): User => {
      setSessionTokens(payload.access_token, payload.csrf_token);
      setSessionError(null);
      setUser(payload.user);
      return payload.user;
    },
    []
  );

  const isLegacySchemaReject = (err: unknown): boolean => {
    if (!axios.isAxiosError(err) || err.response?.status !== 422) {
      return false;
    }
    const details = (err.response?.data as { details?: Record<string, unknown> } | undefined)?.details;
    if (!details || typeof details !== 'object') {
      return false;
    }
    return ['identifier', 'identifier_type'].some((key) => {
      const msgs = details[key];
      return (
        Array.isArray(msgs) &&
        msgs.some((msg) => typeof msg === 'string' && msg.toLowerCase().includes('unknown field'))
      );
    });
  };

  const login = useCallback(
    async (
      identifier: string,
      password: string,
      portal: 'standard' | 'manager' = 'standard',
      identifierType?: LoginIdentifierType
    ): Promise<User> => {
      const endpoint = portal === 'manager' ? '/auth/manager/login' : '/auth/login';
      const payload = identifierType
        ? { identifier_type: identifierType, identifier, password, portal }
        : { username: identifier, password, portal };
      let resp;
      try {
        resp = await api.post(endpoint, payload);
      } catch (err) {
        // Backward compatibility if a deployed backend has not yet rolled out identifier_type/identifier
        if (identifierType && isLegacySchemaReject(err)) {
          try {
            resp = await api.post(endpoint, { username: identifier, password, portal });
          } catch (fallbackErr) {
            if (
              identifierType === 'whatsapp' &&
              axios.isAxiosError(fallbackErr) &&
              fallbackErr.response?.status === 401
            ) {
              throw new Error(
                'WhatsApp Phone Number login requires updating the backend server on Render. Please sign in using Username or Email, or redeploy Render.'
              );
            }
            throw fallbackErr;
          }
        } else {
          throw err;
        }
      }
      const data = resp.data?.data;
      if (!data?.access_token || !data?.user) {
        throw new Error(
          'Unexpected response from authentication server. Please verify the API configuration and try again.'
        );
      }
      return completeAuthSession({
        access_token: data.access_token,
        csrf_token: data.csrf_token,
        user: data.user as User,
      });
    },
    [completeAuthSession]
  );

  const loginWithGoogle = useCallback(
    async (credential: string): Promise<User> => {
      const resp = await api.post('/auth/google', { credential, portal: 'standard' });
      const data = resp.data?.data;
      if (!data?.access_token || !data?.user) {
        throw new Error(
          'Unexpected response from Google authentication server. Please try again.'
        );
      }
      return completeAuthSession({
        access_token: data.access_token,
        csrf_token: data.csrf_token,
        user: data.user as User,
      });
    },
    [completeAuthSession]
  );

  const logout = useCallback(async () => {
    try {
      await api.post('/auth/logout');
    } catch {
      // ignore network error on logout
    } finally {
      clearSessionTokens();
      setSessionError(null);
      setUser(null);
    }
  }, []);

  const changePassword = useCallback(
    async (currentPassword: string, newPassword: string): Promise<User> => {
      const resp = await api.post('/auth/change-password', {
        current_password: currentPassword,
        new_password: newPassword,
      });
      const data = resp.data?.data;
      if (!data?.access_token || !data?.user) {
        throw new Error('Unexpected response while updating password. Please try again.');
      }
      return completeAuthSession({
        access_token: data.access_token,
        csrf_token: data.csrf_token,
        user: data.user as User,
      });
    },
    [completeAuthSession]
  );

  const refreshUser = useCallback(async () => {
    const resp = await api.get('/auth/me');
    setUser(resp.data?.data?.user ?? null);
  }, []);

  const contextValue = useMemo<AuthContextValue>(
    () => ({
      user,
      loading,
      sessionError,
      login,
      loginWithGoogle,
      completeAuthSession,
      logout,
      changePassword,
      refreshUser,
      retrySessionRestore: bootstrapSession,
    }),
    [
      user,
      loading,
      sessionError,
      login,
      loginWithGoogle,
      completeAuthSession,
      logout,
      changePassword,
      refreshUser,
      bootstrapSession,
    ]
  );

  return <AuthContext.Provider value={contextValue}>{children}</AuthContext.Provider>;
};

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside AuthProvider.');
  }
  return ctx;
}
