// Shapes of the files the engine publishes (src/gold/engine/run.py).

export type RunIndexEntry = {
  id: string;
  label: string;
  zip: string;
  miles: number;
  created: string;
  status: string;
  model: string;
  results: number;
  notes_pending: number;
  top_score: number;
};

export type FieldNote = {
  headline: string;
  why: string;
  where_to_dig: string[];
  cautions: string[];
  second_opinion: { verdict: "stronger" | "agree" | "weaker"; reason: string };
};

export type Source = {
  name: string;
  type: string; // placer | lode | metallic-with-gold | metallic-no-gold
  distance_km_upstream: number;
  recorded_production: boolean;
  assays_on_record: boolean;
  district: string | null;
  commodities: string | null;
  location_uncertainty_m: number;
  location_description: string | null;
  bulletin_42_1955?: string | null;
};

export type Account = { name: string; kind: string; text: string };

export type Spot = {
  label: string;
  kind: "bar" | "gradient" | "narrows" | "bench" | "confluence";
  what: string;
  lon: number;
  lat: number;
  m_from_top: number;
  strength: number;
  [fact: string]: unknown;
};

export type Terrain = {
  spots: Spot[];
  note?: string;
  profile?: { length_m: number; drop_m: number; typical_valley_floor_width_m: number | null };
  pixel_m?: number;
  lidar?: { name: string | null; pixel_m: number | null };
  overlay?: { image: string; coordinates: [number, number][] };
};

export type Flood = { season: string; biggest_daily_flow_cfs_at_gauge: number; date: string; vs_typical_yearly_peak: number };

export type Water = {
  gauge: { gauge_id: string; gauge_name: string; relation: string; distance_km: number; same_stream: boolean;
    regulated?: boolean; scale_to_here: number };
  history: {
    median_flow_by_month_cfs_est_here: Record<string, number>;
    low_water_months: string[];
    best_months_in_work_window: string[];
    typical_yearly_peak_daily_flow_cfs_at_gauge: number | null;
    floods: Flood[];
    record_years: number;
  };
  now: { time: string; flow_cfs_at_gauge: number; flow_cfs_est_here: number; percentile_for_date: number | null;
    level: string | null } | null;
};

export type Evidence = {
  stretch: {
    stream: string;
    county: string;
    stream_order: number;
    mean_annual_flow_cfs: number | null;
    velocity_ft_per_s: number | null;
    gradient_pct: number | null;
    gradient_upstream_pct: number | null;
    gradient_break_ratio: number | null;
    tributaries_joining_at_top: number;
    elevation_m: number | null;
    drainage_area_km2: number | null;
    mining_district: string | null;
    bedrock_or_deposit_here: { unit: string | null; class: string | null; age: string | null };
    near_mapped_fault: boolean;
  };
  score: {
    total: number;
    percentile_in_western_wa: number;
    components_0_to_1: Record<string, number>;
    multipliers: Record<string, number>;
  };
  upstream_sources_within_15km: Source[];
  placer_accounts_on_this_stream_1955?: Account[] | null;
  mining_claims_within_15km_upstream?: {
    placer_claims_closed: number;
    placer_claims_active: number;
    lode_claims_closed: number;
    lode_claims_active: number;
    nearest_placer_claim_names: string[];
  };
  gold_sources_upstream_breakdown?: Record<string, number | string>;
  upstream_geology: { unit: string; class: string; age: string; km_of_stream: number; gold_affinity: number }[];
  land: {
    status: string;
    note: string;
    units: string | null;
    large_river_bed_may_be_state_aquatic_land?: boolean;
    aquatic_land_note?: string | null;
  };
  active_claims_here: { count: number; placer: boolean; names: string | null };
  gold_and_fish: {
    status: string;
    rule: string;
    how_matched: string;
    window_start_mmdd: string | null;
    window_end_mmdd: string | null;
  };
  access: { straight_line_km_to_road: number | null; nearest_road_type: string | null; straight_line_km_to_trail: number | null };
};

export type Result = {
  rank: number;
  tier: "main" | "also" | "more";
  id: string;
  stream: string;
  county: string;
  score: number;
  distance_km: number;
  center: [number, number];
  geometry: GeoJSON.Geometry;
  stretch_km: number;
  evidence: Evidence;
  note: FieldNote | null;
  note_status: string;
  water?: Water | null;
  terrain?: Terrain | null;
};

export type Run = {
  id: string;
  label: string;
  created: string;
  status: string;
  engine_version: string;
  params: { zip: string; miles: number; provider: string; model: string; prompt_set: string; max_hike_mi: number };
  data: { reaches_built: string; gold_and_fish_edition: string };
  origin: { zip: string; lat: number; lon: number };
  counts: Record<string, number>;
  results: Result[];
  conditions_updated?: string;
};
