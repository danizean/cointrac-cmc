"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertCircle,
  CheckCircle2,
  Eye,
  EyeOff,
  Loader2,
} from "lucide-react";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { useAppPreferences } from "@/components/app-preferences";
import { CoinTracMark } from "@/components/site-header";
import { EMAIL_OTP_LENGTH, normalizeEmailOtp, sanitizeRedirectPath } from "@/lib/auth-redirect";
import { createSupabaseBrowserClient } from "@/lib/supabase/browser";

const ERROR_MESSAGES: Record<string, { en: string; id: string }> = {
  auth_not_configured: {
    en: "Authentication service is not configured for this environment.",
    id: "Layanan autentikasi belum dikonfigurasi untuk environment ini.",
  },
  callback_exchange_failed: {
    en: "Authentication link could not be verified or has expired.",
    id: "Tautan autentikasi tidak dapat diverifikasi atau sudah kedaluwarsa.",
  },
  verification_link_invalid: {
    en: "Email verification or reset link is invalid or expired.",
    id: "Tautan verifikasi email atau reset kata sandi tidak valid atau kedaluwarsa.",
  },
  missing_auth_parameters: {
    en: "Invalid authentication callback parameters.",
    id: "Parameter callback autentikasi tidak valid.",
  },
  email_not_confirmed: {
    en: "Verify your email before signing in. Enter your email and the 6-digit code.",
    id: "Verifikasi email sebelum masuk. Masukkan email dan kode 6 digit.",
  },
};

export function LoginForm({
  configured,
  nextPath,
  initialError,
  signedOut,
  passwordUpdated,
}: {
  configured: boolean;
  nextPath: string;
  initialError?: string;
  signedOut?: boolean;
  passwordUpdated?: boolean;
}) {
  const router = useRouter();
  const { locale } = useAppPreferences();
  const isId = locale === "id";
  const safeNext = sanitizeRedirectPath(nextPath, "/app");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [capsLockOn, setCapsLockOn] = useState(false);
  const [showPasswordUpdated, setShowPasswordUpdated] = useState(Boolean(passwordUpdated));
  const [showSignedOut, setShowSignedOut] = useState(Boolean(signedOut));
  const flashTimer = useRef<number | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [redirecting, setRedirecting] = useState(false);
  const [error, setError] = useState<string | null>(() => {
    if (!initialError) return null;
    const mapped = ERROR_MESSAGES[initialError];
    if (mapped) return isId ? mapped.id : mapped.en;
    return isId ? "Gagal menyelesaikan proses masuk." : "Unable to complete sign in.";
  });
  const [needsVerification, setNeedsVerification] = useState(
    initialError === "email_not_confirmed",
  );
  const [otp, setOtp] = useState("");
  const [verifying, setVerifying] = useState(false);
  const [resending, setResending] = useState(false);
  const [resendStatus, setResendStatus] = useState<string | null>(null);
  const resendTimer = useRef<number | null>(null);
  const errorTimer = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (resendTimer.current !== null) window.clearTimeout(resendTimer.current);
      if (errorTimer.current !== null) window.clearTimeout(errorTimer.current);
      if (flashTimer.current !== null) window.clearTimeout(flashTimer.current);
    };
  }, []);

  useEffect(() => {
    if (!signedOut && !passwordUpdated) return;
    setShowSignedOut(Boolean(signedOut));
    setShowPasswordUpdated(Boolean(passwordUpdated));
    flashTimer.current = window.setTimeout(() => {
      setShowSignedOut(false);
      setShowPasswordUpdated(false);
      const url = new URL(window.location.href);
      if (url.searchParams.has("signed_out") || url.searchParams.has("password_updated")) {
        url.searchParams.delete("signed_out");
        url.searchParams.delete("password_updated");
        window.history.replaceState(
          window.history.state,
          "",
          `${url.pathname}${url.search}${url.hash}`,
        );
      }
      flashTimer.current = null;
    }, 4000);
    return () => {
      if (flashTimer.current !== null) window.clearTimeout(flashTimer.current);
    };
  }, [signedOut, passwordUpdated]);

  function clearResendStatus() {
    if (resendTimer.current !== null) {
      window.clearTimeout(resendTimer.current);
      resendTimer.current = null;
    }
    setResendStatus(null);
  }

  function showTemporaryError(message: string) {
    if (errorTimer.current !== null) window.clearTimeout(errorTimer.current);
    setError(message);
    errorTimer.current = window.setTimeout(() => {
      setError(null);
      errorTimer.current = null;
    }, 4000);
  }

  function clearTimedError() {
    if (errorTimer.current === null) return;
    window.clearTimeout(errorTimer.current);
    errorTimer.current = null;
    setError(null);
  }

  function showResendStatus(message: string) {
    if (resendTimer.current !== null) window.clearTimeout(resendTimer.current);
    setResendStatus(message);
    resendTimer.current = window.setTimeout(() => {
      setResendStatus(null);
      resendTimer.current = null;
    }, 4000);
  }

  function handlePasswordKeyCheck(event: KeyboardEvent<HTMLInputElement>) {
    if (typeof event.getModifierState === "function") {
      setCapsLockOn(event.getModifierState("CapsLock"));
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (errorTimer.current !== null) {
      window.clearTimeout(errorTimer.current);
      errorTimer.current = null;
    }
    setError(null);
    setShowPasswordUpdated(false);
    setShowSignedOut(false);
    setNeedsVerification(false);
    clearResendStatus();

    const normalizedEmail = email.trim().toLowerCase();
    if (!normalizedEmail || !password) {
      setError(
        isId
          ? "Masukkan alamat email dan kata sandi Anda."
          : "Enter both your email address and password.",
      );
      return;
    }

    const supabase = createSupabaseBrowserClient();
    if (!supabase) {
      setError(
        isId
          ? "Layanan autentikasi belum dikonfigurasi untuk environment ini."
          : "Authentication service is not configured for this environment.",
      );
      return;
    }

    let didNavigate = false;
    setSubmitting(true);
    try {
      const { error: signInError } = await supabase.auth.signInWithPassword({
        email: normalizedEmail,
        password,
      });

      if (signInError) {
        const lower = signInError.message.toLowerCase();
        if (lower.includes("email not confirmed")) {
          setNeedsVerification(true);
          setError(
            isId
              ? "Verifikasi alamat email Anda sebelum masuk."
              : "Verify your email address before signing in.",
          );
        } else if (lower.includes("rate limit") || signInError.status === 429) {
          setError(
            isId
              ? "Terlalu banyak percobaan masuk. Tunggu beberapa menit lalu coba lagi."
              : "Too many sign-in attempts. Wait a few minutes and try again.",
          );
        } else {
          setError(
            isId
              ? "Email atau kata sandi tidak cocok."
              : "Invalid email or password.",
          );
        }
        return;
      }

      didNavigate = true;
      setRedirecting(true);
      router.replace(safeNext);
    } finally {
      if (!didNavigate) setSubmitting(false);
    }
  }

  async function handleResendVerification() {
    const normalizedEmail = email.trim().toLowerCase();
    if (!normalizedEmail || resending) return;
    clearResendStatus();
    const supabase = createSupabaseBrowserClient();
    if (!supabase) return;
    setResending(true);
    try {
      const { error: resendErr } = await supabase.auth.resend({
        type: "signup",
        email: normalizedEmail,
        options: {
          emailRedirectTo: `${window.location.origin}/auth/callback?next=/app`,
        },
      });
      if (resendErr) {
        showResendStatus(
          resendErr.status === 429
            ? isId
              ? "Mohon tunggu sebelum mengirim ulang email verifikasi."
              : "Please wait before requesting another verification email."
            : resendErr.message,
        );
        return;
      }
      setOtp("");
      if (errorTimer.current !== null) {
        window.clearTimeout(errorTimer.current);
        errorTimer.current = null;
      }
      setError(null);
      showResendStatus(
        isId
          ? "Kode baru terkirim. Silakan cek kotak masuk Anda."
          : "A new code was sent. Check your inbox.",
      );
    } finally {
      setResending(false);
    }
  }

  async function handleVerifyOtp() {
    const normalizedEmail = email.trim().toLowerCase();
    const token = normalizeEmailOtp(otp);
    clearResendStatus();
    if (!normalizedEmail || !token) {
      setError(isId ? "Masukkan kode 6 digit dari email." : "Enter the 6-digit code from the email.");
      return;
    }
    const supabase = createSupabaseBrowserClient();
    if (!supabase) return;
    let didNavigate = false;
    setVerifying(true);
    try {
      const { error: verifyError } = await supabase.auth.verifyOtp({
        email: normalizedEmail,
        token,
        type: "signup",
      });
      if (verifyError) {
        const lower = verifyError.message.toLowerCase();
        showTemporaryError(
          lower.includes("rate limit") || verifyError.status === 429
            ? isId
              ? "Terlalu banyak percobaan. Mohon tunggu beberapa menit."
              : "Too many attempts. Please wait a few minutes."
            : isId
              ? "Kode tidak valid atau sudah kedaluwarsa."
              : "That code is invalid or expired.",
        );
        return;
      }
      didNavigate = true;
      setRedirecting(true);
      router.replace(safeNext);
    } finally {
      if (!didNavigate) setVerifying(false);
    }
  }

  const fieldClass =
    "h-11 w-full rounded-[10px] border border-border-strong/75 bg-input-bg px-3.5 text-sm text-foreground placeholder:text-subtle-foreground transition-[border-color,box-shadow] hover:border-border-strong focus:border-primary focus:outline-none focus:ring-2 focus:ring-ring/20";

  return (
    <div className="ct-enter space-y-6">
      <div className="space-y-2 text-center">
        <CoinTracMark className="mx-auto mb-3 h-9 w-9 shadow-sm" />
        <h1 className="text-[23px] font-semibold tracking-[-0.025em] text-foreground sm:text-[26px]">
          {isId ? "Masuk ke CoinTrac" : "Sign in to CoinTrac"}
        </h1>
        <p className="text-sm text-muted-foreground">
          {isId
            ? "Masukkan email dan kata sandi untuk membuka workspace."
            : "Enter your credentials to access your workspace."}
        </p>
        {safeNext !== "/app" && (
          <p className="inline-flex items-center gap-1.5 rounded-full border border-border bg-card/70 px-2.5 py-0.5 text-[11px] text-muted-foreground">
            <span>{isId ? "Menuju" : "Redirecting to"}</span>
            <code className="font-mono text-foreground">{safeNext}</code>
          </p>
        )}
      </div>

      <form
        onSubmit={handleSubmit}
        className="ct-surface-featured relative overflow-hidden rounded-[16px] p-6 sm:p-7"
        noValidate
      >
        {(submitting || verifying || redirecting) && (
          <div aria-hidden="true" className="absolute inset-x-0 top-0 h-0.5 overflow-hidden bg-muted">
            <div className="ct-progress-bar h-full w-2/5 bg-primary" />
          </div>
        )}
        {!configured && (
          <div
            role="status"
            className="mb-5 flex items-start gap-2.5 rounded-[10px] border border-warning/35 bg-warning-soft px-3.5 py-3 text-xs text-foreground"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden="true" />
            <span>{ERROR_MESSAGES.auth_not_configured[locale]}</span>
          </div>
        )}

        {showPasswordUpdated && !error && (
          <div
            role="status"
            className="mb-5 flex items-start gap-2.5 rounded-[10px] border border-positive/30 bg-positive/10 px-3.5 py-3 text-xs text-foreground"
          >
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-positive" aria-hidden="true" />
            <span>
              {isId
                ? "Kata sandi diperbarui. Masuk dengan kata sandi baru."
                : "Password updated. Sign in with your new password."}
            </span>
          </div>
        )}

        {showSignedOut && !error && !showPasswordUpdated && (
          <div
            role="status"
            className="mb-5 flex items-center gap-2.5 rounded-[10px] border border-positive/30 bg-positive/10 px-3.5 py-3 text-xs text-foreground"
          >
            <CheckCircle2 className="h-4 w-4 shrink-0 text-positive" aria-hidden="true" />
            <span>{isId ? "Anda telah keluar dari sesi." : "You have been signed out."}</span>
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="mb-5 flex items-start gap-2.5 rounded-[10px] border border-destructive/40 bg-destructive/10 px-3.5 py-3 text-xs text-foreground"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-destructive" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        {needsVerification && (
          <div className="mb-5 space-y-2.5 rounded-[12px] border border-primary/25 bg-primary/[0.04] p-3.5">
            {resendStatus && (
              <div
                role="status"
                aria-live="polite"
                className="flex items-start gap-2 rounded-[8px] border border-positive/30 bg-positive/10 px-3 py-2 text-xs text-foreground"
              >
                <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-positive" aria-hidden="true" />
                <span>{resendStatus}</span>
              </div>
            )}
            <label htmlFor="login-otp" className="block text-xs font-medium text-foreground">
              {isId ? "Kode verifikasi 6 digit" : "6-digit verification code"}
            </label>
            <input
              id="login-otp"
              name="otp"
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={EMAIL_OTP_LENGTH}
              value={otp}
              onChange={(event) => {
                clearTimedError();
                clearResendStatus();
                setOtp(event.target.value.replace(/\D/g, "").slice(0, EMAIL_OTP_LENGTH));
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  void handleVerifyOtp();
                }
              }}
              placeholder="000000"
              className="h-11 w-full rounded-[10px] border border-border-strong/75 bg-input-bg px-3 text-center font-mono text-base tracking-[0.24em] text-foreground focus:border-primary focus:outline-none focus:ring-2 focus:ring-ring/20"
            />
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => void handleVerifyOtp()}
                disabled={verifying || normalizeEmailOtp(otp) === null}
                className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-[8px] bg-primary px-3 text-xs font-medium text-primary-foreground transition-colors hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-50"
              >
                {verifying && <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />}
                <span>
                  {verifying
                    ? isId
                      ? "Memeriksa..."
                      : "Checking..."
                    : isId
                      ? "Konfirmasi"
                      : "Verify code"}
                </span>
              </button>
              <button
                type="button"
                onClick={() => void handleResendVerification()}
                disabled={resending || !email.trim()}
                className="inline-flex h-8 cursor-pointer items-center rounded-[8px] border border-border bg-card px-3 text-xs font-medium text-foreground transition-colors hover:border-border-strong disabled:cursor-not-allowed disabled:opacity-50"
              >
                {resending
                  ? isId
                    ? "Mengirim..."
                    : "Sending..."
                  : isId
                    ? "Kirim ulang"
                    : "Resend code"}
              </button>
            </div>
          </div>
        )}

        <div className="space-y-4">
          <div>
            <label
              htmlFor="login-email"
              className="mb-1.5 block text-[13px] font-medium text-foreground"
            >
              {isId ? "Email" : "Email"}
            </label>
            <input
              id="login-email"
              name="email"
              type="email"
              autoComplete="email"
              autoCapitalize="none"
              spellCheck={false}
              required
              value={email}
              onChange={(e) => {
                if (error) setError(null);
                setEmail(e.target.value);
              }}
              placeholder="name@gmail.com"
              className={fieldClass}
            />
          </div>

          <div>
            <div className="mb-1.5 flex items-center justify-between gap-2">
              <label
                htmlFor="login-password"
                className="text-[13px] font-medium text-foreground"
              >
                {isId ? "Kata sandi" : "Password"}
              </label>
              <Link
                href="/reset-password"
                className="text-xs font-medium text-link underline-offset-2 hover:underline"
              >
                {isId ? "Lupa kata sandi?" : "Forgot password?"}
              </Link>
            </div>
            <div className="relative">
              <input
                id="login-password"
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                required
                value={password}
                onKeyDown={handlePasswordKeyCheck}
                onKeyUp={handlePasswordKeyCheck}
                onChange={(e) => {
                  setShowPasswordUpdated(false);
                  if (error) setError(null);
                  setPassword(e.target.value);
                }}
                placeholder="••••••••"
                className={`${fieldClass} pr-11`}
              />
              <button
                type="button"
                onClick={() => setShowPassword((prev) => !prev)}
                aria-pressed={showPassword}
                aria-label={
                  showPassword
                    ? isId
                      ? "Sembunyikan kata sandi"
                      : "Hide password"
                    : isId
                      ? "Tampilkan kata sandi"
                      : "Show password"
                }
                className="absolute right-2 top-1/2 flex h-7 w-7 -translate-y-1/2 cursor-pointer items-center justify-center rounded-[7px] text-subtle-foreground transition-colors hover:bg-muted/70 hover:text-foreground"
              >
                {showPassword ? (
                  <EyeOff className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <Eye className="h-4 w-4" aria-hidden="true" />
                )}
              </button>
            </div>
            {capsLockOn && (
              <p role="status" className="mt-1.5 text-[11px] font-medium text-warning">
                {isId ? "Caps Lock aktif" : "Caps Lock is on"}
              </p>
            )}
          </div>
        </div>

        <button
          type="submit"
          disabled={submitting || redirecting || !configured}
          className="tg-btn tg-btn-primary ct-btn-glow mt-5 flex min-h-11 w-full cursor-pointer disabled:cursor-not-allowed disabled:opacity-50"
        >
          {(submitting || redirecting) && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
          <span>
            {redirecting
              ? isId
                ? "Membuka workspace..."
                : "Opening workspace..."
              : submitting
                ? isId
                  ? "Sedang masuk..."
                  : "Signing in..."
                : isId
                  ? "Masuk"
                  : "Sign in"}
          </span>
        </button>

        <div className="mt-5 border-t border-border/75 pt-4 text-center text-xs text-muted-foreground">
          {isId ? "Belum punya akun? " : "Don't have an account? "}
          <Link href="/signup" className="font-medium text-link underline-offset-2 hover:underline">
            {isId ? "Daftar gratis" : "Sign up"}
          </Link>
        </div>
      </form>

      <div className="flex flex-wrap items-center justify-center gap-x-2.5 gap-y-1 text-[11.5px] text-subtle-foreground">
        <span>{isId ? "Login aman" : "Secure login"}</span>
        <span aria-hidden="true">·</span>
        <Link href="/playground" className="transition-colors hover:text-foreground">
          {isId ? "Coba Playground" : "Try Playground"}
        </Link>
        <span aria-hidden="true">·</span>
        <Link href="/terms#risk-disclosure" className="transition-colors hover:text-foreground">
          {isId ? "Risiko & Ketentuan" : "Risk disclosure"}
        </Link>
      </div>
    </div>
  );
}
