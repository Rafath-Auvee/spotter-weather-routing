import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, Info, Truck } from "lucide-react";
import { analyzeTrip, checkApiHealth } from "./api/client";
import { CheckpointList } from "./components/CheckpointList";
import { RouteMap } from "./components/RouteMap";
import { RouteSummaryList } from "./components/RouteSummaryList";
import { TripForm } from "./components/TripForm";
import type {
  AnalyzeTripRequest,
  RouteCheckpoint,
  TripAnalysisResponse,
} from "./types/routing";

export default function App() {
  const [analysis, setAnalysis] = useState<TripAnalysisResponse | null>(null);
  const [selectedRouteId, setSelectedRouteId] = useState<string | null>(null);
  const [focusedCheckpoint, setFocusedCheckpoint] = useState<{
    checkpoint: RouteCheckpoint;
    nonce: number;
  } | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadingStage, setLoadingStage] = useState("Generating route options...");
  const [error, setError] = useState<string | null>(null);
  const [apiHealthy, setApiHealthy] = useState<boolean | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  // Silent readiness ping on mount
  useEffect(() => {
    checkApiHealth().then(setApiHealthy);
  }, []);

  const handleAnalyze = useCallback(async (req: AnalyzeTripRequest) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setError(null);
    setLoading(true);
    setFocusedCheckpoint(null);
    setLoadingStage("Generating route options...");

    const stageTimer = window.setTimeout(() => {
      setLoadingStage("Sampling corridor weather & scoring risk...");
    }, 1800);

    try {
      const result = await analyzeTrip(req, controller.signal);
      setAnalysis(result);
      setSelectedRouteId(result.routes[0]?.id ?? null);
      setApiHealthy(true);
    } catch (err) {
      if (controller.signal.aborted) return;
      setError(err instanceof Error ? err.message : "Failed to analyze routes.");
    } finally {
      window.clearTimeout(stageTimer);
      if (!controller.signal.aborted) {
        setLoading(false);
      }
    }
  }, []);

  const activeRoute =
    analysis?.routes.find((r) => r.id === selectedRouteId) ?? analysis?.routes[0] ?? null;

  return (
    <div className="flex min-h-screen flex-col bg-slate-950 text-slate-100 lg:h-screen lg:flex-row lg:overflow-hidden">
      {/* Left control & results panel */}
      <aside className="flex w-full shrink-0 flex-col border-b border-slate-800 bg-slate-950 lg:h-full lg:w-[415px] lg:border-r lg:border-b-0">
        {/* Brand header */}
        <header className="flex items-center justify-between border-b border-slate-800/90 px-4 py-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-sky-500/15 text-sky-400 ring-1 ring-sky-500/40">
              <Truck className="h-4 w-4" />
            </div>
            <div>
              <h1 className="text-sm font-bold tracking-tight text-white">
                Spotter Route Safety
              </h1>
              <p className="text-[11px] text-slate-400">Weather-Aware Truck Routing</p>
            </div>
          </div>

          <span
            className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-medium ${
              apiHealthy === true
                ? "bg-emerald-500/15 text-emerald-300"
                : apiHealthy === false
                ? "bg-red-500/15 text-red-300"
                : "bg-slate-800 text-slate-300"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                apiHealthy === true
                  ? "bg-emerald-400"
                  : apiHealthy === false
                  ? "bg-red-400"
                  : "bg-slate-400"
              }`}
            />
            {apiHealthy === true
              ? "Live Forecast"
              : apiHealthy === false
              ? "API Offline"
              : "Checking..."}
          </span>
        </header>

        {/* Scrollable body */}
        <div className="flex-1 space-y-5 overflow-y-auto p-4">
          <TripForm loading={loading} loadingStage={loadingStage} onSubmit={handleAnalyze} />

          {error && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-xl border border-red-500/40 bg-red-950/60 p-3 text-xs text-red-200"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
              <span>{error}</span>
            </div>
          )}

          {analysis && (
            <section className="space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-300">
                  Route Comparison ({analysis.routes.length})
                </h2>
                <span className="text-[11px] text-slate-400">
                  {analysis.meta.unique_weather_cells} forecast cells ·{" "}
                  {(analysis.meta.computed_ms / 1000).toFixed(1)}s
                </span>
              </div>

              {analysis.meta.warnings.length > 0 && (
                <div className="space-y-1.5 rounded-lg border border-amber-500/35 bg-amber-500/10 p-2.5 text-[11px] text-amber-200">
                  {analysis.meta.warnings.map((w, idx) => (
                    <p key={idx}>{w}</p>
                  ))}
                </div>
              )}

              <RouteSummaryList
                routes={analysis.routes}
                selectedRouteId={activeRoute?.id ?? ""}
                allNoTravel={analysis.trip.all_no_travel}
                onSelectRoute={(id) => {
                  setSelectedRouteId(id);
                  setFocusedCheckpoint(null);
                }}
              />

              {activeRoute && (
                <CheckpointList
                  routeName={activeRoute.name}
                  checkpoints={activeRoute.checkpoints}
                  selectedCheckpointIdx={focusedCheckpoint?.checkpoint.index ?? null}
                  onSelectCheckpoint={(cp) =>
                    setFocusedCheckpoint({ checkpoint: cp, nonce: Date.now() })
                  }
                />
              )}

              {/* Transparent operational disclosures & data provider credits */}
              <div className="flex items-start gap-2 rounded-lg border border-slate-800/80 bg-slate-900/50 p-2.5 text-[11px] leading-relaxed text-slate-400">
                <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-500" />
                <div className="space-y-0.5">
                  <p>{analysis.meta.assumptions.eta_model}</p>
                  <p>{analysis.meta.assumptions.routing_profile}</p>
                  <p>{analysis.meta.assumptions.wind_metric}</p>
                  <p className="pt-1 text-[10px] text-slate-500">
                    Data: Open-Meteo (weather) · OSRM / OpenStreetMap (routing) · Photon (geocoding)
                  </p>
                </div>
              </div>
            </section>
          )}
        </div>
      </aside>

      {/* Full-bleed interactive MapLibre map (shrink-0 preserves 55vh on mobile flex-col) */}
      <main className="h-[55vh] min-h-[380px] shrink-0 lg:h-full lg:flex-1">
        <RouteMap
          analysis={analysis}
          selectedRouteId={activeRoute?.id ?? null}
          focusedCheckpoint={focusedCheckpoint}
          onSelectRoute={(id) => {
            setSelectedRouteId(id);
            setFocusedCheckpoint(null);
          }}
          onSelectCheckpoint={(cp) =>
            setFocusedCheckpoint({ checkpoint: cp, nonce: Date.now() })
          }
        />
      </main>
    </div>
  );
}
