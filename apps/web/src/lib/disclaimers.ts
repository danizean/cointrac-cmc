export type DisclaimerLocale = "en" | "id";

export type DisclaimerVariant = "global" | "contextual" | "compact" | "detailed";

export type DisclaimerContext =
  | "hidden_gems"
  | "market_scanner"
  | "trading_signal"
  | "ai_analysis"
  | "entry_validation";

export interface ContextualDisclosure {
  title: string;
  summary: string;
  points: readonly string[];
}

export const PRIMARY_DISCLAIMER: Record<DisclaimerLocale, string> = {
  en: "CoinTrac provides experimental cryptocurrency market intelligence based on available market data. Its analysis, rankings, and signals are for informational purposes only and do not constitute financial or investment advice. Always conduct independent research and manage your own risk.",
  id: "CoinTrac menyediakan intelijen pasar kripto eksperimental berdasarkan data pasar yang tersedia. Analisis, peringkat, dan sinyalnya hanya untuk tujuan informasi dan bukan merupakan nasihat keuangan maupun investasi. Selalu lakukan riset mandiri dan kelola risiko Anda sendiri.",
};

export const COMPACT_DISCLAIMER: Record<DisclaimerLocale, string> = {
  en: "Informational analysis only — not financial advice. Verify independently and manage your own risk.",
  id: "Analisis informatif saja — bukan nasihat keuangan. Verifikasi secara mandiri dan kelola risiko Anda.",
};

export const DISCLAIMER_UI_LABELS: Record<
  DisclaimerLocale,
  {
    globalHeading: string;
    detailedHeading: string;
    detailedSubheading: string;
    expandLabel: string;
    collapseLabel: string;
    termsLinkLabel: string;
    moduleChecklistHeading: string;
  }
> = {
  en: {
    globalHeading: "Risk & Experimental Intelligence Disclosure",
    detailedHeading: "Trading Disclaimer & Risk Disclosures",
    detailedSubheading:
      "Read-only analytical boundaries, data-coverage caveats, and module-specific risks across CoinTrac.",
    expandLabel: "View risk details",
    collapseLabel: "Hide risk details",
    termsLinkLabel: "Full Risk Disclosure",
    moduleChecklistHeading: "Module-Specific Disclosures",
  },
  id: {
    globalHeading: "Pengungkapan Risiko & Intelijen Eksperimental",
    detailedHeading: "Disclaimer Trading & Pengungkapan Risiko",
    detailedSubheading:
      "Batasan analitik read-only, keterbatasan cakupan data, serta risiko spesifik per modul di CoinTrac.",
    expandLabel: "Lihat detail risiko",
    collapseLabel: "Tutup detail risiko",
    termsLinkLabel: "Pengungkapan Risiko Lengkap",
    moduleChecklistHeading: "Pengungkapan Spesifik per Modul",
  },
};

export const MODULE_DISCLOSURES: Record<
  DisclaimerContext,
  Record<DisclaimerLocale, ContextualDisclosure>
> = {
  hidden_gems: {
    en: {
      title: "Hidden Gem Discovery Notice",
      summary:
        "Candidate rankings reflect deterministic screening criteria and do not guarantee investment performance.",
      points: [
        "Discovery results are algorithmic candidate identification, not guaranteed investment opportunities.",
        "High momentum or quality scores do not guarantee future returns.",
        "Low-liquidity assets may experience high volatility and slippage.",
        "Newly discovered assets may have limited historical data.",
      ],
    },
    id: {
      title: "Pemberitahuan Hidden Gem Discovery",
      summary:
        "Peringkat kandidat mencerminkan penyaringan algoritmik dan tidak menjamin kinerja investasi.",
      points: [
        "Hasil discovery adalah identifikasi kandidat algoritmik, bukan peluang investasi yang dijamin.",
        "Skor momentum atau kualitas yang tinggi tidak menjamin imbal hasil di masa depan.",
        "Aset dengan likuiditas rendah dapat mengalami volatilitas tinggi dan slippage besar.",
        "Aset yang baru ditemukan mungkin memiliki riwayat data historis yang terbatas.",
      ],
    },
  },
  market_scanner: {
    en: {
      title: "Market Scanner Notice",
      summary:
        "Scanner outputs summarize observed snapshots at retrieval time and can shift rapidly.",
      points: [
        "Scanner results are based on available market observations.",
        "Market conditions can change rapidly.",
        "Unusual volume, momentum, or price movements do not independently establish a trading opportunity.",
      ],
    },
    id: {
      title: "Pemberitahuan Market Scanner",
      summary:
        "Hasil scanner merangkum observasi snapshot saat pengambilan data dan dapat berubah cepat.",
      points: [
        "Hasil scanner didasarkan pada observasi pasar yang tersedia saat itu.",
        "Kondisi pasar dapat berubah dengan sangat cepat.",
        "Volume, momentum, atau pergerakan harga yang tidak biasa tidak serta-merta membentuk peluang trading.",
      ],
    },
  },
  trading_signal: {
    en: {
      title: "Analytical Signal Notice",
      summary:
        "Derived signal regimes, momentum spreads, and positioning indicators are descriptive diagnostics only.",
      points: [
        "Signals are analytical observations, not buy or sell instructions.",
        "Signals may become invalid due to changing market conditions.",
        "Entry, stop-loss, and target calculations depend on the quality and availability of input data.",
        "Users must independently validate any trading decision.",
      ],
    },
    id: {
      title: "Pemberitahuan Sinyal Analitik",
      summary:
        "Rezim sinyal, spread momentum, dan indikator derivatif bersifat deskriptif saja.",
      points: [
        "Sinyal adalah observasi analitik, bukan instruksi beli maupun jual.",
        "Sinyal dapat menjadi tidak valid akibat perubahan kondisi pasar.",
        "Perhitungan entry, stop-loss, dan target bergantung pada kualitas serta ketersediaan data input.",
        "Pengguna wajib memvalidasi secara mandiri setiap keputusan trading.",
      ],
    },
  },
  ai_analysis: {
    en: {
      title: "AI Market Analysis Notice",
      summary:
        "AI explanations synthesize tool evidence and must not be treated as verified factual guarantees.",
      points: [
        "AI-generated interpretations may be incomplete or incorrect.",
        "AI analysis must remain grounded in available market evidence.",
        "Predictions and hypotheses must not be presented as verified facts.",
        "Missing data must be explicitly disclosed.",
      ],
    },
    id: {
      title: "Pemberitahuan Analisis Pasar AI",
      summary:
        "Interpretasi AI merangkum bukti tool yang tersedia dan tidak boleh dianggap fakta yang terjamin.",
      points: [
        "Interpretasi yang dihasilkan AI dapat tidak lengkap atau keliru.",
        "Analisis AI harus tetap berpijak pada bukti data pasar yang tersedia.",
        "Prediksi maupun hipotesis tidak boleh disajikan sebagai fakta yang terverifikasi.",
        "Data yang tidak tersedia tetap harus diungkapkan secara eksplisit sebagai kosong/null.",
      ],
    },
  },
  entry_validation: {
    en: {
      title: "Entry Validation & Conditional Gate Notice",
      summary:
        "Readiness assessments depend strictly on verifiable confirmation metrics; WAIT remains a valid outcome.",
      points: [
        "Entry validation is conditional on available confirmation data.",
        "If candle, volume, liquidity, open interest, funding, or other required data is unavailable, the system must not fabricate validation.",
        "WAIT is a valid outcome.",
        "No entry should be represented as guaranteed or risk-free.",
      ],
    },
    id: {
      title: "Pemberitahuan Validasi Entry & Gate Kondisional",
      summary:
        "Evaluasi kesiapan bergantung pada data konfirmasi yang valid; status WAIT tetap merupakan hasil yang sah.",
      points: [
        "Validasi entry bersifat kondisional terhadap ketersediaan data konfirmasi.",
        "Jika data candle, volume, likuiditas, open interest, funding, atau syarat lain tidak tersedia, sistem tidak memalsukan validasi.",
        "WAIT merupakan hasil analisis yang sah dan valid.",
        "Tidak ada entry yang boleh dianggap terjamin atau bebas risiko.",
      ],
    },
  },
};

export const ALL_DISCLAIMER_CONTEXTS: readonly DisclaimerContext[] = [
  "hidden_gems",
  "market_scanner",
  "trading_signal",
  "ai_analysis",
  "entry_validation",
];

export function disclaimerContextForTool(toolName: string): DisclaimerContext {
  switch (toolName) {
    case "list_hidden_gem_candidates":
    case "get_hidden_gem_detail":
    case "get_hidden_gem_quality_stats":
      return "hidden_gems";
    case "analyze_momentum":
    case "analyze_market_regime":
    case "get_altcoin_season_index":
    case "analyze_derivatives":
      return "trading_signal";
    case "analyze_asset":
    case "get_historical_performance":
      return "entry_validation";
    default:
      return "market_scanner";
  }
}
