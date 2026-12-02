export type EvidenceStatus =
  | "OK"
  | "PARTIAL"
  | "TIER_RESTRICTED"
  | "INSUFFICIENT_DATA";

export type DataMode =
  | "LIVE"
  | "CACHED"
  | "VERIFIED_SNAPSHOT_FALLBACK"
  | "UNAVAILABLE";

export type Freshness = "FRESH" | "AGING" | "STALE";

export type SectorSlug =
  | "defi"
  | "ai-big-data"
  | "layer-1"
  | "layer-2"
  | "gaming"
  | "rwa"
  | "memes";

export type RankBy =
  | "composite_momentum_score"
  | "rs_vs_btc_7d"
  | "volume_to_mcap";

export type RegimeLabel =
  | "RISK_ON_ALTSEASON"
  | "BTC_LED_EXPANSION"
  | "RISK_OFF_STRESS"
  | "RANGE_CONSOLIDATION";

export type RegimeConfidence = "HIGH" | "MEDIUM" | "LOW";

export type TaxonomySource = "cmc_category" | "listings_tag_fallback";

export type RotationSignal =
  | "GAINING_MOMENTUM"
  | "LEADING"
  | "LAGGING"
  | "WEAKENING"
  | "NEUTRAL"
  | "INSUFFICIENT_DATA";

export type MultiHorizonRisk =
  | "RECENT_MOMENTUM"
  | "EXTENDED_RALLY"
  | "SHARP_RETRACEMENT"
  | "POTENTIAL_EXHAUSTION"
  | "NEUTRAL"
  | "INSUFFICIENT_HISTORY";

export type AnomalyDirection =
  | "HIGH_VOLUME_TO_MCAP"
  | "LOW_VOLUME_ILLIQUIDITY"
  | "NOT_DIRECTIONAL"
  | "INSUFFICIENT_DATA";

export type FieldAvailability =
  | "AVAILABLE"
  | "UNAVAILABLE_TIER"
  | "UNAVAILABLE_SOURCE"
  | "INSUFFICIENT_SAMPLE"
  | "NOT_APPLICABLE"
  | "INVALID_SYMBOL";

export interface FieldProvenance {
  availability: FieldAvailability;
  reason_code?: string | null;
  source?: string | null;
  endpoint?: string | null;
  source_timestamp?: string | null;
  retrieved_at?: string | null;
  data_mode?: DataMode | null;
  freshness?: Freshness | null;
}

export interface MethodologyMeta {
  version?: string | null;
  metrics: string[];
  observation_window: string;
  annualization_basis: string;
  parameters?: Record<string, unknown> | null;
}

export interface EvidenceMeta {
  evidence_id: string;
  data_mode: DataMode;
  freshness: Freshness;
  retrieved_at_utc: string;
  source_timestamps: Record<string, string>;
  cmc_endpoints_called: string[];
  cmc_credit_cost: number;
  cache_hit: boolean;
}

export interface EvidenceEnvelope<T = unknown> {
  tool: string;
  engine_version: string;
  status: EvidenceStatus;
  summary: string;
  data: T;
  methodology: MethodologyMeta;
  evidence: EvidenceMeta;
  field_provenance?: Record<string, FieldProvenance> | null;
  limitations: string[];
  warnings?: string[];
}

export interface QuoteBrief {
  cmc_id: number | null;
  symbol: string;
  name: string | null;
  price: number | null;
  market_cap: number | null;
  volume_24h: number | null;
  percent_change_24h: number | null;
}

export interface MarketOverviewData {
  quote_currency: string;
  total_market_cap: number | null;
  total_volume_24h: number | null;
  total_market_cap_change_24h_pct: number | null;
  btc_dominance: number | null;
  eth_dominance: number | null;
  btc_dominance_change_24h: number | null;
  fear_greed_value: number | null;
  fear_greed_classification: string | null;
  top50_breadth_positive_pct: number | null;
  historical_context_skew_hours?: number | null;
  btc: QuoteBrief | null;
  eth: QuoteBrief | null;
  sol: QuoteBrief | null;
  top_gainers: QuoteBrief[];
  top_losers: QuoteBrief[];
}

export interface ScanMoversInput {
  quote_currency?: string;
  min_market_cap_usd?: number | null;
  min_volume_24h_usd?: number | null;
  min_vol_to_mcap?: number | null;
  min_rs_vs_btc_7d?: number | null;
  max_24h_gain_pct?: number | null;
  max_7d_gain_pct?: number | null;
  rank_by?: RankBy;
  limit?: number;
  universe_size?: number;
}

export interface MoverRow {
  cmc_id: number | null;
  symbol: string;
  name: string | null;
  market_cap: number | null;
  volume_24h: number | null;
  volume_to_mcap: number | null;
  percent_change_24h: number | null;
  percent_change_7d?: number | null;
  percent_change_30d?: number | null;
  percent_change_60d?: number | null;
  rs_vs_btc_7d: number | null;
  rs_vs_btc_7d_arithmetic_pp?: number | null;
  rs_vs_btc_7d_geometric_pct?: number | null;
  composite_momentum_score: number | null;
  timeframes_available?: number | null;
  momentum_weight_coverage?: number | null;
  momentum_missing_timeframes?: string[];
  momentum_effective_weights?: Record<string, number>;
  low_liquidity_flagged?: boolean;
  liquidity_warning?: string | null;
  multi_horizon_risk?: MultiHorizonRisk | null;
  trending_rank?: number | null;
  gainer_rank?: number | null;
  most_visited_rank?: number | null;
  newly_listed?: boolean | null;
}

export interface ScanMoversData {
  quote_currency: string;
  rank_by: RankBy;
  benchmark_btc_change_7d_pct?: number | null;
  benchmark_timestamp?: string | null;
  movers: MoverRow[];
}

export interface CompareAssetsInput {
  symbols: string[];
  quote_currency?: string;
}

export interface AssetComparison {
  cmc_id: number | null;
  symbol: string;
  name: string | null;
  price: number | null;
  market_cap: number | null;
  volume_24h: number | null;
  volume_to_mcap: number | null;
  fdv_to_mcap_ratio: number | null;
  circulating_supply_pct: number | null;
  circulating_vs_total_supply_pct?: number | null;
  percent_change_24h: number | null;
  percent_change_7d: number | null;
  percent_change_30d: number | null;
  percent_change_60d?: number | null;
  rs_vs_btc_24h: number | null;
  rs_vs_btc_7d: number | null;
  rs_vs_btc_30d: number | null;
  rs_vs_btc_7d_arithmetic_pp?: number | null;
  rs_vs_btc_7d_geometric_pct?: number | null;
  composite_momentum_score: number | null;
  timeframes_available?: number | null;
  momentum_weight_coverage?: number | null;
  momentum_missing_timeframes?: string[];
  momentum_effective_weights?: Record<string, number>;
  annualized_volatility: number | null;
  max_drawdown: number | null;
}

export interface CompareAssetsData {
  quote_currency: string;
  assets: AssetComparison[];
}

export interface PricePerformance {
  period: string;
  high: number | null;
  low: number | null;
  percent_change: number | null;
}

export interface AnalyzeAssetData {
  symbol: string;
  cmc_id: number | null;
  name: string | null;
  quote_currency: string;
  price: number | null;
  market_cap: number | null;
  volume_24h: number | null;
  volume_to_mcap: number | null;
  fdv_to_mcap_ratio: number | null;
  circulating_supply: number | null;
  total_supply: number | null;
  max_supply: number | null;
  circulating_supply_pct: number | null;
  circulating_vs_total_supply_pct?: number | null;
  tags: string[];
  percent_change_24h: number | null;
  percent_change_7d: number | null;
  percent_change_30d: number | null;
  percent_change_60d?: number | null;
  rs_vs_btc_24h: number | null;
  rs_vs_btc_7d: number | null;
  rs_vs_btc_30d: number | null;
  rs_vs_btc_7d_arithmetic_pp?: number | null;
  rs_vs_btc_7d_geometric_pct?: number | null;
  benchmark_btc_change_7d_pct?: number | null;
  benchmark_timestamp?: string | null;
  composite_momentum_score?: number | null;
  timeframes_available?: number | null;
  momentum_weight_coverage?: number | null;
  momentum_missing_timeframes?: string[];
  momentum_effective_weights?: Record<string, number>;
  annualized_volatility: number | null;
  max_drawdown: number | null;
  price_performance: PricePerformance[];
  dex?: DexAssetProfile | null;
  airdrop?: { status: string; project_name?: string | null; end_date?: string | null } | null;
  holder_trend?: {
    holders: number | null;
    top10_holding_ratio: number | null;
    top100_holding_ratio: number | null;
  } | null;
}

export interface DexAssetProfile {
  contracts: { platform_name: string; address: string; platform_id?: number | null }[];
  security?: {
    security_level?: string | null;
    buy_tax?: string | null;
    sell_tax?: string | null;
    sell_tax_pct?: number | null;
    honeypot_status?: string | null;
    mintable_status?: string | null;
    freezable_status?: string | null;
    rug_pull_status?: string | null;
    fake_token_status?: string | null;
    source?: string | null;
  } | null;
  top_pool?: {
    pool_address?: string | null;
    exchange_name?: string | null;
    liquidity_usd?: number | null;
  } | null;
  block_reason?: string | null;
}

export interface AnalyzeMomentumInput {
  symbols: string[];
  quote_currency?: string;
}

export interface MomentumRow {
  symbol: string;
  cmc_id: number | null;
  percent_change_1h: number | null;
  percent_change_24h: number | null;
  percent_change_7d: number | null;
  percent_change_30d: number | null;
  percent_change_60d: number | null;
  percent_change_90d: number | null;
  rs_vs_btc_24h: number | null;
  rs_vs_btc_7d: number | null;
  rs_vs_btc_30d: number | null;
  rs_vs_btc_7d_arithmetic_pp?: number | null;
  rs_vs_btc_7d_geometric_pct?: number | null;
  composite_momentum_score: number | null;
  timeframes_available?: number | null;
  momentum_weight_coverage?: number | null;
  momentum_missing_timeframes?: string[];
  momentum_effective_weights?: Record<string, number>;
  acceleration_7d_vs_30d: number | null;
  daily_rate_spread_7d_vs_30d_pct?: number | null;
  compound_daily_rate_spread_7d_vs_30d_pct?: number | null;
}

export interface AnalyzeMomentumData {
  quote_currency: string;
  benchmark_btc_change_7d_pct?: number | null;
  benchmark_timestamp?: string | null;
  assets: MomentumRow[];
}

export interface DetectAnomaliesInput {
  quote_currency?: string;
  universe_size?: number;
}

export interface AnomalyHit {
  symbol: string;
  cmc_id: number | null;
  metric: string;
  value: number | null;
  z_score: number | null;
  modified_z_score: number | null;
  direction?: AnomalyDirection | null;
  statistical_classification?: string | null;
  market_quality?: "TRUSTED_LIQUIDITY" | "LOW_LIQUIDITY_THIN_BOOK" | "UNKNOWN_LIQUIDITY" | null;
  liquidity_flagged?: boolean | null;
}

export interface BtcDivergence {
  symbol: string;
  cmc_id: number | null;
  asset_change_24h_pct: number | null;
  btc_change_24h_pct: number | null;
  divergence_pct: number | null;
  divergence_type?: string | null;
  market_quality?: "TRUSTED_LIQUIDITY" | "LOW_LIQUIDITY_THIN_BOOK" | "UNKNOWN_LIQUIDITY" | null;
  liquidity_flagged?: boolean | null;
}

export interface DetectAnomaliesData {
  quote_currency: string;
  volume_mcap_outliers: AnomalyHit[];
  price_change_outliers: AnomalyHit[];
  btc_divergences: BtcDivergence[];
}

export interface MarketRegimeData {
  regime: RegimeLabel | null;
  total_mcap_change_24h_pct: number | null;
  btc_dominance_change_24h: number | null;
  top50_breadth_positive_pct: number | null;
  fear_greed_value: number | null;
  btc_outperforming_median_alt: boolean | null;
  signal_conflict?: boolean;
  confidence?: RegimeConfidence | null;
  historical_context_skew_hours?: number | null;
  dominant_signals?: string[];
  conflicting_signals?: string[];
  rationale: string[];
}

export interface SectorRotationInput {
  quote_currency?: string;
  sectors?: SectorSlug[] | null;
}

export interface SectorSnapshot {
  sector_slug: SectorSlug;
  display_name: string;
  constituent_count: number;
  median_change_24h_pct: number | null;
  median_change_7d_pct: number | null;
  excess_change_24h_vs_market_pct?: number | null;
  excess_change_7d_vs_market_pct?: number | null;
  cap_weighted_change_24h_pct: number | null;
  cap_weighted_change_7d_pct: number | null;
  breadth_positive_24h_pct: number | null;
  total_volume_24h: number | null;
  sector_volume_share_pct: number | null;
  rotation_signal: RotationSignal | null;
  taxonomy_source?: TaxonomySource | null;
  sample_sufficient?: boolean | null;
}

export interface RwaAssetBrief {
  rwa_id: number | null;
  symbol: string | null;
  name: string | null;
  asset_type: string | null;
  rwa_rank: number | null;
  has_tokens: boolean | null;
  price: number | null;
  market_cap: number | null;
  volume_24h: number | null;
  percent_change_24h: number | null;
  percent_change_7d: number | null;
  last_updated: string | null;
}

export interface RwaUniverseContext {
  scope: "underlying_rwa_universe";
  separated_from_crypto_sectors: boolean;
  total_rwa_assets: number | null;
  sampled_rwa_assets: number;
  asset_type_counts: Record<string, number>;
  total_tokenized_market_cap: number | null;
  total_tokenized_volume_24h: number | null;
  top_rwa_assets: RwaAssetBrief[];
  source_endpoints: string[];
}

export interface SectorRotationData {
  quote_currency: string;
  sectors: SectorSnapshot[];
  unique_constituent_count?: number | null;
  overlapping_asset_count?: number | null;
  rwa_universe?: RwaUniverseContext | null;
}

export interface HistoricalPerformanceData {
  symbol: string;
  cmc_id: number | null;
  quote_currency: string;
  overlap_days: number | null;
  simple_return: number | null;
  log_return: number | null;
  annualized_volatility: number | null;
  max_drawdown: number | null;
  beta_vs_btc: number | null;
  correlation_vs_btc: number | null;
}

export interface DerivativePairObservation {
  market_id: number | null;
  exchange_id: number | null;
  exchange_name: string | null;
  exchange_slug: string | null;
  market_pair_symbol: string | null;
  category: string | null;
  quote_currency: string | null;
  price: number | null;
  volume_24h: number | null;
  open_interest: number | null;
  funding_rate: number | null;
  index_price: number | null;
  index_basis: number | null;
  outlier_detected: boolean | null;
  exclusions: string[];
  cmc_source_exclusions?: string[];
  local_exclusions?: string[];
  included_in_open_interest?: boolean | null;
  last_updated: string | null;
}

export interface MarketWideLiquidationsContext {
  scope: "market_wide";
  attribution: "not_asset_specific";
  data_kind: "observed_exchange_aggregate";
  quote_currency: string;
  total_24h: number | null;
  long_24h: number | null;
  short_24h: number | null;
  total_1h: number | null;
  total_4h: number | null;
  last_updated: string | null;
  source_endpoint: string;
}

export interface DerivativeVenueBrief {
  exchange_id: number | null;
  name: string | null;
  slug: string | null;
  rank: number | null;
  num_market_pairs: number | null;
  exchange_score: number | null;
  liquidity_score: number | null;
  volume_24h: number | null;
  volume_24h_adjusted: number | null;
  open_interest: number | null;
  last_updated: string | null;
}

export interface DerivativesVenuesContext {
  scope: "market_wide_venues";
  attribution: "not_asset_specific";
  quote_currency: string;
  total_exchanges: number | null;
  sampled_exchanges: number;
  total_open_interest: number | null;
  total_volume_24h: number | null;
  venues: DerivativeVenueBrief[];
  source_endpoint: string;
}

export interface DerivativesAnalysisData {
  symbol: string;
  cmc_id: number | null;
  quote_currency: string;
  mode: "derivatives" | "spot_stress_proxy";
  funding_rate: number | null;
  open_interest: number | null;
  raw_source_open_interest?: number | null;
  sampled_open_interest?: number | null;
  clean_open_interest?: number | null;
  cmc_excluded_venue_open_interest?: number | null;
  cmc_excluded_venue_oi_share_pct?: number | null;
  locally_excluded_open_interest?: number | null;
  cmc_outlier_excluded_open_interest?: number | null;
  liquidations_24h: number | null;
  market_pair_count: number | null;
  sampled_pair_count?: number | null;
  open_interest_pairs_included?: number | null;
  included_pair_count?: number | null;
  clean_oi_pair_count?: number | null;
  cmc_excluded_venue_pair_count?: number | null;
  locally_excluded_pair_count?: number | null;
  cmc_outlier_excluded_pair_count?: number | null;
  excluded_pair_count?: number | null;
  outlier_pairs_excluded?: number | null;
  earliest_pair_timestamp?: string | null;
  latest_pair_timestamp?: string | null;
  pair_timestamp_spread_seconds?: number | null;
  venues_timestamp?: string | null;
  venues_vs_pairs_skew_minutes?: number | null;
  timestamp_warning?: string | null;
  venue_count?: number | null;
  top1_venue_oi_share_pct?: number | null;
  top3_venue_oi_share_pct?: number | null;
  venue_hhi?: number | null;
  funding_observations_count?: number | null;
  funding_missing_count?: number | null;
  market_pairs?: DerivativePairObservation[];
  market_wide_liquidations?: MarketWideLiquidationsContext | null;
  derivatives_venues?: DerivativesVenuesContext | null;
  spot_volume_24h: number | null;
  annualized_volatility: number | null;
}

export interface EvidenceRecord {
  evidence_id: string;
  tool_name: string;
  asset_cmc_ids?: number[];
  endpoints_called?: string[];
  data_mode: DataMode | string;
  freshness: Freshness | string;
  credit_cost: number;
  engine_version: string;
  methodology?: Partial<MethodologyMeta> & Record<string, unknown>;
  limitations?: string[];
  raw_excerpt?: Record<string, unknown>;
  created_at: string;
}

export interface EvidenceListResponse {
  records: EvidenceRecord[];
}

export interface TelemetrySummary {
  calls_by_surface: {
    mcp: number;
    rest: number;
    playground: number;
  };
  cache_hit_rate_pct: number | null;
  total_cmc_credits: number;
  average_latency_ms: number | null;
  active_data_mode: DataMode | null;
}

export interface HealthResponse {
  status: string;
  engine_version: string;
}

export interface AltcoinSeasonCoin {
  cmc_id: number | null;
  symbol: string;
  name: string;
  market_cap: number | null;
  return_90d_pct: number;
  excess_vs_btc_90d_pct: number;
}

export interface AltcoinSeasonHorizon {
  horizon: "7d" | "30d" | "90d";
  sample_size: number;
  outperforming_count: number;
  index: number | null;
  benchmark_return_pct: number | null;
}

export interface AltcoinSeasonExclusions {
  verified_stablecoin: number;
  wrapped_asset: number;
  tokenized_equity_rwa: number;
  leveraged_token: number;
  missing_market_cap: number;
  missing_90d_return: number;
}

export interface AltcoinSeasonData {
  quote_currency: string;
  index: number | null;
  season: "ALTCOIN_SEASON" | "BITCOIN_SEASON" | "NEUTRAL" | null;
  sample_size: number;
  target_sample_size: number;
  minimum_sample_size: number;
  outperforming_count: number;
  btc_return_90d_pct: number | null;
  median_alt_return_90d_pct: number | null;
  altcoin_season_min_index: number;
  bitcoin_season_max_index: number;
  horizons: AltcoinSeasonHorizon[];
  leaders: AltcoinSeasonCoin[];
  laggards: AltcoinSeasonCoin[];
  exclusions: AltcoinSeasonExclusions;
}

export type ToolName =
  | "get_market_overview"
  | "analyze_market_regime"
  | "get_altcoin_season_index"
  | "scan_market_movers"
  | "compare_assets"
  | "analyze_asset"
  | "analyze_momentum"
  | "detect_market_anomalies"
  | "analyze_sector_rotation"
  | "get_historical_performance"
  | "analyze_derivatives";

export type ApiResult<T> =
  | {
      ok: true;
      status: number;
      data: T;
      latencyMs: number;
    }
  | {
      ok: false;
      status: number;
      message: string;
      retryAfterSeconds?: number;
      latencyMs: number;
    };
