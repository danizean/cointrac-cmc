import type { Locale } from "./i18n";

export interface PricingPlan {
  id: "free" | "basic" | "standard" | "pro";
  name: string;
  badge: string;
  price: string;
  period: string;
  description: string;
  features: string[];
  ctaLabel: string;
  ctaHref: string;
  highlighted?: boolean;
  comingSoon?: boolean;
  checkout?: boolean;
}

export interface PricingFaqItem {
  question: string;
  answer: string;
}

export interface QuotaHighlight {
  label: string;
  value: string;
  detail: string;
}

export interface PricingCopy {
  eyebrow: string;
  title: string;
  lede: string;
  freeBanner: string;
  plansHeading: string;
  plans: PricingPlan[];
  quotasHeading: string;
  quotas: QuotaHighlight[];
  byokEyebrow: string;
  byokTitle: string;
  byokBody: string;
  byokPlaygroundCta: string;
  byokDocsCta: string;
  faqTitle: string;
  faq: PricingFaqItem[];
}

export const PRICING_COPY: Record<Locale, PricingCopy> = {
  en: {
    eyebrow: "Transparent Pricing & Quotas",
    title: "Free while in beta. Clear limits and zero hidden credit traps.",
    lede: "Every verified account includes 10 intelligence REST endpoints, Hidden Gem Discovery, Streamable HTTP MCP access (14 tools, 6 resources, 3 prompts), and audited EvidenceEnvelope logs.",
    freeBanner:
      "Currently free to use — no paid checkout or credit card is required. Cached hits spend 0 CoinTrac credits.",
    plansHeading: "CoinTrac Plans",
    plans: [
      {
        id: "free",
        name: "Free Developer",
        badge: "Active Now",
        price: "$0",
        period: "/ month",
        description:
          "Full access to the deterministic intelligence engine and remote MCP server for personal apps, Claude, ChatGPT, and Gemini.",
        features: [
          "Up to 5 active API keys per account",
          "60 requests / minute per account (shared across active keys)",
          "10 core intelligence REST endpoints + Hidden Gem Discovery + /v1/capabilities",
          "14 MCP tools, 6 resources (3 static + 3 templates), 3 prompts",
          "Hidden Gem v1.3.1 scoring (Momentum, Tradeability, Risk + Decision Bands)",
          "CoinTrac AI Analyst (evidence-grounded daily allowance)",
          "0 credits billed on CoinTrac response cache hits",
        ],
        ctaLabel: "Create free account",
        ctaHref: "/signup",
        highlighted: true,
        comingSoon: false,
      },
      {
        id: "pro",
        name: "Paid & Team Plans",
        badge: "Coming soon",
        price: "Coming soon",
        period: "",
        description:
          "Paid monthly scan quotas and team throughput tiers are temporarily hidden while the Free Developer tier remains active.",
        features: [
          "Same 10 intelligence REST endpoints and 14 MCP tools",
          "Higher monthly Hidden Gem scan and burst allowances",
          "Extended audit retention and team workspace controls",
          "Paid checkout will open in a later release",
        ],
        ctaLabel: "Planned — free tier covers beta",
        ctaHref: "/signup",
        comingSoon: true,
      },
    ],
    quotasHeading: "Credit & Quota Rules",
    quotas: [
      {
        label: "API Key Ceiling",
        value: "5 keys · 60 req/m",
        detail: "Each verified account can mint up to 5 active keys with scoped revocation and a shared account rate limit.",
      },
      {
        label: "Response Cache",
        value: "0 CMC credits",
        detail: "Cache hits set cache_hit: true and spend zero upstream credits while keeping original timestamps.",
      },
      {
        label: "Zero-Credit Reads",
        value: "Capabilities & Gems",
        detail: "/v1/capabilities, get_capabilities, and account-scoped Hidden Gem MCP reads consume 0 CMC credits.",
      },
      {
        label: "BYOK Key Handling",
        value: "RAM-only · No logs",
        detail: "x-cmc-api-key stays strictly in request memory for upstream CMC calls and is stripped from audit logs.",
      },
    ],
    byokEyebrow: "Upstream CMC Limits & BYOK",
    byokTitle: "Need 365-day historical OHLCV, beta, or v5 derivatives?",
    byokBody:
      "Basic and Startup may call /v5/cryptocurrency/ohlcv/historical (daily candles, USD convert_id 2781) and /v1/k-line/candles. get_historical_performance uses the id-based v5 series. A live HTTP 403 still returns TIER_RESTRICTED with null risk metrics, and analyze_derivatives can fall back to a spot-stress proxy. Trending and listings/new stay Startup-only.",
    byokPlaygroundCta: "Test BYOK in Playground",
    byokDocsCta: "Read auth & tier docs",
    faqTitle: "Pricing & quota questions",
    faq: [
      {
        question: "Do I need a credit card to use CoinTrac right now?",
        answer:
          "No. CoinTrac is free to use right now with no paid checkout or credit card required. Register with your email to generate up to 5 active API keys.",
      },
      {
        question: "Do cached tool calls count against credits?",
        answer:
          "Response cache hits return cache_hit: true and spend 0 CoinTrac/CMC upstream credits, while still preserving source timestamps and freshness labels.",
      },
      {
        question: "Does CoinTrac include CoinTrac AI Analyst in the free tier?",
        answer:
          "Yes, verified accounts get an isolated daily request and token allowance for CoinTrac AI Analyst, separate from the deterministic Python calculation engine.",
      },
      {
        question: "Is my BYOK x-cmc-api-key stored or logged?",
        answer:
          "No. When supplied via Playground or REST headers, x-cmc-api-key stays strictly in memory for the upstream request and is stripped from evidence_records and logs.",
      },
    ],
  },
  id: {
    eyebrow: "Harga & Kuota Transparan",
    title: "Gratis selama masa beta. Batas jelas tanpa jebakan kredit.",
    lede: "Setiap akun terverifikasi langsung memperoleh akses 10 endpoint REST intelijen, Hidden Gem Discovery, server MCP (14 tool, 6 resource, 3 prompt), serta bukti EvidenceEnvelope yang teraudit.",
    freeBanner:
      "Saat ini gratis digunakan — tidak ada checkout berbayar atau kartu kredit yang dibutuhkan. Hit cache memakai 0 kredit CoinTrac.",
    plansHeading: "Paket CoinTrac",
    plans: [
      {
        id: "free",
        name: "Free Developer",
        badge: "Aktif Sekarang",
        price: "$0",
        period: "/ bulan",
        description:
          "Akses penuh ke mesin intelijen deterministik dan server MCP remote untuk aplikasi pribadi, Claude, ChatGPT, maupun Gemini.",
        features: [
          "Hingga 5 API key aktif per akun",
          "60 request / menit per akun (dibagi bersama antar kunci aktif)",
          "10 endpoint REST intelijen inti + Hidden Gem v1.3.1 + /v1/capabilities",
          "14 tool MCP, 6 resource (3 statis + 3 template), 3 prompt",
          "Skoring Hidden Gem v1.3.1 (Momentum, Tradeability, Risk + Decision Band)",
          "CoinTrac AI Analyst (kuota harian berbasis bukti)",
          "0 kredit terpakai saat mengenai cache respons CoinTrac",
        ],
        ctaLabel: "Buat akun gratis",
        ctaHref: "/signup",
        highlighted: true,
        comingSoon: false,
      },
      {
        id: "pro",
        name: "Paket Berbayar & Tim",
        badge: "Segera hadir",
        price: "Segera hadir",
        period: "",
        description:
          "Paket kuota scan bulanan dan kapasitas tim disembunyikan sementara selagi paket Free Developer aktif digunakan.",
        features: [
          "10 endpoint REST intelijen dan 14 tool MCP yang sama",
          "Kuota scan Hidden Gem bulanan dan burst lebih tinggi",
          "Retensi audit lebih panjang dan kontrol workspace tim",
          "Checkout berbayar akan dibuka pada rilis berikutnya",
        ],
        ctaLabel: "Segera hadir — paket gratis aktif saat beta",
        ctaHref: "/signup",
        comingSoon: true,
      },
    ],
    quotasHeading: "Aturan Kredit & Kuota",
    quotas: [
      {
        label: "Batas API Key",
        value: "5 kunci · 60 req/m",
        detail: "Setiap akun terverifikasi dapat membuat hingga 5 kunci aktif dengan pencabutan granular dan kuota rate limit bersama per akun.",
      },
      {
        label: "Cache Respons",
        value: "0 kredit CMC",
        detail: "Cache hit menandai cache_hit: true tanpa memotong kredit upstream sambil tetap menjaga timestamp asli sumber.",
      },
      {
        label: "Read Tanpa Kredit",
        value: "Capabilities & Gems",
        detail: "/v1/capabilities, get_capabilities, dan pembacaan Hidden Gem berbasis akun lewat MCP memakan 0 kredit CMC.",
      },
      {
        label: "Keamanan BYOK",
        value: "Hanya RAM · Tanpa log",
        detail: "Header x-cmc-api-key hanya berada di memori saat panggilan upstream dan otomatis dihapus dari evidence_records.",
      },
    ],
    byokEyebrow: "Batas Tier CMC & BYOK",
    byokTitle: "Butuh data OHLCV historis 365 hari, beta, atau derivatif v5?",
    byokBody:
      "Basic dan Startup boleh memanggil /v5/cryptocurrency/ohlcv/historical (candle harian, convert_id USD 2781) dan /v1/k-line/candles. get_historical_performance memakai seri v5 berbasis id. HTTP 403 yang benar tetap mengembalikan TIER_RESTRICTED dengan metrik risiko null, dan analyze_derivatives bisa jatuh ke proxy spot-stress. Trending dan listings/new tetap khusus Startup.",
    byokPlaygroundCta: "Uji BYOK di Playground",
    byokDocsCta: "Baca panduan auth & tier",
    faqTitle: "Pertanyaan soal harga & kuota",
    faq: [
      {
        question: "Apakah saya butuh kartu kredit untuk memakai CoinTrac sekarang?",
        answer:
          "Tidak. CoinTrac gratis digunakan saat ini tanpa checkout berbayar maupun kartu kredit. Daftar dengan email Anda untuk membuat hingga 5 API key aktif.",
      },
      {
        question: "Apakah panggilan tool yang terkena cache memotong kredit?",
        answer:
          "Hit cache respons mengembalikan cache_hit: true dengan biaya 0 kredit CoinTrac/CMC, sekaligus tetap menyertakan timestamp sumber dan status kesegaran.",
      },
      {
        question: "Apakah CoinTrac AI Analyst termasuk di akun gratis?",
        answer:
          "Ya, akun terverifikasi mendapat kuota harian terisolasi untuk CoinTrac AI Analyst yang terpisah dari mesin kalkulasi Python deterministik.",
      },
      {
        question: "Apakah kunci BYOK x-cmc-api-key saya disimpan di server?",
        answer:
          "Tidak. Kunci x-cmc-api-key hanya dipakai di memori untuk panggilan upstream dan otomatis dihapus dari baris evidence_records maupun log.",
      },
    ],
  },
};
