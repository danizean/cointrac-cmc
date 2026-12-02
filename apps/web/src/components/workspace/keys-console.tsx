"use client";

import {
  AlertTriangle,
  ArrowRight,
  Check,
  Copy,
  KeyRound,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useAppPreferences } from "@/components/app-preferences";
import { StatusIndicator } from "@/components/status-badges";
import {
  Button,
  Card,
  EmptyState,
  ErrorNotice,
  InfoTip,
  Input,
  PageHeader,
  SectionHeader,
  Skeleton,
} from "@/components/ui/primitives";
import { ConfirmDialog, Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toast";
import {
  createApiKey,
  fetchApiKeys,
  revokeApiKey,
  type ApiKeySummary,
  type ListKeysPayload,
} from "@/lib/control-plane-api";
import { CONTROL_PLANE_FRESH_MS } from "@/lib/control-plane-prefetch";
import { deskCacheFresh, useDeskCache, writeDeskCache } from "@/lib/desk-cache";

const KEYS_CACHE_KEY = "control-plane:keys";

function formatTimestamp(iso: string | null): string {
  if (!iso) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toISOString().replace("T", " ").slice(0, 19) + " UTC";
}

const QUICK_KEY_NAMES = [
  "Antigravity Local",
  "Cursor Workstation",
  "Claude Desktop",
  "Backend Service",
] as const;

export function KeysConsole() {
  const { locale } = useAppPreferences();
  const isId = locale === "id";
  const { pushToast } = useToast();
  const cached = useDeskCache<ListKeysPayload>(KEYS_CACHE_KEY);

  const [livePayload, setLivePayload] = useState<ListKeysPayload | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [initialFetchDone, setInitialFetchDone] = useState(false);
  const [loadError, setLoadError] = useState<{ status: number; message: string } | null>(null);
  const [showRevoked, setShowRevoked] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  // Create key modal state
  const [createOpen, setCreateOpen] = useState(false);
  const [label, setLabel] = useState("");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  // Copy-once secret reveal modal (kept strictly in React state; never persisted to browser storage)
  const [revealedSecret, setRevealedSecret] = useState<string | null>(null);
  const [revealedLabel, setRevealedLabel] = useState("");
  const [copied, setCopied] = useState(false);
  const [acknowledged, setAcknowledged] = useState(false);

  // Revoke confirmation modal state
  const [revokeTarget, setRevokeTarget] = useState<ApiKeySummary | null>(null);
  const [revoking, setRevoking] = useState(false);
  const [revokeError, setRevokeError] = useState<string | null>(null);

  const mountedRef = useRef(true);
  const seqRef = useRef(0);
  const initializedRef = useRef(false);

  const resolvedPayload = livePayload ?? cached?.value ?? null;
  const keys = useMemo(() => resolvedPayload?.keys ?? [], [resolvedPayload]);
  const activeCount = resolvedPayload?.active_count ?? 0;
  const maxKeys = resolvedPayload?.max_active_keys ?? 5;
  const loading = !initialFetchDone && resolvedPayload === null;

  const applyPayload = useCallback((payload: ListKeysPayload) => {
    setLivePayload(payload);
    writeDeskCache(KEYS_CACHE_KEY, payload);
  }, []);

  const loadKeys = useCallback(
    async (isManual: boolean) => {
      const seq = ++seqRef.current;
      if (isManual) {
        setRefreshing(true);
      }
      setLoadError(null);
      const res = await fetchApiKeys();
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
      applyPayload(res.data);
      if (isManual) {
        pushToast(isId ? "Daftar kunci API diperbarui." : "API key list refreshed.", "info");
      }
    },
    [applyPayload, isId, pushToast],
  );

  useEffect(() => {
    mountedRef.current = true;
    if (!initializedRef.current) {
      initializedRef.current = true;
      if (deskCacheFresh(KEYS_CACHE_KEY, CONTROL_PLANE_FRESH_MS)) {
        void Promise.resolve().then(() => {
          if (mountedRef.current) setInitialFetchDone(true);
        });
      } else {
        void Promise.resolve().then(() => void loadKeys(false));
      }
    }
    return () => {
      mountedRef.current = false;
    };
  }, [loadKeys]);

  const activeKeys = useMemo(
    () => keys.filter((k) => k.is_active && k.revoked_at === null),
    [keys],
  );

  const revokedKeys = useMemo(
    () => keys.filter((k) => !k.is_active || k.revoked_at !== null),
    [keys],
  );

  const displayedKeys = showRevoked ? keys : activeKeys;

  const rateLimitPerMin = useMemo(() => {
    return activeKeys[0]?.rate_limit_per_min ?? keys[0]?.rate_limit_per_min ?? null;
  }, [activeKeys, keys]);

  async function handleCopyMasked(item: ApiKeySummary) {
    try {
      await navigator.clipboard.writeText(item.masked_key);
      setCopiedId(item.id);
      setTimeout(() => {
        if (mountedRef.current) {
          setCopiedId((prev) => (prev === item.id ? null : prev));
        }
      }, 1500);
    } catch {
      pushToast(
        isId ? "Akses clipboard diblokir browser." : "Clipboard access unavailable.",
        "error",
      );
    }
  }

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (creating) return;
    setCreateError(null);
    const cleaned = label.trim();
    if (!cleaned) {
      setCreateError(
        isId
          ? "Masukkan nama deskriptif untuk kunci API ini."
          : "Enter a descriptive name for this API key.",
      );
      return;
    }
    if (cleaned.length > 64) {
      setCreateError(
        isId
          ? "Nama kunci API maksimal 64 karakter."
          : "API key name must be 64 characters or fewer.",
      );
      return;
    }

    setCreating(true);
    const res = await createApiKey(cleaned);
    if (!mountedRef.current) return;
    setCreating(false);
    if (!res.ok) {
      setCreateError(res.message);
      return;
    }

    setLabel("");
    setCreateOpen(false);
    setRevealedSecret(res.data.api_key);
    setRevealedLabel(res.data.key.label);
    setCopied(false);
    setAcknowledged(false);
    pushToast(
      isId
        ? `Kunci API "${res.data.key.label}" dibuat. Segera salin secret Anda.`
        : `Created API key "${res.data.key.label}". Copy the secret now.`,
      "success",
    );

    const listRes = await fetchApiKeys();
    if (!mountedRef.current) return;
    if (listRes.ok) {
      applyPayload(listRes.data);
    } else {
      applyPayload({
        keys: [res.data.key, ...keys],
        active_count: activeCount + 1,
        max_active_keys: maxKeys,
      });
    }
  }

  async function handleCopySecret() {
    if (!revealedSecret) return;
    try {
      await navigator.clipboard.writeText(revealedSecret);
      setCopied(true);
      pushToast(
        isId ? "Kunci API disalin ke clipboard." : "API key copied to clipboard.",
        "success",
      );
    } catch {
      setCopied(false);
      pushToast(
        isId
          ? "Akses clipboard tidak tersedia. Salin kunci secara manual."
          : "Clipboard access unavailable. Select and copy the key manually.",
        "error",
      );
    }
  }

  function closeRevealModal() {
    if (!acknowledged) return;
    setRevealedSecret(null);
    setRevealedLabel("");
    setCopied(false);
    setAcknowledged(false);
  }

  async function handleConfirmRevoke() {
    if (!revokeTarget || revoking) return;
    setRevoking(true);
    setRevokeError(null);
    const targetLabel = revokeTarget.label;
    const res = await revokeApiKey(revokeTarget.id);
    if (!mountedRef.current) return;
    setRevoking(false);
    if (!res.ok) {
      setRevokeError(res.message);
      return;
    }
    setRevokeTarget(null);
    pushToast(
      isId
        ? `Kunci API "${targetLabel}" dicabut.`
        : `Revoked API key "${targetLabel}".`,
      "success",
    );

    const listRes = await fetchApiKeys();
    if (!mountedRef.current) return;
    if (listRes.ok) {
      applyPayload(listRes.data);
    } else {
      applyPayload({
        keys: keys.map((k) => (k.id === res.data.key.id ? res.data.key : k)),
        active_count: Math.max(0, activeCount - 1),
        max_active_keys: maxKeys,
      });
    }
  }

  const limitReached = activeCount >= maxKeys;

  return (
    <div className="space-y-6 sm:space-y-8">
      <PageHeader
        title={isId ? "Kunci API" : "API Keys"}
        description={
          isId
            ? "Buat dan kelola kunci API pribadi untuk klien MCP dan integrasi REST. Kunci di-hash di server dan hanya ditampilkan sekali saat dibuat."
            : "Create and manage personal CoinTrac API keys for MCP clients and REST integrations. Secrets are hashed on the server and shown only once upon creation."
        }
        actions={
          <>
            <Button
              variant="secondary"
              size="md"
              loading={refreshing}
              onClick={() => void loadKeys(true)}
            >
              <RefreshCw className="h-4 w-4" aria-hidden="true" />
              <span>{isId ? "Muat ulang" : "Refresh"}</span>
            </Button>
            <Button
              variant={limitReached ? "secondary" : "primary"}
              size="md"
              disabled={loading || limitReached}
              className={loading || limitReached ? "" : "ct-btn-glow"}
              title={
                limitReached
                  ? isId
                    ? `Batas kunci aktif tercapai (${activeCount}/${maxKeys}). Cabut kunci yang tidak terpakai terlebih dahulu.`
                    : `Active key limit reached (${activeCount}/${maxKeys}). Revoke an unused key first.`
                  : undefined
              }
              onClick={() => {
                setCreateError(null);
                setLabel("");
                setCreateOpen(true);
              }}
            >
              <Plus className="h-4 w-4" aria-hidden="true" />
              <span>{isId ? "Buat Kunci API" : "Create API Key"}</span>
            </Button>
          </>
        }
      />

      {/* Compact Account Key Summary */}
      <div className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-3">
        <Card className="ct-surface-featured flex flex-col justify-between gap-2 p-3.5 sm:p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="flex items-center gap-2 text-xs font-semibold text-muted-foreground">
              <KeyRound className="h-4 w-4 shrink-0 text-link" aria-hidden="true" />
              <span>{isId ? "Kunci aktif" : "Active keys"}</span>
            </span>
            {loading ? (
              <StatusIndicator state="LOADING" />
            ) : loadError && keys.length === 0 ? (
              <StatusIndicator state="ERROR" />
            ) : activeCount > 0 ? (
              <StatusIndicator state="CONFIGURED" />
            ) : (
              <StatusIndicator state="NOT_CONFIGURED" />
            )}
          </div>
          {loading ? (
            <Skeleton className="h-8 w-28" />
          ) : loadError && keys.length === 0 ? (
            <p className="text-xs text-muted-foreground sm:text-sm">
              {isId
                ? "Jumlah kunci belum tersedia sampai daftar selesai dimuat."
                : "Active counts are unavailable until the key list loads."}
            </p>
          ) : (
            <div>
              <p className="font-mono text-base font-semibold tabular-nums text-foreground sm:text-lg">
                {activeCount} / {maxKeys} {isId ? "aktif" : "active"}
              </p>
              <p className="mt-0.5 text-[11.5px] text-muted-foreground sm:text-xs">
                {activeCount > 0
                  ? isId
                    ? "Siap dipakai untuk MCP & REST API."
                    : "Ready for MCP & REST API clients."
                  : isId
                    ? "Belum ada kunci aktif."
                    : "No active keys yet."}
              </p>
            </div>
          )}
        </Card>

        <Card className="flex flex-col justify-between gap-2 p-3.5 sm:p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 text-xs font-semibold text-muted-foreground">
              <ShieldCheck className="h-4 w-4 shrink-0 text-link" aria-hidden="true" />
              <span className="truncate">{isId ? "Batas kecepatan" : "Rate window"}</span>
              <InfoTip
                label="About API key identity, permissions, and usage"
                text="Each key identifies a client or machine under your account and inherits your account-level access. All keys share one per-account rate window; creating extra keys does not multiply quota."
              />
            </span>
          </div>
          <div>
            <p className="font-mono text-sm font-semibold tabular-nums text-foreground">
              {rateLimitPerMin !== null
                ? `${rateLimitPerMin} req/min`
                : isId
                  ? "Kuota bersama"
                  : "Shared window"}
            </p>
            <p className="mt-0.5 text-[11.5px] text-muted-foreground sm:text-xs">
              {isId
                ? "Semua kunci berbagi batas akun."
                : "All keys share your account limit."}
            </p>
          </div>
        </Card>

        <Card className="col-span-2 flex flex-col justify-between gap-2 p-3.5 sm:p-4 lg:col-span-1">
          <p className="text-xs font-semibold text-muted-foreground">
            {isId ? "Langkah berikutnya" : "Next step"}
          </p>
          <p className="text-xs leading-relaxed text-muted-foreground">
            {isId ? "Gunakan header " : "Authenticate requests with "}
            <code className="font-mono text-foreground">Authorization: Bearer</code>{" "}
            {isId ? "di klien MCP atau skrip Anda." : "in your MCP client or scripts."}
          </p>
          <div>
            <Link
              href="/app/connections"
              className="inline-flex min-h-8 items-center gap-1 rounded-[8px] px-1 text-xs font-semibold text-link hover:bg-muted/60 hover:underline"
            >
              <span>{isId ? "Buka Koneksi MCP" : "Open MCP Connections"}</span>
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </div>
        </Card>
      </div>

      {limitReached && !loading ? (
        <div
          role="status"
          className="rounded-[12px] border border-warning/40 bg-warning-soft px-4 py-3 text-xs text-foreground"
        >
          {isId
            ? `Batas kunci aktif tercapai (${activeCount} / ${maxKeys}). Cabut kunci yang tidak dipakai sebelum membuat kunci baru.`
            : `Active API key limit reached (${activeCount} / ${maxKeys}). Revoke an unused key before creating a new one.`}
        </div>
      ) : null}

      {loadError ? (
        <ErrorNotice
          status={loadError.status}
          message={loadError.message}
          onRetry={() => void loadKeys(true)}
        />
      ) : null}

      {/* Key Inventory */}
      <section aria-labelledby="keys-list-heading" className="space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <SectionHeader
            id="keys-list-heading"
            title={
              showRevoked
                ? isId
                  ? `Semua Kunci API (${keys.length})`
                  : `All API keys (${keys.length})`
                : isId
                  ? "Daftar Kunci API Aktif"
                  : "Active API keys"
            }
            description={
              isId
                ? "Secret mentah hanya tampil sekali saat dibuat. Kunci yang dicabut dapat ditampilkan jika diperlukan."
                : "Raw secrets are shown only once upon creation. Toggle revoked keys below if you want to review history."
            }
          />
          {revokedKeys.length > 0 ? (
            <button
              type="button"
              aria-pressed={showRevoked}
              onClick={() => setShowRevoked((v) => !v)}
              className="min-h-9 shrink-0 cursor-pointer rounded-full border border-border bg-card px-3 font-mono text-[11px] font-medium text-muted-foreground transition-colors hover:border-border-strong hover:text-foreground sm:min-h-8"
            >
              {showRevoked
                ? isId
                  ? "Sembunyikan yang dicabut"
                  : "Hide revoked"
                : isId
                  ? `Tampilkan dicabut (${revokedKeys.length})`
                  : `Show revoked (${revokedKeys.length})`}
            </button>
          ) : null}
        </div>

        {loading ? (
          <Card className="space-y-3 p-4">
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
          </Card>
        ) : !loadError && displayedKeys.length === 0 ? (
          <EmptyState
            icon={<KeyRound className="h-5 w-5" aria-hidden="true" />}
            title={isId ? "Belum ada kunci API aktif" : "No active API keys"}
            description={
              isId
                ? "Buat kunci API CoinTrac pribadi untuk menghubungkan klien MCP atau request REST API Anda."
                : "Create a personal CoinTrac API key to authenticate MCP clients or REST API requests under your account."
            }
            action={
              <Button
                variant="primary"
                size="md"
                className="ct-btn-glow"
                onClick={() => {
                  setCreateError(null);
                  setLabel("");
                  setCreateOpen(true);
                }}
              >
                <Plus className="h-4 w-4" aria-hidden="true" />
                <span>{isId ? "Buat Kunci API" : "Create API Key"}</span>
              </Button>
            }
          />
        ) : displayedKeys.length > 0 ? (
          <>
            {/* Desktop Table */}
            <Card className="hidden overflow-hidden md:block">
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-border font-mono text-[11px] uppercase tracking-wider text-subtle-foreground">
                      <th className="sticky left-0 z-10 bg-card px-4 py-3 whitespace-nowrap">
                        {isId ? "Nama kunci" : "Key name"}
                      </th>
                      <th className="px-4 py-3 whitespace-nowrap">{isId ? "Identitas" : "Identifier"}</th>
                      <th className="px-4 py-3 whitespace-nowrap">Status</th>
                      <th className="px-4 py-3 whitespace-nowrap">{isId ? "Batas laju" : "Rate limit"}</th>
                      <th className="px-4 py-3 whitespace-nowrap">{isId ? "Dibuat" : "Created"}</th>
                      <th className="px-4 py-3 whitespace-nowrap">{isId ? "Terakhir dipakai" : "Last used"}</th>
                      <th className="px-4 py-3 text-right whitespace-nowrap">{isId ? "Aksi" : "Actions"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {displayedKeys.map((item) => {
                      const isRevoked = !item.is_active || item.revoked_at !== null;
                      return (
                        <tr key={item.id} className="hover:bg-muted/40">
                          <td className="sticky left-0 z-10 bg-card px-4 py-3.5 text-sm font-medium whitespace-nowrap text-foreground">
                            {item.label}
                          </td>
                          <td className="px-4 py-3.5 font-mono text-xs whitespace-nowrap text-muted-foreground">
                            <span className="inline-flex items-center gap-1.5">
                              <span>{item.masked_key}</span>
                              <button
                                type="button"
                                onClick={() => void handleCopyMasked(item)}
                                title={isId ? "Salin identitas" : "Copy identifier"}
                                aria-label={isId ? `Salin identitas ${item.label}` : `Copy identifier for ${item.label}`}
                                className="inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded text-subtle-foreground hover:bg-muted hover:text-foreground"
                              >
                                {copiedId === item.id ? (
                                  <Check className="h-3 w-3 text-positive" aria-hidden="true" />
                                ) : (
                                  <Copy className="h-3 w-3" aria-hidden="true" />
                                )}
                              </button>
                            </span>
                          </td>
                          <td className="px-4 py-3.5 whitespace-nowrap">
                            {isRevoked ? (
                              <StatusIndicator state="DISCONNECTED" label="REVOKED" />
                            ) : (
                              <StatusIndicator state="CONNECTED" label="ACTIVE" />
                            )}
                          </td>
                          <td className="px-4 py-3.5 font-mono tabular-nums whitespace-nowrap text-muted-foreground">
                            {item.rate_limit_per_min} req/min
                          </td>
                          <td className="px-4 py-3.5 font-mono tabular-nums whitespace-nowrap text-muted-foreground">
                            {formatTimestamp(item.created_at)}
                          </td>
                          <td className="px-4 py-3.5 font-mono whitespace-nowrap text-subtle-foreground">
                            {item.last_used_at
                              ? formatTimestamp(item.last_used_at)
                              : isId
                                ? "Belum pernah"
                                : "Never used"}
                          </td>
                          <td className="px-4 py-3.5 text-right whitespace-nowrap">
                            {isRevoked ? (
                              <span className="font-mono text-[11px] text-subtle-foreground">
                                {formatTimestamp(item.revoked_at)}
                              </span>
                            ) : (
                              <Button
                                variant="danger"
                                size="sm"
                                onClick={() => {
                                  setRevokeError(null);
                                  setRevokeTarget(item);
                                }}
                              >
                                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                                <span>{isId ? "Cabut" : "Revoke"}</span>
                              </Button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </Card>

            {/* Mobile Card List */}
            <div className="space-y-3 md:hidden">
              {displayedKeys.map((item) => {
                const isRevoked = !item.is_active || item.revoked_at !== null;
                return (
                  <Card key={item.id} className="space-y-3 p-4">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-semibold text-foreground">{item.label}</p>
                        <div className="mt-0.5 flex items-center gap-1.5">
                          <p className="break-all font-mono text-xs text-muted-foreground">
                            {item.masked_key}
                          </p>
                          <button
                            type="button"
                            onClick={() => void handleCopyMasked(item)}
                            aria-label={isId ? `Salin identitas ${item.label}` : `Copy identifier for ${item.label}`}
                            className="inline-flex h-7 w-7 shrink-0 cursor-pointer items-center justify-center rounded text-subtle-foreground hover:bg-muted hover:text-foreground"
                          >
                            {copiedId === item.id ? (
                              <Check className="h-3.5 w-3.5 text-positive" aria-hidden="true" />
                            ) : (
                              <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                            )}
                          </button>
                        </div>
                      </div>
                      {isRevoked ? (
                        <StatusIndicator state="DISCONNECTED" label="REVOKED" />
                      ) : (
                        <StatusIndicator state="CONNECTED" label="ACTIVE" />
                      )}
                    </div>
                    <dl className="grid grid-cols-2 gap-2 border-t border-border pt-3 text-xs">
                      <div>
                        <dt className="text-[11px] text-subtle-foreground">
                          {isId ? "Dibuat" : "Created"}
                        </dt>
                        <dd className="mt-0.5 font-mono text-[11px] text-foreground">
                          {formatTimestamp(item.created_at)}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[11px] text-subtle-foreground">
                          {isId ? "Terakhir dipakai" : "Last used"}
                        </dt>
                        <dd className="mt-0.5 font-mono text-[11px] text-muted-foreground">
                          {item.last_used_at
                            ? formatTimestamp(item.last_used_at)
                            : isId
                              ? "Belum pernah"
                              : "Never used"}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[11px] text-subtle-foreground">
                          {isId ? "Batas laju" : "Rate window"}
                        </dt>
                        <dd className="mt-0.5 font-mono text-[11px] text-foreground">
                          {item.rate_limit_per_min} req/min
                        </dd>
                      </div>
                      {isRevoked && item.revoked_at ? (
                        <div>
                          <dt className="text-[11px] text-subtle-foreground">
                            {isId ? "Dicabut" : "Revoked"}
                          </dt>
                          <dd className="mt-0.5 font-mono text-[11px] text-muted-foreground">
                            {formatTimestamp(item.revoked_at)}
                          </dd>
                        </div>
                      ) : null}
                    </dl>
                    {!isRevoked ? (
                      <div className="pt-1">
                        <Button
                          variant="danger"
                          size="sm"
                          className="w-full"
                          onClick={() => {
                            setRevokeError(null);
                            setRevokeTarget(item);
                          }}
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>{isId ? "Cabut kunci" : "Revoke key"}</span>
                        </Button>
                      </div>
                    ) : null}
                  </Card>
                );
              })}
            </div>
          </>
        ) : null}
      </section>

      {/* Create Key Modal */}
      <Modal
        open={createOpen}
        onClose={() => {
          if (!creating) setCreateOpen(false);
        }}
        title={isId ? "Buat Kunci API CoinTrac" : "Create CoinTrac API Key"}
        description={
          isId
            ? "Beri nama sesuai klien atau perangkat yang akan menggunakannya. Semua kunci mewarisi izin akun dan berbagi batas kuota akun."
            : "Name this key after the client or machine that will use it. All keys inherit your account permissions and share your account rate window."
        }
      >
        <form onSubmit={handleCreate} className="space-y-4" noValidate>
          <div className="space-y-1.5">
            <span className="font-mono text-[11px] uppercase tracking-wider text-subtle-foreground">
              {isId ? "Nama cepat:" : "Quick presets:"}
            </span>
            <div className="flex flex-wrap gap-1.5">
              {QUICK_KEY_NAMES.map((preset) => (
                <button
                  key={preset}
                  type="button"
                  disabled={creating}
                  onClick={() => {
                    setLabel(preset);
                    if (createError) setCreateError(null);
                  }}
                  className="min-h-9 cursor-pointer rounded-full border border-border bg-background px-3 py-1 font-mono text-[11px] text-muted-foreground transition-colors hover:border-border-strong hover:text-foreground disabled:opacity-50 sm:min-h-8"
                >
                  {preset}
                </button>
              ))}
            </div>
          </div>

          <Input
            id="create-key-label"
            label={isId ? "Nama kunci API" : "API key name"}
            maxLength={64}
            required
            autoFocus
            disabled={creating}
            className="text-base sm:text-sm"
            value={label}
            onChange={(e) => {
              setLabel(e.target.value);
              if (createError) setCreateError(null);
            }}
            placeholder={isId ? "mis. Antigravity Local atau Cursor" : "e.g. Antigravity Local or Cursor Workstation"}
            helper={
              isId
                ? "1 hingga 64 karakter untuk mengenali kunci ini."
                : "1 to 64 characters. Identifies this credential in your key list."
            }
            error={createError}
          />
          <div className="flex flex-wrap justify-end gap-2 pt-2">
            <Button
              variant="secondary"
              size="md"
              disabled={creating}
              onClick={() => setCreateOpen(false)}
            >
              {isId ? "Batal" : "Cancel"}
            </Button>
            <Button type="submit" variant="primary" size="md" loading={creating} className="ct-btn-glow">
              <span>
                {creating
                  ? isId
                    ? "Membuat..."
                    : "Generating..."
                  : isId
                    ? "Buat Kunci API"
                    : "Generate API Key"}
              </span>
            </Button>
          </div>
        </form>
      </Modal>

      {/* One-Time Secret Reveal Modal */}
      <Modal
        open={Boolean(revealedSecret)}
        onClose={closeRevealModal}
        allowBackdropClose={false}
        title={
          isId
            ? `Salin kunci API baru Anda (${revealedLabel})`
            : `Copy your new API key (${revealedLabel})`
        }
        description={
          isId
            ? "Simpan secret ini sekarang di tempat aman. CoinTrac melakukan hash SHA-256 dan tidak dapat menampilkan nilai mentah lagi setelah dialog ditutup."
            : "Store this secret securely now. CoinTrac hashes keys with SHA-256 and cannot display the plaintext value again after you close this dialog."
        }
      >
        <div className="space-y-4">
          <div className="flex items-start gap-2.5 rounded-[10px] border border-warning/40 bg-warning-soft p-3 text-xs text-foreground">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden="true" />
            <span>
              {isId ? (
                <>
                  Kunci ini hanya ditampilkan <strong>satu kali</strong> dan tidak pernah disimpan di
                  penyimpanan browser.
                </>
              ) : (
                <>
                  This key is displayed <strong>strictly once</strong> and is never saved in
                  browser storage or retrievable later.
                </>
              )}
            </span>
          </div>

          <div className="flex flex-col gap-2 rounded-[10px] border border-border bg-code-bg p-3 sm:flex-row sm:items-center">
            <code className="min-w-0 flex-1 break-all font-mono text-xs text-foreground">
              {revealedSecret}
            </code>
            <Button variant="secondary" size="sm" onClick={() => void handleCopySecret()}>
              {copied ? (
                <>
                  <Check className="h-3.5 w-3.5 text-positive" aria-hidden="true" />
                  <span>{isId ? "Disalin" : "Copied"}</span>
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{isId ? "Salin kunci" : "Copy key"}</span>
                </>
              )}
            </Button>
          </div>

          <label className="flex min-h-9 cursor-pointer items-center gap-2.5 text-xs text-foreground">
            <input
              type="checkbox"
              checked={acknowledged}
              onChange={(e) => setAcknowledged(e.target.checked)}
              className="h-4 w-4 rounded border-border accent-primary"
            />
            <span>
              {isId
                ? "Saya sudah menyalin dan menyimpan kunci API ini dengan aman."
                : "I have copied and stored this API key securely."}
            </span>
          </label>

          <div className="flex justify-end pt-1">
            <Button
              variant="primary"
              size="md"
              disabled={!acknowledged}
              onClick={closeRevealModal}
            >
              {isId ? "Selesai" : "Done"}
            </Button>
          </div>
        </div>
      </Modal>

      {/* Revoke Confirmation Dialog */}
      <ConfirmDialog
        open={Boolean(revokeTarget)}
        onClose={() => {
          if (!revoking) setRevokeTarget(null);
        }}
        onConfirm={() => void handleConfirmRevoke()}
        title={
          revokeTarget
            ? isId
              ? `Cabut "${revokeTarget.label}"?`
              : `Revoke "${revokeTarget.label}"?`
            : isId
              ? "Cabut kunci API?"
              : "Revoke API key?"
        }
        description={
          revokeTarget
            ? isId
              ? `Pencabutan berlaku seketika dan permanen. Semua klien MCP atau skrip yang memakai ${revokeTarget.masked_key} akan langsung menerima HTTP 401.`
              : `Revocation is immediate and permanent. Any MCP client or script authenticating with ${revokeTarget.masked_key} will stop authenticating (HTTP 401) on its next request.`
            : ""
        }
        confirmLabel={
          revoking
            ? isId
              ? "Mencabut..."
              : "Revoking..."
            : isId
              ? "Cabut kunci API"
              : "Revoke API key"
        }
        cancelLabel={isId ? "Batal" : "Cancel"}
        destructive
        loading={revoking}
        error={revokeError}
      />
    </div>
  );
}
