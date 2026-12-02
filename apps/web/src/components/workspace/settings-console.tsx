"use client";

import { Check, Copy, Globe, LogOut, Moon, RefreshCw, ShieldCheck, Sun, User } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useAppPreferences } from "@/components/app-preferences";
import { StatusIndicator } from "@/components/status-badges";
import {
  Button,
  Card,
  ErrorNotice,
  Input,
  PageHeader,
  Skeleton,
} from "@/components/ui/primitives";
import { useToast } from "@/components/ui/toast";
import {
  fetchMyProfile,
  updateMyDisplayName,
  type AuthProfilePayload,
} from "@/lib/control-plane-api";
import { CONTROL_PLANE_FRESH_MS } from "@/lib/control-plane-prefetch";
import { deskCacheFresh, useDeskCache, writeDeskCache } from "@/lib/desk-cache";

const PROFILE_CACHE_KEY = "control-plane:profile";

function formatUtcTimestamp(iso: string | null | undefined, unavailableLabel: string): string {
  if (!iso) return unavailableLabel;
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toISOString().replace("T", " ").slice(0, 19) + " UTC";
}

export function SettingsConsole() {
  const { locale, setLocale, theme, setTheme } = useAppPreferences();
  const isId = locale === "id";
  const { pushToast } = useToast();
  const cachedProfile = useDeskCache<AuthProfilePayload>(PROFILE_CACHE_KEY);

  const [liveProfile, setLiveProfile] = useState<AuthProfilePayload | null>(null);
  const [displayNameDraft, setDisplayNameDraft] = useState<string | null>(null);
  const [initialFetchDone, setInitialFetchDone] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState<{ status: number; message: string } | null>(null);

  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState(false);

  const mountedRef = useRef(true);
  const seqRef = useRef(0);
  const initializedRef = useRef(false);

  const profile = liveProfile ?? cachedProfile?.value ?? null;
  const displayName = displayNameDraft ?? profile?.display_name ?? "";
  const loading = !initialFetchDone && profile === null;

  const loadProfile = useCallback(
    async (isManual: boolean) => {
      const seq = ++seqRef.current;
      if (isManual) setRefreshing(true);
      setLoadError(null);

      const res = await fetchMyProfile();
      if (!mountedRef.current || seqRef.current !== seq) return;
      setInitialFetchDone(true);
      setRefreshing(false);
      if (!res.ok) {
        setLoadError({ status: res.status, message: res.message });
        if (isManual) {
          pushToast(res.message, "error");
        }
        return;
      }
      setLiveProfile(res.data);
      writeDeskCache(PROFILE_CACHE_KEY, res.data);
      if (isManual) {
        pushToast(isId ? "Profil akun diperbarui." : "Account profile refreshed.", "info");
      }
    },
    [isId, pushToast],
  );

  useEffect(() => {
    mountedRef.current = true;
    if (!initializedRef.current) {
      initializedRef.current = true;
      if (deskCacheFresh(PROFILE_CACHE_KEY, CONTROL_PLANE_FRESH_MS)) {
        void Promise.resolve().then(() => {
          if (mountedRef.current) setInitialFetchDone(true);
        });
      } else {
        void Promise.resolve().then(() => void loadProfile(false));
      }
    }
    return () => {
      mountedRef.current = false;
    };
  }, [loadProfile]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;
    setSaveError(null);

    const cleaned = displayName.trim();
    if (!cleaned) {
      setSaveError(
        isId ? "Nama tampilan tidak boleh kosong." : "Display name cannot be empty.",
      );
      return;
    }
    if (cleaned.length > 80) {
      setSaveError(
        isId
          ? "Nama tampilan maksimal 80 karakter."
          : "Display name must be 80 characters or fewer.",
      );
      return;
    }

    setSaving(true);
    const res = await updateMyDisplayName(cleaned);
    if (!mountedRef.current) return;
    setSaving(false);

    if (!res.ok) {
      setSaveError(res.message);
      pushToast(res.message, "error");
      return;
    }

    setLiveProfile(res.data);
    writeDeskCache(PROFILE_CACHE_KEY, res.data);
    setDisplayNameDraft(null);
    pushToast(isId ? "Nama tampilan diperbarui." : "Display name updated.", "success");
  }

  async function handleCopyUserId() {
    if (!profile?.user_id) return;
    try {
      await navigator.clipboard.writeText(profile.user_id);
      setCopiedId(true);
      pushToast(isId ? "ID akun disalin." : "Account identifier copied.", "success");
      window.setTimeout(() => {
        if (mountedRef.current) setCopiedId(false);
      }, 2000);
    } catch {
      pushToast(
        isId ? "Akses clipboard diblokir browser." : "Clipboard access unavailable.",
        "error",
      );
    }
  }

  const unchanged = (profile?.display_name ?? "").trim() === displayName.trim();

  return (
    <div className="space-y-6 sm:space-y-8">
      <PageHeader
        title={isId ? "Pengaturan Akun" : "Settings"}
        description={
          isId
            ? "Kelola profil akun, preferensi bahasa, tampilan, dan sesi login CoinTrac Anda."
            : "Manage your CoinTrac account, appearance, language preferences, and session."
        }
        actions={
          <Button
            variant="secondary"
            size="md"
            loading={refreshing}
            onClick={() => void loadProfile(true)}
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            <span>{isId ? "Muat ulang" : "Refresh"}</span>
          </Button>
        }
      />

      {loadError ? (
        <ErrorNotice
          status={loadError.status}
          message={loadError.message}
          onRetry={() => void loadProfile(true)}
        />
      ) : null}

      <div className="grid gap-5 sm:gap-6 lg:grid-cols-3">
        {/* Profile & Preferences Column */}
        <div className="space-y-5 sm:space-y-6 lg:col-span-2">
          <Card className="ct-surface-featured space-y-5 p-4 sm:p-5">
            <div className="flex items-center gap-2 border-b border-border pb-3.5">
              <User className="h-4 w-4 text-link" aria-hidden="true" />
              <h2 className="text-base font-semibold text-foreground">
                {isId ? "Profil" : "Profile"}
              </h2>
            </div>

            {loading ? (
              <div className="space-y-4">
                <Skeleton className="h-14 w-full" />
                <Skeleton className="h-14 w-full" />
                <Skeleton className="h-10 w-36" />
              </div>
            ) : (
              <form onSubmit={handleSubmit} className="space-y-4" noValidate>
                <Input
                  id="settings-email"
                  type="email"
                  label={isId ? "Alamat email terverifikasi" : "Verified email address"}
                  className="text-base sm:text-sm"
                  value={profile?.email ?? (isId ? "Tidak tersedia" : "Unavailable")}
                  readOnly
                  disabled
                  helper={
                    isId
                      ? "Alamat email dikelola oleh penyedia autentikasi Anda."
                      : "Email address is managed by your authentication provider."
                  }
                />

                <Input
                  id="settings-display-name"
                  type="text"
                  label={isId ? "Nama tampilan" : "Display name"}
                  maxLength={80}
                  disabled={saving || Boolean(loadError && !profile)}
                  className="text-base sm:text-sm"
                  value={displayName}
                  onChange={(e) => {
                    setDisplayNameDraft(e.target.value);
                    if (saveError) setSaveError(null);
                  }}
                  placeholder={isId ? "Nama atau panggilan Anda" : "Your name or handle"}
                  helper={
                    isId
                      ? "1 hingga 80 karakter untuk nama tampilan akun Anda."
                      : "1 to 80 characters for your account display name."
                  }
                  error={saveError}
                />

                <div className="flex flex-col gap-3 pt-1 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
                  <p className="text-xs text-subtle-foreground">
                    {isId
                      ? "Tier paket, peran, dan status verifikasi dikelola oleh server."
                      : "Account tier, role, and verification status are server-managed."}
                  </p>
                  <Button
                    type="submit"
                    variant="primary"
                    size="md"
                    loading={saving}
                    disabled={Boolean(loadError && !profile) || unchanged}
                    className="ct-btn-glow w-full sm:w-auto"
                  >
                    <span>
                      {saving
                        ? isId
                          ? "Menyimpan..."
                          : "Saving..."
                        : isId
                          ? "Simpan perubahan"
                          : "Save changes"}
                    </span>
                  </Button>
                </div>
              </form>
            )}
          </Card>

          <Card className="space-y-4 p-4 sm:p-5">
            <div className="flex items-center gap-2 border-b border-border pb-3.5">
              <Globe className="h-4 w-4 text-link" aria-hidden="true" />
              <h2 className="text-base font-semibold text-foreground">
                {isId ? "Preferensi Workspace" : "Workspace Preferences"}
              </h2>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-xs text-muted-foreground">
                {isId
                  ? "Pilih bahasa tampilan untuk seluruh workspace dan alat analisis."
                  : "Choose the display language across the workspace and intelligence desks."}
              </p>
              <div
                role="group"
                aria-label={isId ? "Bahasa antarmuka" : "Interface language"}
                className="inline-flex h-10 items-center rounded-full border border-border bg-card/80 p-0.5 sm:h-9"
              >
                {(
                  [
                    { id: "en", label: "English" },
                    { id: "id", label: "Bahasa Indonesia" },
                  ] as const
                ).map((opt) => {
                  const active = locale === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      aria-pressed={active}
                      onClick={() => setLocale(opt.id)}
                      className={`min-h-8 cursor-pointer rounded-full px-3.5 font-mono text-[11px] font-semibold transition-colors sm:min-h-7 ${
                        active
                          ? "bg-primary text-white shadow-sm"
                          : "text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      {opt.label}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border/70 pt-3.5">
              <p className="text-xs text-muted-foreground">
                {isId
                  ? "Sesuaikan tema warna gelap atau terang."
                  : "Switch between dark and light surface contrast."}
              </p>
              <div
                role="group"
                aria-label={isId ? "Tema tampilan" : "Appearance theme"}
                className="inline-flex h-10 items-center rounded-full border border-border bg-card/80 p-0.5 sm:h-9"
              >
                {(
                  [
                    { id: "dark", label: isId ? "Gelap" : "Dark", icon: Moon },
                    { id: "light", label: isId ? "Terang" : "Light", icon: Sun },
                  ] as const
                ).map((opt) => {
                  const active = theme === opt.id;
                  const Icon = opt.icon;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      aria-pressed={active}
                      onClick={() => setTheme(opt.id)}
                      className={`inline-flex min-h-8 cursor-pointer items-center gap-1.5 rounded-full px-3.5 font-mono text-[11px] font-semibold transition-colors sm:min-h-7 ${
                        active
                          ? "bg-primary text-white shadow-sm"
                          : "text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      <Icon className="h-3 w-3" aria-hidden="true" />
                      <span>{opt.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          </Card>
        </div>

        {/* Account Information & Session */}
        <div className="space-y-5 sm:space-y-6">
          <Card className="space-y-4 p-4 sm:p-5">
            <div className="flex items-center gap-2 border-b border-border pb-3">
              <ShieldCheck className="h-4 w-4 text-link" aria-hidden="true" />
              <h2 className="text-base font-semibold text-foreground">
                {isId ? "Informasi Akun" : "Account information"}
              </h2>
            </div>

            {loading ? (
              <div className="space-y-3">
                <Skeleton className="h-7 w-full" />
                <Skeleton className="h-7 w-full" />
                <Skeleton className="h-7 w-full" />
              </div>
            ) : (
              <dl className="space-y-3 text-xs">
                <div className="flex items-center justify-between gap-2 border-b border-border pb-2.5">
                  <dt className="text-muted-foreground">
                    {isId ? "Status email" : "Email status"}
                  </dt>
                  <dd>
                    {profile ? (
                      profile.email_verified ? (
                        <StatusIndicator state="CONNECTED" label="VERIFIED" />
                      ) : (
                        <StatusIndicator state="UNVERIFIED" />
                      )
                    ) : (
                      <span className="font-mono text-subtle-foreground">—</span>
                    )}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-2 border-b border-border pb-2.5">
                  <dt className="text-muted-foreground">
                    {isId ? "Tier paket" : "Plan tier"}
                  </dt>
                  <dd className="font-mono font-semibold uppercase text-foreground">
                    {profile?.base_plan_code ?? "—"}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-2 border-b border-border pb-2.5">
                  <dt className="text-muted-foreground">
                    {isId ? "Status akun" : "Account status"}
                  </dt>
                  <dd className="font-mono font-semibold text-foreground">
                    {profile?.account_status ?? "—"}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-2 border-b border-border pb-2.5">
                  <dt className="text-muted-foreground">
                    {isId ? "Akun dibuat" : "Account created"}
                  </dt>
                  <dd className="font-mono text-muted-foreground">
                    {formatUtcTimestamp(
                      profile?.created_at,
                      isId ? "Tidak tersedia" : "Unavailable",
                    )}
                  </dd>
                </div>
                <div className="space-y-1.5">
                  <dt className="text-muted-foreground">User ID</dt>
                  <dd className="flex items-center justify-between gap-2 rounded-[8px] border border-border bg-background/60 px-2.5 py-1.5">
                    <span className="min-w-0 truncate font-mono text-[11px] text-foreground">
                      {profile?.user_id ?? "—"}
                    </span>
                    {profile?.user_id ? (
                      <button
                        type="button"
                        onClick={() => void handleCopyUserId()}
                        aria-label={isId ? "Salin User ID" : "Copy user ID"}
                        className="flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-[6px] text-subtle-foreground hover:bg-muted hover:text-foreground sm:h-7 sm:w-7"
                      >
                        {copiedId ? (
                          <Check className="h-3.5 w-3.5 text-positive" aria-hidden="true" />
                        ) : (
                          <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                        )}
                      </button>
                    ) : null}
                  </dd>
                </div>
              </dl>
            )}
          </Card>

          <Card className="space-y-3 p-4 sm:p-5">
            <h2 className="text-base font-semibold text-foreground">
              {isId ? "Sesi Login" : "Session"}
            </h2>
            <p className="text-xs leading-relaxed text-muted-foreground">
              {isId ? "Masuk sebagai " : "Signed in as "}
              <span className="break-all font-mono text-foreground">
                {profile?.email ?? (isId ? "akun terverifikasi" : "verified account")}
              </span>
              {isId
                ? ". Keluar akan langsung menghapus cookie sesi browser Anda."
                : ". Signing out clears your browser session cookies immediately."}
            </p>
            <form action="/auth/signout" method="post" className="pt-1">
              <Button type="submit" variant="danger" size="md" className="w-full">
                <LogOut className="h-4 w-4" aria-hidden="true" />
                <span>{isId ? "Keluar" : "Sign out"}</span>
              </Button>
            </form>
          </Card>
        </div>
      </div>
    </div>
  );
}
