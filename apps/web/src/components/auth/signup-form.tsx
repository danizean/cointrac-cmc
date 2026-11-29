"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertCircle,
  CheckCircle2,
  Eye,
  EyeOff,
  Loader2,
  Mail,
} from "lucide-react";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { useAppPreferences } from "@/components/app-preferences";
import { CoinTracMark } from "@/components/site-header";
import {
  EMAIL_OTP_LENGTH,
  normalizeEmailOtp,
  passwordFailureCopy,
  validatePasswordStrength,
} from "@/lib/auth-redirect";
import { createSupabaseBrowserClient } from "@/lib/supabase/browser";

const OTP_NOTICE_MS = 4000;

type OtpNotice = { tone: "error" | "success"; message: string };

export function SignupForm({ configured }: { configured: boolean }) {
  const router = useRouter();
  const { locale } = useAppPreferences();
  const isId = locale === "id";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [capsLockOn, setCapsLockOn] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [redirecting, setRedirecting] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [resending, setResending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pendingEmail, setPendingEmail] = useState<string | null>(null);
  const [otp, setOtp] = useState("");
  const [otpNotice, setOtpNotice] = useState<OtpNotice | null>(null);
  const otpNoticeTimer = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (otpNoticeTimer.current !== null) window.clearTimeout(otpNoticeTimer.current);
    };
  }, []);

  function clearOtpNotice() {
    if (otpNoticeTimer.current !== null) {
      window.clearTimeout(otpNoticeTimer.current);
      otpNoticeTimer.current = null;
    }
    setOtpNotice(null);
  }

  function showOtpNotice(notice: OtpNotice) {
    if (otpNoticeTimer.current !== null) window.clearTimeout(otpNoticeTimer.current);
    setOtpNotice(notice);
    otpNoticeTimer.current = window.setTimeout(() => {
      setOtpNotice(null);
      otpNoticeTimer.current = null;
    }, OTP_NOTICE_MS);
  }

  function handlePasswordKeyCheck(event: KeyboardEvent<HTMLInputElement>) {
    if (typeof event.getModifierState === "function") {
      setCapsLockOn(event.getModifierState("CapsLock"));
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    clearOtpNotice();

    const normalizedEmail = email.trim().toLowerCase();
    if (!normalizedEmail || !normalizedEmail.includes("@")) {
      setError(isId ? "Masukkan alamat email yang valid." : "Enter a valid email address.");
      return;
    }

    const strength = validatePasswordStrength(password);
    if (!strength.valid) {
      setError(passwordFailureCopy(strength.code, isId));
      return;
    }

    if (password !== confirmPassword) {
      setError(isId ? "Konfirmasi kata sandi tidak cocok." : "Passwords do not match.");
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
      const redirectTo = `${window.location.origin}/auth/callback?next=/app`;
      // Security: Never submit plan, role, or entitlement claims in user_metadata.
      const { data, error: signUpError } = await supabase.auth.signUp({
        email: normalizedEmail,
        password,
        options: {
          emailRedirectTo: redirectTo,
        },
      });

      if (signUpError) {
        const lower = signUpError.message.toLowerCase();
        if (lower.includes("rate limit") || signUpError.status === 429) {
          setError(
            isId
              ? "Terlalu banyak percobaan pendaftaran. Mohon tunggu beberapa menit."
              : "Too many signup attempts. Please wait a few minutes and try again.",
          );
        } else if (
          lower.includes("already registered") ||
          lower.includes("already exists")
        ) {
          setError(
            isId
              ? "Akun dengan email ini sudah terdaftar. Silakan masuk atau reset kata sandi."
              : "An account with this email already exists. Sign in or reset your password.",
          );
        } else {
          setError(
            isId
              ? "Pendaftaran belum bisa diselesaikan. Coba lagi sebentar lagi."
              : "The account could not be created. Please try again in a moment.",
          );
        }
        return;
      }

      if (
        data.user &&
        Array.isArray(data.user.identities) &&
        data.user.identities.length === 0
      ) {
        setError(
          isId
            ? "Akun dengan email ini sudah terdaftar. Silakan masuk atau reset kata sandi."
            : "An account with this email already exists. Sign in or reset your password.",
        );
        return;
      }

      if (data.session) {
        didNavigate = true;
        setRedirecting(true);
        router.replace("/app");
        return;
      }

      setOtp("");
      setPendingEmail(normalizedEmail);
    } finally {
      if (!didNavigate) setSubmitting(false);
    }
  }

  async function handleVerify(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!pendingEmail) return;
    clearOtpNotice();
    const token = normalizeEmailOtp(otp);
    if (!token) {
      showOtpNotice({
        tone: "error",
        message: isId ? "Masukkan kode 6 digit dari email." : "Enter the 6-digit code from the email.",
      });
      return;
    }
    const supabase = createSupabaseBrowserClient();
    if (!supabase) {
      showOtpNotice({
        tone: "error",
        message: isId
          ? "Layanan autentikasi belum dikonfigurasi untuk environment ini."
          : "Authentication service is not configured for this environment.",
      });
      return;
    }
    let didNavigate = false;
    setVerifying(true);
    try {
      const { error: verifyError } = await supabase.auth.verifyOtp({
        email: pendingEmail,
        token,
        type: "signup",
      });
      if (verifyError) {
        const lower = verifyError.message.toLowerCase();
        if (lower.includes("rate limit") || verifyError.status === 429) {
          showOtpNotice({
            tone: "error",
            message: isId
              ? "Terlalu banyak percobaan. Mohon tunggu beberapa menit."
              : "Too many attempts. Please wait a few minutes.",
          });
        } else if (lower.includes("expired") || lower.includes("invalid")) {
          showOtpNotice({
            tone: "error",
            message: isId
              ? "Kode tidak valid atau sudah kedaluwarsa. Kirim ulang kode, lalu coba lagi."
              : "That code is invalid or expired. Send a new code and try again.",
          });
        } else {
          showOtpNotice({
            tone: "error",
            message: isId
              ? "Kode belum bisa dikonfirmasi. Coba lagi atau buka tautan di email."
              : "The code could not be confirmed. Try again or open the link in the email.",
          });
        }
        return;
      }
      didNavigate = true;
      setRedirecting(true);
      router.replace("/app");
    } finally {
      if (!didNavigate) setVerifying(false);
    }
  }

  async function handleResend() {
    if (!pendingEmail || resending) return;
    clearOtpNotice();
    const supabase = createSupabaseBrowserClient();
    if (!supabase) return;
    setResending(true);
    try {
      const { error: resendError } = await supabase.auth.resend({
        type: "signup",
        email: pendingEmail,
        options: {
          emailRedirectTo: `${window.location.origin}/auth/callback?next=/app`,
        },
      });
      if (resendError) {
        showOtpNotice({
          tone: "error",
          message:
            resendError.status === 429
              ? isId
                ? "Mohon tunggu sebelum meminta email verifikasi lagi."
                : "Please wait before requesting another verification email."
              : resendError.message,
        });
        return;
      }
      setOtp("");
      showOtpNotice({
        tone: "success",
        message: isId
          ? "Kode baru terkirim. Periksa kotak masuk atau folder spam Anda."
          : "A new code was sent. Check your inbox and spam folder.",
      });
    } finally {
      setResending(false);
    }
  }

  const fieldClass =
    "h-11 w-full rounded-[10px] border border-border-strong/75 bg-input-bg px-3.5 text-sm text-foreground placeholder:text-subtle-foreground transition-[border-color,box-shadow] hover:border-border-strong focus:border-primary focus:outline-none focus:ring-2 focus:ring-ring/20";

  const hasLength = password.length >= 12 && password.length <= 128;
  const hasUpper = /[A-Z]/.test(password);
  const hasLower = /[a-z]/.test(password);
  const hasDigit = /\d/.test(password);
  const confirmMismatch =
    confirmPassword.length > 0 && password !== confirmPassword;

  if (pendingEmail) {
    return (
      <div className="ct-enter space-y-6">
        <div className="space-y-2 text-center">
          <div className="mx-auto mb-3 flex h-10 w-10 items-center justify-center rounded-[12px] border border-positive/30 bg-positive/10 text-positive shadow-sm">
            <Mail className="h-5 w-5" aria-hidden="true" />
          </div>
          <h1 className="text-[23px] font-semibold tracking-[-0.025em] text-foreground sm:text-[26px]">
            {isId ? "Verifikasi email Anda" : "Check your email"}
          </h1>
          <p className="text-sm leading-relaxed text-muted-foreground">
            {isId ? "Kode 6 digit dikirim ke " : "We sent a 6-digit code to "}
            <span className="font-mono text-foreground">{pendingEmail}</span>.{" "}
            {isId
              ? "Tautan di email juga dapat membuka akun Anda."
              : "You can also click the link in that email."}
          </p>
        </div>

        <div className="ct-surface-featured relative overflow-hidden rounded-[16px] p-6 sm:p-7">
          {(verifying || redirecting) && (
            <div aria-hidden="true" className="absolute inset-x-0 top-0 h-0.5 overflow-hidden bg-muted">
              <div className="ct-progress-bar h-full w-2/5 bg-primary" />
            </div>
          )}
          {otpNotice && (
            <div
              role={otpNotice.tone === "error" ? "alert" : "status"}
              aria-live="polite"
              className={
                otpNotice.tone === "error"
                  ? "mb-5 flex items-start gap-2.5 rounded-[10px] border border-destructive/40 bg-destructive/10 px-3.5 py-3 text-xs text-foreground"
                  : "mb-5 flex items-start gap-2.5 rounded-[10px] border border-positive/30 bg-positive/10 px-3.5 py-3 text-xs text-foreground"
              }
            >
              {otpNotice.tone === "error" ? (
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-destructive" aria-hidden="true" />
              ) : (
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-positive" aria-hidden="true" />
              )}
              <span>{otpNotice.message}</span>
            </div>
          )}

          <form onSubmit={handleVerify} className="space-y-4" noValidate>
            <div>
              <label htmlFor="signup-otp" className="mb-1.5 block text-[13px] font-medium text-foreground">
                {isId ? "Kode verifikasi" : "Verification code"}
              </label>
              <input
                id="signup-otp"
                name="otp"
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                autoFocus
                maxLength={EMAIL_OTP_LENGTH}
                required
                value={otp}
                onChange={(event) => {
                  clearOtpNotice();
                  setOtp(event.target.value.replace(/\D/g, "").slice(0, EMAIL_OTP_LENGTH));
                }}
                placeholder="000000"
                className="h-11 w-full rounded-[10px] border border-border-strong/75 bg-input-bg px-3.5 text-center font-mono text-lg tracking-[0.26em] text-foreground placeholder:text-subtle-foreground transition-[border-color,box-shadow] focus:border-primary focus:outline-none focus:ring-2 focus:ring-ring/20"
              />
            </div>

            <button
              type="submit"
              disabled={verifying || redirecting || normalizeEmailOtp(otp) === null}
              className="tg-btn tg-btn-primary ct-btn-glow flex min-h-11 w-full cursor-pointer disabled:cursor-not-allowed disabled:opacity-50"
            >
              {(verifying || redirecting) && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
              <span>
                {redirecting
                  ? isId
                    ? "Membuka workspace..."
                    : "Opening workspace..."
                  : verifying
                    ? isId
                      ? "Memeriksa kode..."
                      : "Verifying..."
                    : isId
                      ? "Konfirmasi & Masuk"
                      : "Verify & continue"}
              </span>
            </button>
          </form>

          <div className="mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-border/75 pt-4 text-xs">
            <button
              type="button"
              onClick={() => void handleResend()}
              disabled={resending}
              className="cursor-pointer font-medium text-foreground underline-offset-2 transition-colors hover:text-link hover:underline disabled:cursor-not-allowed disabled:opacity-50"
            >
              {resending
                ? isId
                  ? "Mengirim ulang..."
                  : "Sending..."
                : isId
                  ? "Kirim ulang kode"
                  : "Resend code"}
            </button>
            <Link href="/login" className="font-medium text-link underline-offset-2 hover:underline">
              {isId ? "Kembali ke masuk" : "Back to sign in"}
            </Link>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="ct-enter space-y-6">
      <div className="space-y-2 text-center">
        <CoinTracMark className="mx-auto mb-3 h-9 w-9 shadow-sm" />
        <h1 className="text-[23px] font-semibold tracking-[-0.025em] text-foreground sm:text-[26px]">
          {isId ? "Buat akun CoinTrac" : "Create your account"}
        </h1>
        <p className="text-sm text-muted-foreground">
          {isId
            ? "Mulai gunakan CoinTrac Intelligence secara gratis."
            : "Start using CoinTrac Intelligence for free."}
        </p>
      </div>

      <form
        onSubmit={handleSubmit}
        className="ct-surface-featured relative overflow-hidden rounded-[16px] p-6 sm:p-7"
        noValidate
      >
        {(submitting || redirecting) && (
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
            <span>
              {isId
                ? "Layanan autentikasi belum dikonfigurasi untuk environment ini."
                : "Authentication service is not configured for this environment."}
            </span>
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

        <div className="space-y-4">
          <div>
            <label
              htmlFor="signup-email"
              className="mb-1.5 block text-[13px] font-medium text-foreground"
            >
              {isId ? "Email" : "Email"}
            </label>
            <input
              id="signup-email"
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
            <label
              htmlFor="signup-password"
              className="mb-1.5 block text-[13px] font-medium text-foreground"
            >
              {isId ? "Kata sandi" : "Password"}
            </label>
            <div className="relative">
              <input
                id="signup-password"
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete="new-password"
                required
                minLength={12}
                value={password}
                onKeyDown={handlePasswordKeyCheck}
                onKeyUp={handlePasswordKeyCheck}
                onChange={(e) => {
                  if (error) setError(null);
                  setPassword(e.target.value);
                }}
                placeholder="••••••••••••"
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
            <p className="mt-1.5 flex flex-wrap items-center gap-x-2 text-[11px] text-subtle-foreground">
              <span className={password.length > 0 && hasLength ? "text-positive" : undefined}>
                {isId ? "12+ karakter" : "12+ chars"}
              </span>
              <span aria-hidden="true">·</span>
              <span className={password.length > 0 && hasUpper ? "text-positive" : undefined}>
                A–Z
              </span>
              <span aria-hidden="true">·</span>
              <span className={password.length > 0 && hasLower ? "text-positive" : undefined}>
                a–z
              </span>
              <span aria-hidden="true">·</span>
              <span className={password.length > 0 && hasDigit ? "text-positive" : undefined}>
                0–9
              </span>
            </p>
            {capsLockOn && (
              <p role="status" className="mt-1 text-[11px] font-medium text-warning">
                {isId ? "Caps Lock aktif" : "Caps Lock is on"}
              </p>
            )}
          </div>

          <div>
            <label
              htmlFor="signup-confirm-password"
              className="mb-1.5 block text-[13px] font-medium text-foreground"
            >
              {isId ? "Konfirmasi kata sandi" : "Confirm password"}
            </label>
            <div className="relative">
              <input
                id="signup-confirm-password"
                name="confirmPassword"
                type={showConfirm ? "text" : "password"}
                autoComplete="new-password"
                required
                minLength={12}
                value={confirmPassword}
                onChange={(e) => {
                  if (error) setError(null);
                  setConfirmPassword(e.target.value);
                }}
                placeholder="••••••••••••"
                className={`${fieldClass} pr-11`}
              />
              <button
                type="button"
                onClick={() => setShowConfirm((prev) => !prev)}
                aria-pressed={showConfirm}
                aria-label={
                  showConfirm
                    ? isId
                      ? "Sembunyikan konfirmasi"
                      : "Hide confirmation password"
                    : isId
                      ? "Tampilkan konfirmasi"
                      : "Show confirmation password"
                }
                className="absolute right-2 top-1/2 flex h-7 w-7 -translate-y-1/2 cursor-pointer items-center justify-center rounded-[7px] text-subtle-foreground transition-colors hover:bg-muted/70 hover:text-foreground"
              >
                {showConfirm ? (
                  <EyeOff className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <Eye className="h-4 w-4" aria-hidden="true" />
                )}
              </button>
            </div>
            {confirmMismatch && (
              <p className="mt-1.5 text-[11px] text-destructive">
                {isId ? "Kata sandi belum cocok." : "Passwords do not match yet."}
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
                  ? "Membuat akun..."
                  : "Creating account..."
                : isId
                  ? "Buat akun"
                  : "Create account"}
          </span>
        </button>

        <div className="mt-5 border-t border-border/75 pt-4 text-center text-xs text-muted-foreground">
          {isId ? "Sudah punya akun? " : "Already have an account? "}
          <Link href="/login" className="font-medium text-link underline-offset-2 hover:underline">
            {isId ? "Masuk" : "Sign in"}
          </Link>
        </div>
      </form>

      <div className="flex flex-wrap items-center justify-center gap-x-2.5 gap-y-1 text-[11.5px] text-subtle-foreground">
        <span>{isId ? "Akun gratis" : "Free workspace"}</span>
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
