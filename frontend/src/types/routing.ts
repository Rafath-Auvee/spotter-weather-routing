export type RiskLevelNum = 0 | 1 | 2 | 3 | 4;

export type SampleInterval = 10 | 25 | 50;

export type HeatmapMetric = "risk" | "wind" | "rain" | "snow";

export interface PlacePoint {
  lat: number;
  lng: number;
  label: string;
}

export interface PlaceSuggestion extends PlacePoint {
  subtitle: string;
}

export interface CheckpointWeather {
  wind_mph: number;
  wind_gusts_mph: number | null;
  rain_in_hr: number;
  snow_in_hr: number;
  temp_f: number | null;
  weather_code: number | null;
}

export interface CheckpointRisk {
  level: RiskLevelNum;
  label: string;
  wind_level: RiskLevelNum;
  base_wind_level: RiskLevelNum;
  rain_level: RiskLevelNum;
  snow_level: RiskLevelNum;
  dominant_hazard: string;
  load_escalated: boolean;
  gust_advisory: boolean;
  reason: string;
}

export interface RouteCheckpoint {
  index: number;
  mile_marker: number;
  segment_miles: number;
  lat: number;
  lng: number;
  elapsed_seconds: number;
  eta_utc: string;
  weather: CheckpointWeather;
  risk: CheckpointRisk;
}

export interface RouteRiskSegment {
  checkpoint_index: number;
  risk_level: RiskLevelNum;
  risk_label: string;
  coordinates: [number, number][];
}

export interface RouteRiskSummary {
  no_travel_miles: number;
  severe_miles: number;
  high_miles: number;
  moderate_miles: number;
  low_miles: number;
  avg_risk_score: number;
  max_risk_level: RiskLevelNum;
  max_risk_label: string;
  load_escalated_count: number;
  gust_advisory_count: number;
}

export interface AnalyzedRoute {
  id: string;
  name: string;
  via_label: string;
  rank: number;
  is_recommended: boolean;
  status_label: string;
  recommendation_reason: string;
  distance_miles: number;
  duration_seconds: number;
  eta_utc: string;
  geometry: {
    type: "LineString";
    coordinates: [number, number][];
  };
  risk_segments: RouteRiskSegment[];
  risk_summary: RouteRiskSummary;
  checkpoints: RouteCheckpoint[];
}

export interface HeatmapPoint {
  lat: number;
  lng: number;
  risk: number[];
  wind: number[];
  rain: number[];
  snow: number[];
}

export interface HeatmapData {
  base_time_utc: string;
  hours: number[];
  timestamps_utc: string[];
  bbox: [number, number, number, number]; // [west, south, east, north]
  points: HeatmapPoint[];
}

export interface TripAnalysisResponse {
  trip: {
    origin: PlacePoint;
    destination: PlacePoint;
    departure_utc: string;
    load_weight_lb: number;
    sample_interval_miles: SampleInterval;
    all_no_travel: boolean;
  };
  routes: AnalyzedRoute[];
  heatmap: HeatmapData;
  meta: {
    computed_ms: number;
    unique_weather_cells: number;
    cell_resolution_deg: number;
    warnings: string[];
    assumptions: {
      eta_model: string;
      routing_profile: string;
      wind_metric: string;
    };
  };
}

export interface AnalyzeTripRequest {
  origin: PlacePoint;
  destination: PlacePoint;
  departure_time: string;
  load_weight_lb: number;
  sample_interval_miles: SampleInterval;
}
