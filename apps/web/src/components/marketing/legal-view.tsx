"use client";

import { ArrowLeft, Mail, Scale, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { TradingDisclaimer } from "@/components/trading-disclaimer";
import { publicOpenApiDocsUrl } from "@/lib/catalog";
import { useAppPreferences } from "../app-preferences";

interface LegalSection {
  id: string;
  title: string;
  body: string;
  items?: string[];
}

interface LegalContent {
  eyebrow: string;
  title: string;
  lede: string;
  updated: string;
  sections: LegalSection[];
}

const PRIVACY: Record<"en" | "id", LegalContent> = {
  en: {
    eyebrow: "Trust & Privacy",
    title: "Privacy Policy",
    lede: "How CoinTrac handles account credentials, API keys, BYOK upstream headers, workspace records, and AI Analyst requests.",
    updated: "Last updated: December 2, 2026",
    sections: [
      {
        id: "account-auth",
        title: "1. Account, Session & Preferences Data",
        body: "When you sign up for CoinTrac, authentication and session state are managed through Supabase Auth using your email address and user UUID. OAuth 2.1 + PKCE authorizations for remote MCP clients bind strictly to your verified user session and HttpOnly cookies on api.cointrac.xyz.",
        items: [
          "Interface preferences such as selected language (tg_locale), theme mode, and sidebar collapse state are stored locally in browser cookies or localStorage without third-party advertising trackers.",
        ],
      },
      {
        id: "api-keys-byok",
        title: "2. API Keys & BYOK Credentials",
        body: "CoinTrac API keys are stored using SHA-256 cryptographic hashes; plaintext keys are shown only once at creation time.",
        items: [
          "Optional CoinMarketCap BYOK headers (x-cmc-api-key) are forwarded in memory per request and are never stored in the database, AI prompts, or browser bundle.",
          "Sanitized request audit records strip Authorization headers, API keys, and upstream credentials before persistence.",
        ],
      },
      {
        id: "evidence-workspace",
        title: "3. Evidence, Hidden Gems & Usage Records",
        body: "Intelligence calls and workspace workflows persist scoped audit telemetry tied strictly to your user_id via PostgreSQL Row-Level Security (RLS) so other accounts cannot view or query your records.",
        items: [
          "Every tool invocation writes an EvidenceEnvelope[T] audit entry (tool name, endpoints called, timestamps, credit cost, and limitations) scoped to your account.",
          "Hidden Gem Discovery v1.3.1 scan runs, scored candidates, watchlists, alert rules, and T+1/3/7/14/30d outcome checkpoints persist within your private workspace.",
        ],
      },
      {
        id: "processors-ai",
        title: "4. Infrastructure, Upstream Data & CoinTrac AI Analyst",
        body: "CoinTrac runs deterministic Python analytics on self-hosted API/MCP servers (api.cointrac.xyz / mcp.cointrac.xyz), Next.js hosting (cointrac.xyz), Supabase PostgreSQL, and CoinMarketCap upstream endpoints.",
        items: [
          "When you invoke CoinTrac AI Analyst in /app/ai, your prompt and sanitized deterministic tool outputs (EvidenceEnvelope[T]) are sent to the configured inference provider (Muse Spark 1.3) under per-user daily quota accounting.",
          "AI chat transcripts in the workspace are stored in this browser's localStorage so you can resume them on the same device. They are not a server-side archive. Use Clear local history in the chat sidebar to delete them.",
          "Account API keys, Supabase tokens, and BYOK x-cmc-api-key headers are never transmitted to AI model providers.",
        ],
      },
      {
        id: "contact-requests",
        title: "5. Contact & Account Requests",
        body: "To request key revocation assistance, data export, or account deletion, contact support@cointrac.xyz from the email registered to your account.",
      },
    ],
  },
  id: {
    eyebrow: "Kepercayaan & Privasi",
    title: "Kebijakan Privasi",
    lede: "Bagaimana CoinTrac mengelola akun, API key, header BYOK CoinMarketCap, data workspace, dan permintaan CoinTrac AI Analyst.",
    updated: "Diperbarui: 2 Desember 2026",
    sections: [
      {
        id: "account-auth",
        title: "1. Data Akun, Sesi & Preferensi Antarmuka",
        body: "Saat Anda mendaftar di CoinTrac, sesi login dan identitas dikelola melalui Supabase Auth memakai alamat email dan UUID pengguna. Persetujuan OAuth 2.1 + PKCE untuk klien MCP remote terikat pada sesi pengguna terverifikasi serta cookie HttpOnly di api.cointrac.xyz.",
        items: [
          "Preferensi antarmuka seperti pilihan bahasa (tg_locale), mode tema, dan status sidebar disimpan secara lokal di cookie/localStorage browser tanpa pelacak iklan pihak ketiga.",
        ],
      },
      {
        id: "api-keys-byok",
        title: "2. API Key & Kredensial BYOK",
        body: "API key CoinTrac disimpan dalam bentuk hash SHA-256; key asli hanya ditampilkan satu kali saat dibuat.",
        items: [
          "Header BYOK CoinMarketCap opsional (x-cmc-api-key) hanya diteruskan di memori per permintaan dan tidak pernah disimpan ke database, prompt AI, maupun bundle browser.",
          "Pencatatan bukti selalu melakukan sanitasi terhadap header Authorization, API key, dan kredensial lain sebelum disimpan.",
        ],
      },
      {
        id: "evidence-workspace",
        title: "3. Catatan Bukti (Evidence), Hidden Gems & Log Penggunaan",
        body: "Pemanggilan intelijen dan alur kerja workspace menyimpan telemetri audit yang terisolasi pada user_id Anda melalui PostgreSQL Row-Level Security (RLS) sehingga akun lain tidak dapat mengakses data Anda.",
        items: [
          "Setiap pemanggilan tool mencatat audit EvidenceEnvelope[T] (nama tool, endpoint upstream, timestamp, kredit CMC, dan limitations) milik akun Anda.",
          "Hasil scan Hidden Gem Discovery v1.3.1, kandidat terskor, watchlist, aturan alert, dan checkpoint evaluasi T+1/3/7/14/30 hari disimpan terisolasi di workspace akun Anda.",
        ],
      },
      {
        id: "processors-ai",
        title: "4. Infrastruktur, Sumber Pasar & CoinTrac AI Analyst",
        body: "CoinTrac menjalankan analitik Python deterministik pada server API/MCP (api.cointrac.xyz / mcp.cointrac.xyz), frontend Next.js (cointrac.xyz), PostgreSQL Supabase, serta endpoint CoinMarketCap.",
        items: [
          "Saat Anda menggunakan CoinTrac AI Analyst di /app/ai, pertanyaan Anda beserta hasil tool deterministik tersanitasi (EvidenceEnvelope[T]) dikirim ke penyedia inferensi terkonfigurasi (Muse Spark 1.3) dengan penghitungan kuota harian per akun.",
          "Transkrip chat AI di workspace disimpan di localStorage browser ini agar bisa dilanjutkan di perangkat yang sama. Itu bukan arsip di server. Gunakan Hapus riwayat lokal di sidebar chat untuk menghapusnya.",
          "API key akun, token Supabase, dan header BYOK x-cmc-api-key tidak pernah dikirim ke penyedia model AI.",
        ],
      },
      {
        id: "contact-requests",
        title: "5. Kontak & Permintaan Data",
        body: "Untuk bantuan pencabutan akses, ekspor catatan bukti, atau penghapusan akun, hubungi support@cointrac.xyz dari email yang terdaftar.",
      },
    ],
  },
};

const TERMS: Record<"en" | "id", LegalContent> = {
  en: {
    eyebrow: "Terms & Disclosures",
    title: "Terms of Service",
    lede: "Scope of service, data accuracy disclosures, Hidden Gem & AI limits, rate limits, and non-advisory rules for using CoinTrac.",
    updated: "Last updated: November 30, 2026",
    sections: [
      {
        id: "read-only-scope",
        title: "1. Read-Only Market Intelligence (No Financial Advice)",
        body: "CoinTrac provides deterministic quantitative formatting and market intelligence over CoinMarketCap data via REST and MCP. CoinTrac is not a broker, exchange, custodian, or investment advisor and never executes orders or manages funds.",
      },
      {
        id: "missing-data-tiers",
        title: "2. Honest Missing Data & Upstream Plan Limits",
        body: "Upstream metrics depend on CoinMarketCap availability and tier entitlements.",
        items: [
          "Missing prices, volumes, or historical volatility/drawdown series remain null and are documented in limitations rather than replaced with zero.",
          "Historical OHLCV uses /v5/cryptocurrency/ohlcv/historical, which Basic and Startup may call. A live HTTP 403 leaves those metrics null.",
          "Derivatives open interest reflects sampled pairs reported by CoinMarketCap v5 and falls back transparently to a spot-stress proxy when unavailable.",
        ],
      },
      {
        id: "hidden-gems-ai",
        title: "3. Hidden Gem v1.3.1 & CoinTrac AI Analyst Disclosures",
        body: "Experimental discovery scoring and AI synthesis tools remain informational decision-support aids only.",
        items: [
          "Hidden Gem v1.3.1 scores (Momentum, Tradeability, Risk pillars), Decision Bands, and historical T+1/3/7/14/30d outcome checkpoints reflect past or heuristic snapshots—not future profit guarantees or slippage-free execution signals.",
          "CoinTrac AI Analyst queries operate within isolated daily request and token allowances and may simplify or omit context; always verify outputs against the cited evidence_id and primary market data.",
        ],
      },
      {
        id: "quotas-acceptable-use",
        title: "4. Quotas & Acceptable Use",
        body: "Standard free accounts include up to 5 active API keys and a shared rate limit of 60 requests per minute per account (shared across active keys). Automated abuse, scraping beyond rate limits, or bypassing authentication controls is prohibited.",
      },
      {
        id: "availability-contact",
        title: "5. Availability, Liability & Support Contact",
        body: "CoinTrac is provided on an 'as-is' and 'as-available' basis. Check api.cointrac.xyz/health or the header status indicator for live API reachability. You remain solely responsible for any trading, research, or application decisions. Questions or incident reports can be sent to support@cointrac.xyz.",
      },
    ],
  },
  id: {
    eyebrow: "Ketentuan & Pengungkapan",
    title: "Ketentuan Layanan",
    lede: "Batasan layanan, transparansi keterbatasan data, pengungkapan Hidden Gem & AI, kuota request, dan disclaimer non-nasihat keuangan CoinTrac.",
    updated: "Diperbarui: 30 November 2026",
    sections: [
      {
        id: "read-only-scope",
        title: "1. Intelijen Pasar Read-Only (Bukan Nasihat Keuangan)",
        body: "CoinTrac hanya menyajikan pemrosesan kuantitatif deterministik atas data CoinMarketCap melalui REST dan MCP. CoinTrac bukan bursa, pialang, kustodian, maupun penasihat investasi dan tidak mengeksekusi order apa pun.",
      },
      {
        id: "missing-data-tiers",
        title: "2. Keterbatasan Data & Paket CoinMarketCap",
        body: "Ketersediaan metrik bergantung pada respons upstream CoinMarketCap dan hak paket yang aktif.",
        items: [
          "Harga, volume, atau metrik volatilitas/drawdown yang tidak tersedia tetap bernilai null dan dijelaskan di field limitations—tidak pernah diganti angka 0.",
          "OHLCV historis memakai /v5/cryptocurrency/ohlcv/historical, yang boleh dipanggil Basic dan Startup. HTTP 403 yang benar membuat metrik itu null.",
          "Open interest derivatif mencerminkan sampel pasangan CoinMarketCap v5 dan beralih jujur ke proxy spot-stress bila data derivatif tidak tersedia.",
        ],
      },
      {
        id: "hidden-gems-ai",
        title: "3. Pengungkapan Hidden Gem v1.3.1 & CoinTrac AI Analyst",
        body: "Skoring discovery eksperimental dan sintesis AI semata-mata merupakan alat bantu informasi.",
        items: [
          "Skor Hidden Gem v1.3.1 (pilar Momentum, Tradeability, Risk), Decision Band, dan checkpoint outcome T+1/3/7/14/30 hari mencerminkan snapshot historis/heuristik—bukan jaminan profit maupun sinyal eksekusi bebas slippage.",
          "CoinTrac AI Analyst beroperasi dalam kuota harian terisolasi dan berpotensi menyederhanakan konteks; selalu verifikasi hasil AI terhadap evidence_id dan data sumber.",
        ],
      },
      {
        id: "quotas-acceptable-use",
        title: "4. Kuota & Penggunaan Wajar",
        body: "Akun gratis standar mencakup hingga 5 API key aktif dengan batas 60 request/menit per akun (dibagi antar API key aktif). Penyalahgunaan kuota, upaya melewati batas rate limit, atau akses tidak sah dilarang.",
      },
      {
        id: "availability-contact",
        title: "5. Ketersediaan, Tanggung Jawab & Kontak",
        body: "Layanan disediakan apa adanya ('as-is'). Anda dapat memantau status API secara langsung di api.cointrac.xyz/health atau indikator status di situs. Seluruh keputusan riset maupun trading sepenuhnya menjadi tanggung jawab pengguna. Hubungi support@cointrac.xyz untuk pertanyaan atau laporan keamanan.",
      },
    ],
  },
};

export function LegalView({ kind }: { kind: "privacy" | "terms" }) {
  const { locale } = useAppPreferences();
  const content = (kind === "privacy" ? PRIVACY : TERMS)[locale];
  const Icon = kind === "privacy" ? ShieldCheck : Scale;
  const healthUrl = `${publicOpenApiDocsUrl().replace(/\/docs$/, "")}/health`;

  return (
    <main id="content" className="relative overflow-x-clip">
      <div className="ct-hero-glow relative border-b border-border/80">
        <div
          aria-hidden="true"
          className="ct-grid-backdrop pointer-events-none absolute inset-x-0 top-0 h-[320px]"
        />
        <div className="relative mx-auto w-full max-w-[960px] px-4 pb-10 pt-8 sm:px-6 sm:pb-12 sm:pt-12 lg:px-8 lg:pt-16">
          <Link
            href="/"
            className="inline-flex min-h-10 items-center gap-1.5 font-mono text-xs text-muted-foreground transition-colors hover:text-foreground"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{locale === "id" ? "Kembali ke beranda" : "Back to home"}</span>
          </Link>

          <div className="mt-4 inline-flex items-center gap-2 rounded-full border border-primary/35 bg-primary/10 px-3 py-1 font-mono text-[11px] font-semibold uppercase tracking-[0.12em] text-link sm:mt-5">
            <Icon className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{content.eyebrow}</span>
          </div>

          <h1 className="mt-4 text-[32px] font-semibold leading-[1.1] tracking-[-0.03em] text-foreground sm:text-5xl">
            {content.title}
          </h1>
          <p className="mt-4 max-w-2xl text-[15px] leading-relaxed text-muted-foreground sm:text-base">
            {content.lede}
          </p>
          <p className="mt-3 font-mono text-xs text-subtle-foreground">{content.updated}</p>

          <nav
            aria-label={locale === "id" ? "Daftar isi bagian" : "Section navigation"}
            className="mt-5 flex max-w-full items-center gap-2 overflow-x-auto pb-1 sm:flex-wrap"
          >
            {kind === "terms" ? (
              <a
                href="#risk-disclosure"
                className="inline-flex min-h-8 shrink-0 items-center whitespace-nowrap rounded-full border border-primary/35 bg-primary/10 px-3 font-mono text-[11px] font-medium text-link transition-colors hover:bg-primary/15"
              >
                {locale === "id" ? "Pengungkapan Risiko" : "Risk Disclosure"}
              </a>
            ) : null}
            {content.sections.map((section) => (
              <a
                key={section.id}
                href={`#${section.id}`}
                className="inline-flex min-h-8 shrink-0 items-center whitespace-nowrap rounded-full border border-border bg-card/70 px-3 font-mono text-[11px] font-medium text-muted-foreground transition-colors hover:border-border-strong hover:text-foreground"
              >
                {section.title}
              </a>
            ))}
          </nav>
        </div>
      </div>

      <div className="mx-auto w-full max-w-[960px] space-y-4 px-4 py-8 sm:space-y-5 sm:px-6 sm:py-12 lg:px-8">
        {kind === "terms" ? (
          <TradingDisclaimer variant="detailed" id="risk-disclosure" showTermsLink={false} />
        ) : null}
        {content.sections.map((section) => (
          <section
            key={section.id}
            id={section.id}
            className="ct-surface-card scroll-mt-24 rounded-[16px] p-5 sm:p-6"
          >
            <h2 className="text-lg font-semibold tracking-tight text-foreground">
              {section.title}
            </h2>
            <p className="mt-2.5 text-sm leading-relaxed text-muted-foreground">{section.body}</p>
            {section.items ? (
              <ul className="mt-3 list-disc space-y-1.5 pl-5 text-sm leading-relaxed text-muted-foreground">
                {section.items.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            ) : null}
          </section>
        ))}

        <div className="ct-surface-featured flex flex-col items-start justify-between gap-4 rounded-[16px] p-5 sm:flex-row sm:items-center">
          <div className="flex items-center gap-3">
            <Mail className="h-4 w-4 shrink-0 text-link" aria-hidden="true" />
            <span className="text-sm text-muted-foreground">
              {locale === "id" ? "Kontak resmi CoinTrac:" : "Official CoinTrac contact:"}{" "}
              <a
                href="mailto:support@cointrac.xyz"
                className="font-mono font-semibold text-link hover:underline"
              >
                support@cointrac.xyz
              </a>
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-4 font-mono text-xs">
            <Link
              href={kind === "privacy" ? "/terms" : "/privacy"}
              className="inline-flex min-h-9 items-center text-link hover:underline"
            >
              {kind === "privacy"
                ? locale === "id"
                  ? "Ketentuan Layanan"
                  : "Terms of Service"
                : locale === "id"
                  ? "Kebijakan Privasi"
                  : "Privacy Policy"}
            </Link>
            <a
              href={healthUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex min-h-9 items-center text-muted-foreground transition-colors hover:text-foreground"
            >
              API Health ↗
            </a>
          </div>
        </div>
      </div>
    </main>
  );
}
