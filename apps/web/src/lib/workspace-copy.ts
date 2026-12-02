import type { Locale } from "./i18n";

const COPY = {
  en: {
    product: "Intelligence",
    intelligence: "Intelligence",
    developer: "Developer tools",
    signedIn: "Signed in",
    signOut: "Sign out",
    openMenu: "Open navigation",
    closeMenu: "Close navigation",
    collapseSidebar: "Collapse sidebar",
    expandSidebar: "Expand sidebar",
    skip: "Skip to content",
    run: "Run analysis",
    running: "Running",
    refresh: "Refresh",
    report: "Result",
    raw: "Raw JSON",
    signIn: "Sign in to run",
    signInBody: "Sign in to execute live requests with your account session. You can still preview tools and cURL/MCP payloads below.",
    emptyEvidence: "No evidence records belong to this account yet.",
    emptyEvidenceHint: "Run an analysis. The evidence id on the result is readable only by this account.",
    recentEvidence: "Your evidence",
    next: "Continue",
    limitations: "A missing value stays blank. Cached and fallback results are labeled and are not a live tick.",
    sessionFailed: "Unable to verify your login session right now. Please refresh the page or try again.",
    overviewBody: "Live market summary, account status, and recent saved responses.",
    marketBody: "Live crypto market cap, dominance, sentiment, and market regime.",
    assetsBody: "Compare coin prices, liquidity, momentum, and fundamentals.",
    moversBody: "Rank liquid names from the top listings by past returns, relative strength, or turnover. The rank is a screen, not a trade entry.",
    anomaliesBody: "Spot unusual volume spikes, price moves, and BTC divergences.",
    sectorsBody: "Compare performance across DeFi, AI, L1, L2, Gaming, RWA, and Memes.",
    derivativesBody:
      "Check sampled perp-pair open interest, funding rates, and spot-stress proxies (venue aggregates are market-wide context).",
    historicalBody:
      "Review cumulative return, annualized volatility, beta, correlation, and max drawdown from daily closes.",
    mcpNote:
      "These pages call the 10 core REST tools. The MCP server exposes 14 tools (10 core, get_capabilities, and 3 read-only Hidden Gem Discovery tools). This page does not prove the public MCP host is reachable.",
  },
  id: {
    product: "Intelijen",
    intelligence: "Intelijen",
    developer: "Alat developer",
    signedIn: "Masuk sebagai",
    signOut: "Keluar",
    openMenu: "Buka navigasi",
    closeMenu: "Tutup navigasi",
    collapseSidebar: "Ciutkan bilah sisi",
    expandSidebar: "Bentangkan bilah sisi",
    skip: "Lompat ke konten utama",
    run: "Jalankan analisis",
    running: "Berjalan",
    refresh: "Muat ulang",
    report: "Hasil",
    raw: "JSON mentah",
    signIn: "Masuk untuk menjalankan",
    signInBody: "Masuk dengan akun Anda untuk menjalankan permintaan langsung. Anda tetap bisa melihat parameter dan contoh cURL/MCP di bawah.",
    emptyEvidence: "Belum ada catatan bukti milik akun ini.",
    emptyEvidenceHint: "Jalankan analisis. ID bukti pada hasil hanya dapat dibaca akun ini.",
    recentEvidence: "Bukti Anda",
    next: "Lanjut",
    limitations: "Nilai yang tidak ada tetap kosong. Hasil cache dan fallback diberi label dan bukan tick langsung.",
    sessionFailed: "Tidak dapat memverifikasi sesi login Anda saat ini. Silakan muat ulang halaman atau coba lagi.",
    overviewBody: "Ringkasan pasar, status akun, dan riwayat respons terbaru.",
    marketBody: "Ringkasan kapitalisasi pasar kripto, dominasi, sentimen, dan kondisi pasar.",
    assetsBody: "Bandingkan harga koin, likuiditas, momentum, dan fundamentalnya.",
    moversBody: "Urutkan koin likuid dari listing teratas menurut imbal hasil yang sudah terjadi, kekuatan relatif, atau turnover. Peringkat ini saringan, bukan sinyal masuk.",
    anomaliesBody: "Deteksi lonjakan volume, pergerakan harga tidak wajar, dan divergensi terhadap BTC.",
    sectorsBody: "Bandingkan performa sektor DeFi, AI, L1, L2, Gaming, RWA, dan Memes.",
    derivativesBody:
      "Lihat open interest pair perp tersampel, funding rate, dan proksi tekanan spot (agregat bursa bersifat konteks pasar menyeluruh).",
    historicalBody:
      "Tinjau imbal hasil kumulatif, volatilitas tahunan, beta, korelasi, dan penurunan maksimum dari penutupan harian.",
    mcpNote:
      "Halaman ini memanggil 10 tool REST inti. Server MCP menyediakan 14 tool (10 tool inti, get_capabilities, dan 3 tool Hidden Gem Discovery read-only). Halaman ini tidak membuktikan host MCP publik dapat dihubungi.",
  },
} as const;

export type WorkspaceCopy = { [K in keyof (typeof COPY)["en"]]: string };

export function workspaceCopy(locale: Locale): WorkspaceCopy {
  return COPY[locale];
}

export const INTELLIGENCE_LINKS = [
  { href: "/app", key: "overview", exact: true },
  { href: "/app/market", key: "market", exact: false },
  { href: "/app/assets", key: "assets", exact: false },
  { href: "/app/movers", key: "movers", exact: false },
  { href: "/app/anomalies", key: "anomalies", exact: false },
  { href: "/app/sectors", key: "sectors", exact: false },
  { href: "/app/derivatives", key: "derivatives", exact: false },
  { href: "/app/historical", key: "historical", exact: false },
] as const;

export const DEVELOPER_LINKS = [
  { href: "/app/keys", key: "keys" },
  { href: "/app/connections", key: "connections" },
  { href: "/app/usage", key: "usage" },
  { href: "/app/evidence", key: "evidence" },
  { href: "/app/settings", key: "settings" },
  { href: "/playground", key: "playground" },
] as const;

export const NAV_LABELS = {
  en: {
    overview: "Overview",
    market: "Market analysis",
    assets: "Asset analysis",
    movers: "Market movers",
    anomalies: "Anomalies",
    sectors: "Sector rotation",
    derivatives: "Derivatives",
    historical: "Historical performance",
    keys: "API keys",
    connections: "MCP connections",
    usage: "Usage & quota",
    evidence: "Evidence history",
    settings: "Account settings",
    playground: "Playground",
  },
  id: {
    overview: "Ringkasan",
    market: "Analisis pasar",
    assets: "Analisis aset",
    movers: "Penggerak pasar",
    anomalies: "Anomali",
    sectors: "Rotasi sektor",
    derivatives: "Derivatif",
    historical: "Kinerja historis",
    keys: "Kunci API",
    connections: "Koneksi MCP",
    usage: "Penggunaan & kuota",
    evidence: "Riwayat bukti",
    settings: "Pengaturan akun",
    playground: "Playground",
  },
} as const;
