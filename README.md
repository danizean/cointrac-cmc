# CoinTrac — Crypto Market Intelligence MCP & REST Platform

**Verified crypto market intelligence for your AI agent — sourced, timestamped, CoinMarketCap-powered analytics with explicit freshness, declared limitations, Hidden Gem Discovery V1.2, and evidence-grounded AI synthesis.**

> **Namespace:** CoinTrac uses `/api/cointrac/*`, `Authorization: Bearer <key>` or `x-cointrac-key`, `ct_live_*` API keys, `cointrac://*` MCP resource URIs, and the `cointrac-intelligence-v1.0.0` engine default.

- **Core Stack:** Python 3.12 · FastAPI · Official Python MCP SDK (`MCPServer`) · NumPy/Pandas · Supabase PostgreSQL (`001`–`015` RLS migrations) · Next.js 16.4 (App Router) · React 19 · Tailwind CSS v4
- **Deterministic Core Engine:** 100% deterministic quantitative analytics in `apps/intelligence/app/quant/` (`sqrt(365)` crypto annualization, honest `null` preservation for missing market data, canonical `cmc_id` resolution, zero LLM calls inside analytics paths).
- **Hidden Gem Discovery V1.2:** Account-scoped Early & Confirmed discovery engine with separated **Momentum**, **Tradeability**, and **Risk** pillars, **Decision Bands**, hard-gate audits, watchlists/alerts, and forward **T+1/3/7/14/30d** outcome evaluation.
- **CoinTrac AI Analyst (`Muse Spark 1.3`):** Authenticated workspace assistant (`/app/ai`) that calls deterministic CoinTrac tools under per-user daily quotas and cites `evidence_id` provenance without touching or leaking BYOK keys.
- **Public App & Endpoints:** Web Control Plane `https://cointrac.xyz` (local `http://localhost:3000`) · REST API `https://api.cointrac.xyz` (local `http://localhost:8000`) · Streamable HTTP MCP `https://mcp.cointrac.xyz/mcp` (local `http://localhost:8000/mcp`)

---

## Architecture

Every MCP tool and core intelligence REST endpoint calls the exact same async workflow in `apps/intelligence/app/services/intelligence.py`, returning a canonical `EvidenceEnvelope[T]` and persisting a tenant-isolated audit row in Supabase `evidence_records`.

```mermaid
flowchart LR
    Clients["AI Clients, IDEs & Bots<br/>(ChatGPT / Claude / Gemini / Hermes / Cursor / Python)"]
    Proxy["Next.js 16 Control Plane<br/>(/api/cointrac/* server proxy, Workspace, Playground, Admin)"]
    Surface["CoinTrac Intelligence API & MCP<br/>(14 MCP Tools · 6 Resources · 3 Prompts · /v1/* REST · OAuth 2.1 + PKCE)"]
    Quant["Pure Quant & Hidden Gem V1.2 Engine<br/>(metrics, screening, anomalies, regime, sectors, 3-pillar gem scoring)"]
    Adapter["CMC Adapter + 2-Level Cache<br/>(L1 TTLCache + L2 Supabase Fallback + RAM-only BYOK)"]
    CMC["CoinMarketCap Pro API"]
    DB["Supabase PostgreSQL (RLS)<br/>(api_keys, market_assets, cmc_snapshots, evidence_records, hidden_gems, oauth_grants)"]

    Clients --> Surface
    Clients --> Proxy --> Surface
    Surface --> Quant
    Surface --> Adapter
    Adapter --> CMC
    Adapter --> DB
    Surface --> DB
```

### Monorepo Layout

```text
apps/
├── intelligence/   # FastAPI + Streamable HTTP/stdio MCP + OAuth 2.1 PKCE + Pure Quant + Hidden Gems V1.2 + CoinTrac AI
└── web/            # Next.js 16 App Router (Marketing, Playground, Evidence, Connect, /app Workspace, /app/admin)
scripts/
├── probe_cmc.py               # Live CMC endpoint capability prober
└── seed_verified_snapshots.py # Verified snapshot & market_assets seeder
supabase/
├── migrations/                # 001_initial_schema.sql .. 015_cointrac_ai_admin.sql
└── seed.sql
examples/
├── claude_desktop_config.json
├── cursor_mcp_config.json
└── python_rest_client.py
docs/
└── CMC_CAPABILITY_MATRIX.json # Empirically probed CoinMarketCap capability matrix
docker-compose.yml             # Local full-stack orchestration
docker-compose.vps.yml         # Production VPS backend deployment
```

---

## CoinMarketCap API Endpoints Used

All upstream calls pass exclusively through `apps/intelligence/app/adapters/cmc_client.py` with deterministic SHA-256 cache keys, exponential backoff on `429`/`5xx`, credit tracking, quota-profile TTL scaling (`startup` / `basic` / `adaptive`), and `VERIFIED_SNAPSHOT_FALLBACK` when plan limits apply.

| Endpoint | Purpose in CoinTrac | Cache TTL | Credit Cost | Probed Plan Behavior (`2026-11-22`) |
|---|---|---:|---:|---|
| `/v1/cryptocurrency/map` | Canonical symbol → numeric `cmc_id` resolution | 3600s | 0 | `AVAILABLE` (HTTP 200) |
| `/v1/cryptocurrency/listings/latest` | Top 50/150/200 breadth, gainers/losers, anti-chase screener, MAD anomalies, tag-based sector rotation, Hidden Gem universe | 120s | 1 | `AVAILABLE` (HTTP 200) |
| `/v2/cryptocurrency/quotes/latest` | Multi-asset price, market cap, volume, FDV, CEX/DEX volume, 1h–90d returns | 120s | 1 | `AVAILABLE` (HTTP 200) |
| `/v2/cryptocurrency/info` | Canonical asset metadata, tags, and sector context | 3600s | 1 | `AVAILABLE` (HTTP 200) |
| `/v1/global-metrics/quotes/latest` | Total market cap, 24h delta, BTC & ETH dominance | 300s | 1 | `AVAILABLE` (HTTP 200) |
| `/v3/fear-and-greed/latest` | Sentiment score & classification for 4-signal Market Regime | 300s | 1 | `AVAILABLE` (HTTP 200) |
| `/v1/cryptocurrency/categories` & `/v1/cryptocurrency/category` | Sector classification & constituents across 7 sectors including RWA | 900s | 1 | `AVAILABLE` (HTTP 200) |
| `/v5/real-world-assets/map` & `/v5/real-world-assets/assets/list` | RWA asset discovery & universe verification | 900s | 0–1 | `AVAILABLE` (HTTP 200) |
| `/v5/cryptocurrency/derivatives/market-pairs/list/latest` | Derivatives funding, open interest & venue-concentration metrics (falls back to `spot_stress_proxy` when unavailable) | 120s | 1 | `AVAILABLE` on Startup / `PARTIAL` spot proxy on Basic |
| `/v2/cryptocurrency/ohlcv/historical` | 30d aligned daily closes for `sqrt(365)` volatility, max drawdown, beta, correlation vs BTC | 3600s | 1 | `TIER_RESTRICTED` (`403` / CMC `1006`) → `VERIFIED_SNAPSHOT_FALLBACK` or honest `TIER_RESTRICTED` (supports RAM-only BYOK `x-cmc-api-key`) |
| `/v2/cryptocurrency/price-performance-stats/latest` | High/low period stats inside `analyze_asset` | 3600s | 1 | `TIER_RESTRICTED` (`403` / CMC `1006`) → gracefully omitted in `limitations` |

Full 20-endpoint probe output: [`docs/CMC_CAPABILITY_MATRIX.json`](./docs/CMC_CAPABILITY_MATRIX.json).

---

## Visible Evidence of Real CoinMarketCap API Calls

### 1. Controlled Gateway (`apps/intelligence/app/adapters/cmc_client.py`)

```python
response = await client.get(
    endpoint,
    params=params,
    headers={CMC_KEY_HEADER: api_key, "Accept": "application/json"},
)
```

Every `200 OK` response extracts `status.credit_count` and `status.timestamp`, persists a verified fallback snapshot to `cmc_snapshots`, and attaches provenance to the returned `EvidenceEnvelope[T]`. When callers provide `x-cmc-api-key` (BYOK), it remains strictly in request memory and is stripped before storing audit logs.

### 2. Real Sanitized CoinMarketCap Response (`/v2/cryptocurrency/quotes/latest`, SOL `#5426`)

Captured live at `2026-11-22T16:30:13.288Z` (API key stripped):

```json
{
  "status": {
    "timestamp": "2026-11-22T16:30:13.288Z",
    "error_code": 0,
    "credit_count": 1,
    "error_message": null
  },
  "data": {
    "5426": {
      "id": 5426,
      "name": "Solana",
      "symbol": "SOL",
      "circulating_supply": 591961425.5771797,
      "total_supply": 637981257.4857185,
      "max_supply": null,
      "cmc_rank": 7,
      "quote": {
        "USD": {
          "price": 70.42524270088316,
          "market_cap": 41689027065.833664,
          "volume_24h": 1929133748.8008716,
          "cex_volume_24h": 1923625277.019706,
          "dex_volume_24h": 5508471.781165575,
          "percent_change_24h": 0.244238297018,
          "percent_change_7d": -1.315728771641,
          "percent_change_30d": -32.494685138507,
          "fully_diluted_market_cap": 44929984897.05
        }
      }
    }
  }
}
```

### 3. Resulting CoinTrac `EvidenceEnvelope` (`compare_assets` — `ev_1b6a726539`)

Notice how `circulating_supply_pct` (when `max_supply` is `null`) and `annualized_volatility` (when OHLCV is `1006` tier-restricted) remain honestly `null` and are explicitly disclosed in `limitations`. The `engine_version` below reflects the recorded historical capture (`tradeguard-quant-v1.0.0`); current defaults use `cointrac-intelligence-v1.0.0`.

```json
{
  "tool": "compare_assets",
  "engine_version": "tradeguard-quant-v1.0.0",
  "status": "OK",
  "summary": "Compared 3 assets.",
  "data": {
    "quote_currency": "USD",
    "assets": [
      {
        "cmc_id": 5426,
        "symbol": "SOL",
        "name": "Solana",
        "price": 70.42524270088316,
        "market_cap": 41689027065.833664,
        "volume_24h": 1929133748.8008716,
        "volume_to_mcap": 0.046274376846321214,
        "fdv_to_mcap_ratio": 1.0777412681303007,
        "circulating_supply_pct": null,
        "rs_vs_btc_7d": 4.24096007981,
        "composite_momentum_score": 75.0,
        "annualized_volatility": null,
        "max_drawdown": null
      }
    ]
  },
  "methodology": {
    "metrics": [
      "volume_to_mcap",
      "fdv_to_mcap_ratio",
      "relative_strength",
      "annualized_volatility"
    ],
    "observation_window": "latest quotes; daily OHLCV when available",
    "annualization_basis": "365d"
  },
  "evidence": {
    "evidence_id": "ev_1b6a726539",
    "data_mode": "LIVE",
    "freshness": "FRESH",
    "retrieved_at_utc": "2026-11-22T16:30:12.308959Z",
    "source_timestamps": {
      "/v2/cryptocurrency/quotes/latest": "2026-11-22T16:30:13.288000Z"
    },
    "cmc_endpoints_called": [
      "/v2/cryptocurrency/quotes/latest",
      "/v2/cryptocurrency/ohlcv/historical"
    ],
    "cmc_credit_cost": 1,
    "cache_hit": false
  },
  "limitations": [
    "/v2/cryptocurrency/ohlcv/historical is unavailable: HTTP 403 CMC 1006 Plan Upgrade Required"
  ]
}
```

---

## 30-Second Quickstart

### 1. Environment Setup (Zero Leaked Secrets)

```bash
cp .env.example .env
# Fill CMC_API_KEY, SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY (and optional MUSE_API_KEY / OAUTH_*) in .env
# Apply supabase/migrations/001_initial_schema.sql through 015_cointrac_ai_admin.sql and supabase/seed.sql
```

For local Next.js dev outside Docker, create `apps/web/.env.local` (never expose server secrets in `NEXT_PUBLIC_*`):

```dotenv
INTELLIGENCE_API_URL=http://127.0.0.1:8000
NEXT_PUBLIC_MCP_PUBLIC_URL=http://localhost:8000/mcp
NEXT_PUBLIC_SUPABASE_URL=https://your-dev-project.supabase.co
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_your_public_key
```

### 2. Run Locally with Docker Compose

```bash
docker compose up -d --build
curl -sf http://localhost:8000/health
# Open http://localhost:3000 (Home, /playground, /integrations, /connect, /docs, /app Workspace)
```

### 3. Connect AI Clients (Streamable HTTP MCP & OAuth 2.1 + PKCE)

Generate an API key in `/app/keys` (or authenticate remote OAuth 2.1 clients via `/.well-known/oauth-authorization-server`):

**Claude Code CLI:**
```bash
claude mcp add --transport http cointrac http://localhost:8000/mcp \
  --header "Authorization: Bearer <YOUR_COINTRAC_API_KEY>"
```

**Cursor / ChatGPT / Hermes (`examples/cursor_mcp_config.json`):**
```json
{
  "mcpServers": {
    "cointrac": {
      "url": "http://localhost:8000/mcp",
      "transport": "streamable_http",
      "headers": {
        "Authorization": "Bearer <YOUR_COINTRAC_API_KEY>"
      }
    }
  }
}
```

### 4. Connect Claude Desktop (`stdio` MCP)

Copy [`examples/claude_desktop_config.json`](./examples/claude_desktop_config.json) and replace `/ABSOLUTE/PATH/TO/REPO` with your local repository path:

```json
{
  "mcpServers": {
    "cointrac": {
      "command": "/ABSOLUTE/PATH/TO/REPO/apps/intelligence/.venv/bin/python",
      "args": ["-m", "app.mcp.stdio_entry"],
      "cwd": "/ABSOLUTE/PATH/TO/REPO/apps/intelligence",
      "env": {
        "PYTHONPATH": "/ABSOLUTE/PATH/TO/REPO/apps/intelligence"
      }
    }
  }
}
```

### 5. Call the REST API from Python or cURL

```bash
curl -sf \
  -H "x-cointrac-key: <YOUR_COINTRAC_API_KEY>" \
  -H "Content-Type: application/json" \
  -d '{"symbols": ["SOL", "AVAX", "NEAR"]}' \
  http://localhost:8000/v1/intelligence/compare-assets
```

Runnable Python example: [`examples/python_rest_client.py`](./examples/python_rest_client.py).

---

## MCP & REST Capabilities Surface

### MCP Surface (`14 Tools · 6 Resources · 3 Prompts`)

- **10 Core Market Intelligence Tools (`EvidenceEnvelope[T]` + typed `outputSchema`):**
  `get_market_overview`, `analyze_market_regime`, `scan_market_movers`, `compare_assets`, `analyze_asset`, `analyze_momentum`, `detect_market_anomalies`, `analyze_sector_rotation`, `get_historical_performance`, `analyze_derivatives`
- **3 Hidden Gem Discovery V1.2 Tools (0 CMC credits, scoped read-only):**
  `list_hidden_gem_candidates`, `get_hidden_gem_detail`, `get_hidden_gem_quality_stats`
- **1 Platform Capability Tool (0 CMC credits):**
  `get_capabilities`
- **6 Resources (`application/json` — 3 static + 3 URI templates):**
  - Static (`resources/list`): `cointrac://market/overview`, `cointrac://market/trending`, `cointrac://market/sectors`
  - URI Templates (`resources/templates/list`): `cointrac://assets/{symbol}/profile`, `cointrac://evidence/{evidence_id}`, `cointrac://hidden-gems/candidates/{candidate_id}`
- **3 Prompts:**
  `daily-market-briefing`, `asset-due-diligence(symbol, peers)`, `market-risk-review(symbols)` *(MCP prompt parameters are passed as strings, e.g. `symbols: "BTC,ETH,SOL"`)*

### REST API Route Groups (`/v1/*`)

- `/v1/intelligence/*` & `/v1/capabilities` — 10 market intelligence endpoints + plan capability/budget probe (`x-cointrac-key` / Bearer)
- `/v1/hidden-gems/*` — Async scan enqueue (`POST /scans` with `Idempotency-Key`), scan cancellation, filtered candidates, 3-pillar candidate detail, forward `T+1/3/7/14/30d` quality stats, watchlists, and alert rules
- `/v1/ai/*` — Verified-session CoinTrac AI Analyst (`Muse Spark 1.3`) status & chat routes
- `/v1/keys/*`, `/v1/evidence/*`, `/v1/usage`, `/v1/mcp/status`, `/v1/admin/*` — API key management, tenant-isolated evidence inspector, telemetry, OAuth/MCP status, and Super Admin governance

---

## Production Deployment Notes

### Backend VPS (FastAPI + MCP over HTTPS)
1. Deploy `apps/intelligence` via [`docker-compose.vps.yml`](./docker-compose.vps.yml) behind Caddy or Nginx with TLS (`https://api.cointrac.xyz` and `https://mcp.cointrac.xyz`).
2. **Disable proxy buffering on `/mcp`** so Streamable HTTP never stalls:
   ```nginx
   location /mcp {
       proxy_pass http://127.0.0.1:8000/mcp;
       proxy_http_version 1.1;
       proxy_buffering off;
       proxy_cache off;
       proxy_read_timeout 300s;
       proxy_set_header Host $host;
       proxy_set_header X-Forwarded-Proto $scheme;
   }
   ```
3. Configure OAuth 2.1 + PKCE & public hosts outside git (`.env` / host secrets): `PUBLIC_API_BASE_URL`, `REMOTE_MCP_PUBLIC_URL`, `OAUTH_ISSUER`, `OAUTH_RESOURCE`, `OAUTH_SIGNING_KEY_PATH`, `OAUTH_DATABASE_URL`, `TRUSTED_HOSTS`, and `CORS_ORIGINS`.
4. Optionally schedule a daily cron job to refresh fallback snapshots:
   ```cron
   0 23 * * * cd /srv/cointrac && .venv/bin/python scripts/seed_verified_snapshots.py >> /var/log/cointrac-seed.log 2>&1
   ```

### Frontend Vercel (`apps/web`)
Set root directory to `apps/web` and configure:
- `INTELLIGENCE_API_URL=https://api.<your-domain>` *(server-only)*
- `SANDBOX_API_KEY=<server-sandbox-key>` *(server-only, used only by `/api/cointrac/*` for unauthenticated Playground presets)*
- `NEXT_PUBLIC_SUPABASE_URL=https://<your-project>.supabase.co`
- `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=<your-supabase-publishable-key>`
- `NEXT_PUBLIC_MCP_PUBLIC_URL=https://mcp.<your-domain>/mcp`
- `NEXT_PUBLIC_SITE_URL=https://<your-web-domain>`

---

## CMC API Feedback Summary

- **What the API Made Possible:** Zero-credit canonical ID mapping (`/v1/cryptocurrency/map`), rich multi-timeframe + CEX/DEX volume fields inside 1-credit quote/listing calls, v3 Fear & Greed + Global Metrics for deterministic regime detection, and live v5 RWA & Derivatives endpoints.
- **Where It Got in the Way:** Startup-tier `1006` walls on `/v2/cryptocurrency/ohlcv/historical` and `/v2/cryptocurrency/price-performance-stats/latest`, all-or-nothing `HTTP 400` failure on `/v1/cryptocurrency/map?symbol=...` when one ticker is rebranded/unknown, inconsistent `status.error_code` (`0` vs `null`) across `v1`/`v2` vs `v3`/`v4`/`v5`, and divergent `data` container shapes requiring a dedicated normalization layer.

---

## Testing & Quality Gates

```bash
# Python intelligence engine (apps/intelligence)
cd apps/intelligence
ruff check .
pytest -v

# Next.js 16 Control Plane (apps/web)
cd apps/web
npx tsc --noEmit
npm run lint
npm test
npm run build
```
