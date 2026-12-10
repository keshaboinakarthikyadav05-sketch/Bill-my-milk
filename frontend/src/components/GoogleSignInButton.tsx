import React, { useEffect, useRef, useState } from 'react';
import { Loader2 } from 'lucide-react';

interface GoogleCredentialResponse {
  credential?: string;
}

interface GoogleAccountsId {
  initialize: (options: {
    client_id: string;
    callback: (response: GoogleCredentialResponse) => void;
    cancel_on_tap_outside?: boolean;
  }) => void;
  renderButton: (
    parent: HTMLElement,
    options: {
      theme?: 'outline' | 'filled_blue' | 'filled_black';
      size?: 'large' | 'medium' | 'small';
      text?: 'signin_with' | 'signup_with' | 'continue_with' | 'signin';
      shape?: 'rectangular' | 'pill' | 'circle' | 'square';
      width?: number;
      logo_alignment?: 'left' | 'center';
    }
  ) => void;
}

declare global {
  interface Window {
    google?: {
      accounts?: {
        id?: GoogleAccountsId;
      };
    };
  }
}

const GSI_SCRIPT_SRC = 'https://accounts.google.com/gsi/client';
let gsiLoadPromise: Promise<void> | null = null;

function ensureGoogleScriptLoaded(): Promise<void> {
  if (typeof window === 'undefined') {
    return Promise.reject(new Error('Google Sign-In requires a browser environment.'));
  }
  if (window.google?.accounts?.id) {
    return Promise.resolve();
  }
  if (gsiLoadPromise) {
    return gsiLoadPromise;
  }

  gsiLoadPromise = new Promise<void>((resolve, reject) => {
    const existing = document.querySelector<HTMLScriptElement>(
      `script[src="${GSI_SCRIPT_SRC}"]`
    );
    if (existing) {
      if (window.google?.accounts?.id) {
        resolve();
        return;
      }
      existing.addEventListener('load', () => resolve(), { once: true });
      existing.addEventListener(
        'error',
        () => {
          gsiLoadPromise = null;
          reject(new Error('Failed to load Google Identity Services.'));
        },
        { once: true }
      );
      return;
    }

    const script = document.createElement('script');
    script.src = GSI_SCRIPT_SRC;
    script.async = true;
    script.defer = true;
    script.onload = () => resolve();
    script.onerror = () => {
      gsiLoadPromise = null;
      reject(new Error('Failed to load Google Identity Services.'));
    };
    document.head.appendChild(script);
  });

  return gsiLoadPromise;
}

interface GoogleSignInButtonProps {
  onCredential: (credential: string) => void | Promise<void>;
  onError: (message: string) => void;
  disabled?: boolean;
  loading?: boolean;
  clientId?: string;
}

export const GoogleSignInButton: React.FC<GoogleSignInButtonProps> = ({
  onCredential,
  onError,
  disabled = false,
  loading = false,
  clientId: clientIdOverride,
}) => {
  const configuredClientId = (
    clientIdOverride ?? (import.meta.env.VITE_GOOGLE_CLIENT_ID as string | undefined) ?? ''
  ).trim();

  const containerRef = useRef<HTMLDivElement | null>(null);
  const callbackRef = useRef(onCredential);
  const errorRef = useRef(onError);
  callbackRef.current = onCredential;
  errorRef.current = onError;

  const [scriptReady, setScriptReady] = useState(false);
  const [scriptFailed, setScriptFailed] = useState(false);

  useEffect(() => {
    if (!configuredClientId) return;
    let active = true;
    setScriptFailed(false);

    ensureGoogleScriptLoaded()
      .then(() => {
        if (!active) return;
        const googleId = window.google?.accounts?.id;
        if (!googleId || !containerRef.current) {
          setScriptFailed(true);
          return;
        }
        containerRef.current.innerHTML = '';
        googleId.initialize({
          client_id: configuredClientId,
          callback: (response: GoogleCredentialResponse) => {
            if (response?.credential) {
              void callbackRef.current(response.credential);
            } else {
              errorRef.current('Google Sign-In did not return a valid credential.');
            }
          },
          cancel_on_tap_outside: true,
        });
        const parentWidth = containerRef.current.parentElement?.clientWidth || 340;
        const btnWidth = Math.min(Math.max(parentWidth, 240), 380);
        googleId.renderButton(containerRef.current, {
          theme: 'outline',
          size: 'large',
          text: 'continue_with',
          shape: 'rectangular',
          width: btnWidth,
          logo_alignment: 'left',
        });
        setScriptReady(true);
      })
      .catch(() => {
        if (!active) return;
        setScriptFailed(true);
        errorRef.current(
          'Unable to load Google Sign-In. Check your network connection or content blockers.'
        );
      });

    return () => {
      active = false;
    };
  }, [configuredClientId]);

  if (!configuredClientId) {
    return (
      <div className="space-y-1.5">
        <button
          type="button"
          disabled
          aria-disabled="true"
          className="flex w-full cursor-not-allowed items-center justify-center gap-2.5 rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5 text-sm font-medium text-slate-400"
        >
          <GoogleGLogo />
          <span>Continue with Google</span>
        </button>
        <p className="text-center text-[11px] text-slate-400">
          Google Sign-In is disabled until VITE_GOOGLE_CLIENT_ID is configured.
        </p>
      </div>
    );
  }

  return (
    <div className="relative flex flex-col items-center">
      {!scriptReady && !scriptFailed && (
        <div className="flex h-10 w-full items-center justify-center gap-2 rounded-xl border border-slate-200 bg-white text-sm font-medium text-slate-500">
          <Loader2 className="h-4 w-4 animate-spin text-brand-700" />
          <span>Loading Google Sign-In...</span>
        </div>
      )}
      {scriptFailed && (
        <button
          type="button"
          onClick={() => window.location.reload()}
          className="flex w-full items-center justify-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-sm font-medium text-red-700 hover:bg-red-100"
        >
          <GoogleGLogo />
          <span>Continue with Google unavailable — Reload page</span>
        </button>
      )}
      <div
        ref={containerRef}
        aria-label="Continue with Google"
        className={`flex w-full justify-center ${
          disabled || loading ? 'pointer-events-none opacity-60' : ''
        } ${!scriptReady ? 'sr-only' : ''}`}
      />
      {loading && (
        <div className="mt-2 flex items-center justify-center gap-2 text-xs font-medium text-brand-700">
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
          <span>Verifying your Google account...</span>
        </div>
      )}
    </div>
  );
};

const GoogleGLogo: React.FC = () => (
  <svg className="h-4 w-4 shrink-0" viewBox="0 0 24 24" aria-hidden="true">
    <path
      fill="#4285F4"
      d="M23.745 12.27c0-.7-.06-1.4-.19-2.07H12v4.51h6.6c-.29 1.52-1.14 2.82-2.4 3.68v3.05h3.88c2.27-2.09 3.665-5.17 3.665-9.17Z"
    />
    <path
      fill="#34A853"
      d="M12 24c3.3 0 6.08-1.09 8.105-2.96l-3.88-3.05c-1.08.72-2.46 1.15-4.225 1.15-3.245 0-6-2.19-6.985-5.14H1.005v3.14C3.02 21.15 7.19 24 12 24Z"
    />
    <path
      fill="#FBBC05"
      d="M5.015 14a7.17 7.17 0 0 1 0-4.56V6.3H1.005a11.985 11.985 0 0 0 0 10.84l4.01-3.14Z"
    />
    <path
      fill="#EA4335"
      d="M12 4.75c1.795 0 3.405.62 4.675 1.83l3.505-3.505C18.075 1.19 15.295 0 12 0 7.19 0 3.02 2.85 1.005 6.86l4.01 3.14c.985-2.95 3.74-5.25 6.985-5.25Z"
    />
  </svg>
);
