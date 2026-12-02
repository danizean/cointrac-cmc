import asyncio
import logging
import math
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx

from app.adapters.cache import (
    CachedPayload,
    L1Cache,
    SnapshotStore,
    StoredSnapshot,
    cache_key,
    freshness_for_age,
    params_cover,
    parse_timestamp,
    ttl_for_endpoint,
)
from app.core.config import get_settings
from app.core.db import supabase_client
from app.services.budget import (
    BudgetCaller,
    BudgetController,
    CallPriority,
    MemoryBudgetStore,
    UsageCacheStatus,
)

CMC_KEY_HEADER = "X-CMC_PRO_API_KEY"
RETRY_DELAYS_SECONDS = (1, 2, 4)
# Simulated Basic never calls these. A live 403 still degrades that scan.
# OHLCV, k-line, price-performance, market-pairs, global historical, and fear
# and greed historical are not here: current docs list them on Basic as well.
STARTUP_ONLY_ENDPOINTS = frozenset(
    {
        "/v1/cryptocurrency/listings/new",
        "/v1/cryptocurrency/trending/latest",
        "/v1/cryptocurrency/trending/gainers-losers",
        "/v1/cryptocurrency/trending/most-visited",
        "/v1/dex/tokens/trending/list",
        "/v1/dex/new/list",
        "/v1/dex/meme/list",
        "/v1/dex/gainer-loser/list",
        "/v1/dex/tokens/batch-query",
        "/v1/dex/token/price/batch",
        "/v5/cryptocurrency/derivatives/market-pairs/list/latest",
        "/v5/derivatives/liquidations/quotes/latest",
        "/v5/exchange/derivatives/list",
        "/v5/real-world-assets/assets/list",
        "/v5/real-world-assets/map",
        "/v1/cryptocurrency/airdrops",
        "/v1/dex/holders/trend/list",
    }
)

# Confirmed Startup+ on the current cryptocurrency reference. Basic, unknown,
# and FORCE_SIMULATE_BASIC_TIER do not call these.
BASIC_PLAN_RESTRICTED_ENDPOINTS = frozenset(
    {
        "/v1/cryptocurrency/listings/new",
        "/v1/cryptocurrency/trending/latest",
        "/v1/cryptocurrency/trending/gainers-losers",
        "/v1/cryptocurrency/trending/most-visited",
        "/v1/dex/tokens/trending/list",
        "/v1/dex/new/list",
        "/v1/dex/meme/list",
        "/v1/dex/gainer-loser/list",
        "/v1/dex/tokens/batch-query",
        "/v1/dex/token/price/batch",
        "/v1/cryptocurrency/airdrops",
        "/v1/dex/holders/trend/list",
    }
)

# The 2026-11-22 matrix denied the deprecated OHLCV path. Current docs list
# these on Basic and Startup, so that stale row must not block either plan.
BASIC_AND_STARTUP_ENDPOINTS = frozenset(
    {
        "/v1/k-line/points",
        "/v1/k-line/candles",
        "/v5/cryptocurrency/ohlcv/historical",
        "/v2/cryptocurrency/ohlcv/historical",
        "/v2/cryptocurrency/price-performance-stats/latest",
        "/v2/cryptocurrency/market-pairs/latest",
        "/v1/dex/platform/list",
        "/v1/dex/platform/detail",
        "/v1/dex/token",
        "/v1/dex/token/price",
        "/v1/dex/token/pools",
        "/v1/dex/token-liquidity/query",
        "/v1/dex/tokens/transactions",
        "/v1/dex/security/detail",
        "/v1/dex/search",
        "/v1/dex/liquidity-change/list",
        "/v4/dex/spot-pairs/latest",
        "/v4/dex/pairs/quotes/latest",
    }
)


CMCErrorCategory = Literal[
    "auth_invalid",
    "tier_restricted",
    "rate_limited",
    "transient_error",
    "client_error",
]
_AUTH_ERROR_CODES = frozenset({1001, 1002})
_KEY_STATE_ERROR_CODES = frozenset({1003, 1004, 1007})
_PLAN_ERROR_CODES = frozenset({1005, 1006})
_RATE_LIMIT_ERROR_CODES = frozenset({1008, 1009, 1010, 1011})
_DOCUMENTED_ERRORS = {
    1001: "API_KEY_INVALID",
    1002: "API_KEY_MISSING",
    1003: "API_KEY_PLAN_REQUIRES_PAYEMENT",
    1004: "API_KEY_PLAN_PAYMENT_EXPIRED",
    1005: "API_KEY_REQUIRED",
    1006: "API_KEY_PLAN_NOT_AUTHORIZED",
    1007: "API_KEY_DISABLED",
    1008: "API_KEY_PLAN_MINUTE_RATE_LIMIT_REACHED",
    1009: "API_KEY_PLAN_DAILY_RATE_LIMIT_REACHED",
    1010: "API_KEY_PLAN_MONTHLY_RATE_LIMIT_REACHED",
    1011: "IP_RATE_LIMIT_REACHED",
}


class CMCBudgetDeniedError(Exception):
    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


class CMCTierRestrictedError(Exception):
    def __init__(self, code: int = 1006) -> None:
        self.code = code
        super().__init__(f"CMC plan upgrade required ({code})")


class CMCEndpointUnavailableError(Exception):
    def __init__(
        self,
        endpoint: str,
        reason: str,
        *,
        category: CMCErrorCategory = "client_error",
        http_status: int | None = None,
        cmc_error_code: int | None = None,
        tier_restricted: bool | None = None,
    ) -> None:
        resolved_category: CMCErrorCategory = (
            "tier_restricted"
            if tier_restricted is True and category == "client_error"
            else category
        )
        self.endpoint = endpoint
        self.reason = reason
        self.category: CMCErrorCategory = resolved_category
        self.http_status = http_status
        self.cmc_error_code = cmc_error_code
        self.tier_restricted = resolved_category == "tier_restricted"
        super().__init__(f"{endpoint} is unavailable: {reason}")


@dataclass(frozen=True)
class FetchMeta:
    data_mode: str
    freshness: str
    cache_hit: bool
    credit_cost: int
    source_timestamp: datetime | None = None
    retrieved_at: datetime | None = None
    limitation: str | None = None
    credit_status: Literal["known", "unknown", "none"] = "known"


@dataclass(frozen=True)
class CreditObservation:
    status: Literal["known", "unknown"]
    credits: int | None
    held_credits: int


class SupabaseSnapshotStore:
    def __init__(self, client: Any | None = None) -> None:
        self._client = client

    def _table(self) -> Any:
        client = self._client if self._client is not None else supabase_client()
        return client.table("cmc_snapshots")

    async def get_by_key(self, key: str) -> StoredSnapshot | None:
        response = await asyncio.to_thread(
            lambda: self._table().select("*").eq("cache_key", key).limit(1).execute()
        )
        rows = response.data or []
        if not rows:
            return None
        return _row_to_snapshot(rows[0])

    async def list_endpoint(self, endpoint: str) -> list[StoredSnapshot]:
        response = await asyncio.to_thread(
            lambda: self._table().select("*").eq("endpoint", endpoint).execute()
        )
        return [_row_to_snapshot(row) for row in response.data or []]

    async def upsert(self, snapshot: StoredSnapshot) -> None:
        body = _snapshot_row(snapshot)
        await asyncio.to_thread(
            lambda: self._table().upsert(body, on_conflict="cache_key").execute()
        )


class CMCClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        snapshot_store: SnapshotStore | None = None,
        l1: L1Cache | None = None,
        startup_only: frozenset[str] = STARTUP_ONLY_ENDPOINTS,
        simulate_basic_tier: bool | None = None,
        ttl_multiplier: float | None = None,
        budget_controller: BudgetController | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        now: Callable[[], datetime] | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        settings = get_settings()
        resolved_key = api_key if api_key is not None else settings.cmc_api_key.get_secret_value()
        self._api_key = resolved_key.strip()
        self._base_url = (base_url or settings.cmc_base_url).rstrip("/")
        self._store = snapshot_store if snapshot_store is not None else SupabaseSnapshotStore()
        self._l1 = l1 if l1 is not None else L1Cache()
        self._startup_only = startup_only
        if simulate_basic_tier is None:
            self._simulate_basic = settings.force_simulate_basic_tier
        else:
            self._simulate_basic = simulate_basic_tier
        self._explicit_ttl_multiplier: float | None = (
            max(0.5, min(12.0, float(ttl_multiplier))) if ttl_multiplier is not None else None
        )
        self._sleep = sleep or asyncio.sleep
        self._now = now or (lambda: datetime.now(UTC))
        if budget_controller is not None:
            self._budget = budget_controller
        else:
            self._budget = BudgetController(
                quota_profile=settings.cmc_quota_profile,
                monthly_budget=settings.resolved_monthly_credit_budget(),
                explicit_ttl_multiplier=(
                    self._explicit_ttl_multiplier
                    if self._explicit_ttl_multiplier is not None
                    else settings.cmc_cache_ttl_multiplier
                ),
                store=MemoryBudgetStore(),
                now=self._now,
            )
        resolved_mult = (
            self._explicit_ttl_multiplier
            if self._explicit_ttl_multiplier is not None
            else settings.resolved_ttl_multiplier()
        )
        self._ttl_multiplier = max(0.5, min(12.0, float(resolved_mult)))
        self._client = client
        self._owns_client = client is None
        self._inflight: dict[str, tuple[asyncio.Lock, int]] = {}

    @property
    def snapshot_store(self) -> SnapshotStore:
        return self._store

    @property
    def budget_controller(self) -> BudgetController:
        return self._budget

    async def __aenter__(self) -> "CMCClient":
        if self._client is None:
            self._client = httpx.AsyncClient(base_url=self._base_url, timeout=20.0)
        return self

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()

    async def fetch(
        self,
        endpoint: str,
        params: dict[str, object],
        ttl_seconds: int | None = None,
        override_api_key: str | None = None,
        *,
        priority: CallPriority | None = None,
        cache_status: UsageCacheStatus = "MISS",
        budget_caller: BudgetCaller = "user",
        persist_snapshot: bool = True,
    ) -> tuple[dict[str, object], FetchMeta]:
        key = cache_key(endpoint, params)
        private = bool(override_api_key)

        # A memory hit already carries its expiry. Reading the credit ledger
        # first turned every hot cache hit into a database round trip.
        if not private and persist_snapshot and ttl_seconds is None:
            l1_hit = self._l1.get(key, self._now())
            if l1_hit is not None:
                return l1_hit.payload, _cached_meta(l1_hit)

        if ttl_seconds is None:
            if private:
                mult = self._ttl_multiplier
            else:
                snap = await self._budget.snapshot()
                if self._explicit_ttl_multiplier is not None and snap.state == "NORMAL":
                    mult = self._explicit_ttl_multiplier
                elif self._explicit_ttl_multiplier is not None:
                    mult = max(self._explicit_ttl_multiplier, snap.effective_ttl_multiplier)
                else:
                    mult = snap.effective_ttl_multiplier
            ttl = max(30, int(round(ttl_for_endpoint(endpoint) * mult)))
        else:
            ttl = ttl_seconds

        if private:
            return await self._fetch_uncached(
                endpoint,
                params,
                ttl,
                key,
                override_api_key,
                priority=priority,
                cache_status=cache_status,
                budget_caller=budget_caller,
                persist_snapshot=persist_snapshot,
            )

        if not persist_snapshot:
            return await self._fetch_uncached(
                endpoint,
                params,
                ttl,
                key,
                None,
                priority=priority,
                cache_status=cache_status,
                budget_caller=budget_caller,
                persist_snapshot=False,
            )

        # Fast path: L1 hit needs no lock
        now = self._now()
        l1_hit = self._l1.get(key, now)
        if l1_hit is not None:
            return l1_hit.payload, _cached_meta(l1_hit)

        # Single-flight lock coalesces concurrent misses and cleans up once idle
        entry = self._inflight.get(key)
        if entry is None:
            lock = asyncio.Lock()
            self._inflight[key] = (lock, 1)
        else:
            lock, waiters = entry
            self._inflight[key] = (lock, waiters + 1)
        try:
            async with lock:
                now = self._now()
                cached = await self._read_cache(key, ttl, now)
                if cached is not None:
                    return cached
                return await self._fetch_uncached(
                    endpoint,
                    params,
                    ttl,
                    key,
                    None,
                    priority=priority,
                    cache_status=cache_status,
                    budget_caller=budget_caller,
                    persist_snapshot=persist_snapshot,
                )
        finally:
            current = self._inflight.get(key)
            if current is not None:
                current_lock, remaining = current
                if remaining <= 1:
                    self._inflight.pop(key, None)
                else:
                    self._inflight[key] = (current_lock, remaining - 1)

    async def _fetch_uncached(
        self,
        endpoint: str,
        params: dict[str, object],
        ttl: int,
        key: str,
        override_api_key: str | None,
        *,
        priority: CallPriority | None = None,
        cache_status: UsageCacheStatus = "MISS",
        budget_caller: BudgetCaller = "user",
        persist_snapshot: bool = True,
    ) -> tuple[dict[str, object], FetchMeta]:
        private = bool(override_api_key)
        if self._simulate_basic and not private and endpoint in self._startup_only:
            try:
                raise CMCTierRestrictedError(1006)
            except CMCTierRestrictedError as exc:
                return await self._fallback(
                    endpoint,
                    params,
                    key,
                    f"simulated CMC {exc.code}",
                    category="tier_restricted",
                    cmc_error_code=exc.code,
                )

        api_key = override_api_key or self._api_key
        try:
            response, observation = await self._request_with_retry(
                endpoint,
                params,
                api_key,
                private=private,
                priority=priority,
                cache_status=cache_status,
                budget_caller=budget_caller,
            )
        except CMCBudgetDeniedError as exc:
            return await self._fallback(
                endpoint,
                params,
                key,
                exc.reason,
                category="rate_limited",
            )
        except httpx.TransportError as exc:
            reason = f"network outage: {exc.__class__.__name__}"
            if private:
                raise CMCEndpointUnavailableError(
                    endpoint,
                    reason,
                    category="transient_error",
                ) from exc
            return await self._fallback(
                endpoint,
                params,
                key,
                reason,
                category="transient_error",
            )

        payload = _json_object(response)
        error_code = _error_code(payload)
        status = payload.get("status") if isinstance(payload.get("status"), dict) else {}
        if observation.status == "known":
            credit_cost = int(observation.credits or 0)
            credit_status: Literal["known", "unknown", "none"] = "known"
            credit_limitation = None
        else:
            credit_cost = observation.held_credits
            credit_status = "unknown"
            credit_limitation = (
                "CMC did not return an integer status.credit_count. The server-key "
                "reservation stays held and is not recorded as zero."
            )

        if response.status_code == 401 or error_code in _AUTH_ERROR_CODES:
            reason = f"HTTP {response.status_code} CMC {error_code} Invalid API Key / Unauthorized"
            if private:
                raise CMCEndpointUnavailableError(
                    endpoint,
                    reason,
                    category="auth_invalid",
                    http_status=response.status_code,
                    cmc_error_code=error_code,
                )
            return await self._fallback(
                endpoint,
                params,
                key,
                reason,
                category="auth_invalid",
                http_status=response.status_code,
                cmc_error_code=error_code,
            )
        if response.status_code == 402 or error_code in _KEY_STATE_ERROR_CODES:
            reason = _documented_error(response.status_code, error_code)
            if private:
                raise CMCEndpointUnavailableError(
                    endpoint,
                    reason,
                    category="auth_invalid",
                    http_status=response.status_code,
                    cmc_error_code=error_code,
                )
            return await self._fallback(
                endpoint,
                params,
                key,
                reason,
                category="auth_invalid",
                http_status=response.status_code,
                cmc_error_code=error_code,
            )
        if response.status_code == 403 or error_code in _PLAN_ERROR_CODES:
            reason = _documented_error(response.status_code, error_code)
            if private:
                raise CMCEndpointUnavailableError(
                    endpoint,
                    reason,
                    category="tier_restricted",
                    http_status=response.status_code,
                    cmc_error_code=error_code,
                )
            return await self._fallback(
                endpoint,
                params,
                key,
                reason,
                category="tier_restricted",
                http_status=response.status_code,
                cmc_error_code=error_code,
            )
        if response.status_code == 429 or error_code in _RATE_LIMIT_ERROR_CODES:
            reason = f"CMC HTTP {response.status_code} rate limit exceeded after retries"
            if private:
                raise CMCEndpointUnavailableError(
                    endpoint,
                    reason,
                    category="rate_limited",
                    http_status=response.status_code,
                    cmc_error_code=error_code,
                )
            return await self._fallback(
                endpoint,
                params,
                key,
                reason,
                category="rate_limited",
                http_status=response.status_code,
                cmc_error_code=error_code,
            )
        if response.status_code >= 500:
            reason = f"CMC HTTP {response.status_code} upstream server error after retries"
            if private:
                raise CMCEndpointUnavailableError(
                    endpoint,
                    reason,
                    category="transient_error",
                    http_status=response.status_code,
                    cmc_error_code=error_code,
                )
            return await self._fallback(
                endpoint,
                params,
                key,
                reason,
                category="transient_error",
                http_status=response.status_code,
                cmc_error_code=error_code,
            )
        if response.status_code != 200 or error_code not in {None, 0}:
            detail = f"HTTP {response.status_code} code {error_code}"
            raise CMCEndpointUnavailableError(
                endpoint,
                detail,
                category="client_error",
                http_status=response.status_code,
                cmc_error_code=error_code,
            )

        source_timestamp = None
        if isinstance(status, dict):
            source_timestamp = parse_timestamp(status.get("timestamp"))
        retrieved_at = self._now()
        meta = FetchMeta(
            data_mode="LIVE",
            freshness="FRESH",
            cache_hit=False,
            credit_cost=credit_cost,
            source_timestamp=source_timestamp,
            retrieved_at=retrieved_at,
            limitation=credit_limitation,
            credit_status=credit_status,
        )
        if not private and persist_snapshot:
            await self._write_cache(key, endpoint, params, payload, meta, ttl)
        return payload, meta

    async def _read_cache(
        self,
        key: str,
        ttl: int,
        now: datetime,
    ) -> tuple[dict[str, object], FetchMeta] | None:
        cached = self._l1.get(key, now)
        if cached is not None:
            return cached.payload, _cached_meta(cached)
        snapshot = await self._store.get_by_key(key)
        if snapshot is None or not snapshot.is_verified_fallback:
            return None
        age = now - snapshot.retrieved_at
        if age >= timedelta(seconds=ttl):
            return None
        self._remember(key, snapshot, ttl)
        return snapshot.payload, _cached_meta_from_snapshot(snapshot)

    async def _write_cache(
        self,
        key: str,
        endpoint: str,
        params: dict[str, object],
        payload: dict[str, object],
        meta: FetchMeta,
        ttl: int,
    ) -> None:
        retrieved_at = meta.retrieved_at or self._now()
        snapshot = StoredSnapshot(
            cache_key=key,
            endpoint=endpoint,
            params_json=dict(params),
            payload=payload,
            source_timestamp=meta.source_timestamp,
            retrieved_at=retrieved_at,
            ttl_seconds=ttl,
            credit_cost=meta.credit_cost,
            is_verified_fallback=True,
        )
        await self._store.upsert(snapshot)
        self._remember(key, snapshot, ttl)

    def _remember(self, key: str, snapshot: StoredSnapshot, ttl: int) -> None:
        expires_at = snapshot.retrieved_at + timedelta(seconds=ttl)
        if expires_at <= self._now():
            return
        self._l1.put(
            key,
            CachedPayload(
                payload=snapshot.payload,
                source_timestamp=snapshot.source_timestamp,
                retrieved_at=snapshot.retrieved_at,
                expires_at=expires_at,
            ),
        )

    async def _request_with_retry(
        self,
        endpoint: str,
        params: dict[str, object],
        api_key: str,
        *,
        private: bool,
        priority: CallPriority | None,
        cache_status: UsageCacheStatus,
        budget_caller: BudgetCaller,
    ) -> tuple[httpx.Response, CreditObservation]:
        if self._client is not None:
            return await self._send_with_retry(
                self._client,
                endpoint,
                params,
                api_key,
                private=private,
                priority=priority,
                cache_status=cache_status,
                budget_caller=budget_caller,
            )
        async with httpx.AsyncClient(base_url=self._base_url, timeout=20.0) as client:
            return await self._send_with_retry(
                client,
                endpoint,
                params,
                api_key,
                private=private,
                priority=priority,
                cache_status=cache_status,
                budget_caller=budget_caller,
            )

    async def _send_with_retry(
        self,
        client: httpx.AsyncClient,
        endpoint: str,
        params: dict[str, object],
        api_key: str,
        *,
        private: bool,
        priority: CallPriority | None,
        cache_status: UsageCacheStatus,
        budget_caller: BudgetCaller,
    ) -> tuple[httpx.Response, CreditObservation]:
        delays = RETRY_DELAYS_SECONDS
        attempt = 0
        while True:
            attempt_no = attempt + 1
            reservation_key: str | None = None
            reservation_credits = 1
            if not private:
                reservation_key = f"cmc:{uuid.uuid4().hex}"
                try:
                    decision = await self._budget.reserve_upstream(
                        endpoint=endpoint,
                        priority=priority,
                        cache_status=cache_status,
                        caller=budget_caller,
                        reservation_credits=reservation_credits,
                        attempt_no=attempt_no,
                        idempotency_key=reservation_key,
                    )
                except asyncio.CancelledError:
                    try:
                        await asyncio.shield(
                            self._budget.mark_unanswered_reservation(
                                idempotency_key=reservation_key,
                                error_category="transient_error",
                                endpoint=endpoint,
                                cache_status=cache_status,
                                caller=budget_caller,
                                attempt_no=attempt_no,
                            )
                        )
                    except Exception:
                        logging.getLogger("cointrac").warning(
                            "budget hold after a lost reservation response remains under its key"
                        )
                    raise
                if not decision.allowed or decision.idempotency_key != reservation_key:
                    raise CMCBudgetDeniedError(
                        decision.reason or "CMC credit ledger denied the upstream call."
                    )
                reservation_credits = decision.reservation_credits or reservation_credits
            try:
                response = await client.get(
                    endpoint,
                    params=params,
                    headers={CMC_KEY_HEADER: api_key, "Accept": "application/json"},
                )
            except asyncio.CancelledError:
                if reservation_key is not None:
                    try:
                        await asyncio.shield(
                            self._budget.reconcile_upstream(
                                idempotency_key=reservation_key,
                                outcome="unknown",
                                actual_credits=None,
                                error_category="transient_error",
                                reservation_credits=reservation_credits,
                                endpoint=endpoint,
                                cache_status=cache_status,
                                caller=budget_caller,
                                attempt_no=attempt_no,
                            )
                        )
                    except Exception:
                        logging.getLogger("cointrac").warning(
                            "budget hold during cancellation failed; reservation remains open"
                        )
                raise
            except httpx.TransportError:
                if reservation_key is not None:
                    await asyncio.shield(
                        self._budget.reconcile_upstream(
                            idempotency_key=reservation_key,
                            outcome="unknown",
                            actual_credits=None,
                            error_category="transient_error",
                            reservation_credits=reservation_credits,
                            endpoint=endpoint,
                            cache_status=cache_status,
                            caller=budget_caller,
                            attempt_no=attempt_no,
                        )
                    )
                if attempt >= len(delays):
                    raise
                await self._sleep(delays[attempt])
                attempt += 1
                continue
            observation = _observe_credit(response, held_credits=reservation_credits)
            retryable = response.status_code == 429 or response.status_code >= 500
            if retryable and attempt < len(delays):
                if reservation_key is not None:
                    await self._reconcile_attempt(
                        reservation_key,
                        observation,
                        endpoint=endpoint,
                        cache_status=cache_status,
                        budget_caller=budget_caller,
                        attempt_no=attempt_no,
                        error_category=(
                            "rate_limited" if response.status_code == 429 else "transient_error"
                        ),
                    )
                await self._sleep(delays[attempt])
                attempt += 1
                continue
            if reservation_key is not None:
                await self._reconcile_attempt(
                    reservation_key,
                    observation,
                    endpoint=endpoint,
                    cache_status=cache_status,
                    budget_caller=budget_caller,
                    attempt_no=attempt_no,
                    error_category=_terminal_error_category(response),
                )
            return response, observation

    async def _reconcile_attempt(
        self,
        idempotency_key: str,
        observation: CreditObservation,
        *,
        endpoint: str,
        cache_status: UsageCacheStatus,
        budget_caller: BudgetCaller,
        attempt_no: int,
        error_category: str | None,
    ) -> None:
        await asyncio.shield(
            self._budget.reconcile_upstream(
                idempotency_key=idempotency_key,
                outcome=observation.status,
                actual_credits=observation.credits,
                error_category=error_category,
                reservation_credits=observation.held_credits,
                endpoint=endpoint,
                cache_status=cache_status,
                caller=budget_caller,
                attempt_no=attempt_no,
            )
        )

    async def _fallback(
        self,
        endpoint: str,
        params: dict[str, object],
        key: str,
        reason: str,
        *,
        category: CMCErrorCategory = "client_error",
        http_status: int | None = None,
        cmc_error_code: int | None = None,
    ) -> tuple[dict[str, object], FetchMeta]:
        snapshot = await self._store.get_by_key(key)
        if snapshot is None or not snapshot.is_verified_fallback:
            listed = await self._store.list_endpoint(endpoint)
            matches = [
                row
                for row in listed
                if row.is_verified_fallback and params_cover(row.params_json, params)
            ]
            snapshot = max(matches, key=lambda row: row.retrieved_at) if matches else None
        if snapshot is None:
            raise CMCEndpointUnavailableError(
                endpoint,
                reason,
                category=category,
                http_status=http_status,
                cmc_error_code=cmc_error_code,
            )
        age = self._now() - snapshot.retrieved_at
        freshness = freshness_for_age(age)
        retrieved = _iso(snapshot.retrieved_at)
        limitation = (
            f"{endpoint} used a verified snapshot from {retrieved} ({freshness}) "
            f"because the live CoinMarketCap call failed: {reason}."
        )
        return snapshot.payload, FetchMeta(
            data_mode="VERIFIED_SNAPSHOT_FALLBACK",
            freshness=freshness,
            cache_hit=False,
            credit_cost=0,
            source_timestamp=snapshot.source_timestamp,
            retrieved_at=snapshot.retrieved_at,
            limitation=limitation,
        )


def _cached_meta(item: CachedPayload) -> FetchMeta:
    return FetchMeta(
        data_mode="CACHED",
        freshness="FRESH",
        cache_hit=True,
        credit_cost=0,
        source_timestamp=item.source_timestamp,
        retrieved_at=item.retrieved_at,
        credit_status="none",
    )


def _cached_meta_from_snapshot(snapshot: StoredSnapshot) -> FetchMeta:
    return FetchMeta(
        data_mode="CACHED",
        freshness="FRESH",
        cache_hit=True,
        credit_cost=0,
        source_timestamp=snapshot.source_timestamp,
        retrieved_at=snapshot.retrieved_at,
        credit_status="none",
    )


def _json_object(response: httpx.Response) -> dict[str, object]:
    try:
        payload = response.json()
    except ValueError:
        return {}
    if isinstance(payload, dict):
        return payload
    return {}


def _error_code(payload: dict[str, object]) -> int | None:
    status = payload.get("status")
    if not isinstance(status, dict):
        return None
    code = status.get("error_code")
    if isinstance(code, int) and not isinstance(code, bool):
        return code if code >= 0 else None
    if isinstance(code, str):
        cleaned = code.strip()
        if cleaned.isdigit():
            return int(cleaned)
    return None


def _observe_credit(response: httpx.Response, *, held_credits: int) -> CreditObservation:
    payload = _json_object(response)
    status = payload.get("status") if isinstance(payload.get("status"), dict) else None
    if not isinstance(status, dict) or "credit_count" not in status:
        return CreditObservation("unknown", None, held_credits)
    credit = status.get("credit_count")
    if isinstance(credit, bool) or credit is None:
        return CreditObservation("unknown", None, held_credits)
    if isinstance(credit, int) and credit >= 0:
        return CreditObservation("known", credit, held_credits)
    if isinstance(credit, float) and math.isfinite(credit) and credit >= 0 and credit.is_integer():
        return CreditObservation("known", int(credit), held_credits)
    return CreditObservation("unknown", None, held_credits)


def _terminal_error_category(response: httpx.Response) -> str | None:
    payload = _json_object(response)
    error_code = _error_code(payload)
    if response.status_code == 401 or error_code in _AUTH_ERROR_CODES:
        return "auth_invalid"
    if response.status_code == 402 or error_code in _KEY_STATE_ERROR_CODES:
        return "auth_invalid"
    if response.status_code == 403 or error_code in _PLAN_ERROR_CODES:
        return "tier_restricted"
    if response.status_code == 429 or error_code in _RATE_LIMIT_ERROR_CODES:
        return "rate_limited"
    if response.status_code >= 500:
        return "transient_error"
    if response.status_code != 200 or error_code not in {None, 0}:
        return "client_error"
    return None


def _documented_error(status_code: int, error_code: int | None) -> str:
    """Use the error names from the CMC rate-limit and troubleshooting guide."""
    name = _DOCUMENTED_ERRORS.get(error_code or -1, "request rejected")
    return f"HTTP {status_code} CMC {error_code} {name}"


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row_to_snapshot(row: dict[str, Any]) -> StoredSnapshot:
    params = row.get("params_json") or {}
    payload = row.get("payload") or {}
    return StoredSnapshot(
        cache_key=str(row["cache_key"]),
        endpoint=str(row["endpoint"]),
        params_json=params if isinstance(params, dict) else {},
        payload=payload if isinstance(payload, dict) else {},
        source_timestamp=parse_timestamp(row.get("source_timestamp")),
        retrieved_at=parse_timestamp(row.get("retrieved_at")) or datetime.now(UTC),
        ttl_seconds=int(row.get("ttl_seconds") or 0),
        credit_cost=int(row.get("credit_cost") or 0),
        is_verified_fallback=bool(row.get("is_verified_fallback", True)),
    )


def _snapshot_row(snapshot: StoredSnapshot) -> dict[str, object]:
    return {
        "cache_key": snapshot.cache_key,
        "endpoint": snapshot.endpoint,
        "params_json": snapshot.params_json,
        "payload": snapshot.payload,
        "source_timestamp": _iso(snapshot.source_timestamp),
        "retrieved_at": _iso(snapshot.retrieved_at),
        "ttl_seconds": snapshot.ttl_seconds,
        "credit_cost": snapshot.credit_cost,
        "is_verified_fallback": True,
    }
