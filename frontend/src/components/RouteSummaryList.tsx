import { AlertTriangle, CheckCircle2, Clock, Route as RouteIcon, ShieldAlert } from "lucide-react";
import type { AnalyzedRoute } from "../types/routing";
import { formatDuration, formatEta, formatMiles } from "../utils/format";
import { RISK_META } from "../utils/riskColors";

interface RouteSummaryListProps {
  routes: AnalyzedRoute[];
  selectedRouteId: string;
  allNoTravel: boolean;
  onSelectRoute: (routeId: string) => void;
}

export function RouteSummaryList({
  routes,
  selectedRouteId,
  allNoTravel,
  onSelectRoute,
}: RouteSummaryListProps) {
  return (
    <div className="space-y-2.5">
      {allNoTravel && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-xl border border-purple-400/70 bg-purple-950/70 p-3 text-xs text-purple-100"
        >
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-purple-300" />
          <div>
            <div className="font-semibold text-purple-100">
              No Travel Advisory — Delay Departure
            </div>
            <p className="mt-0.5 text-purple-200/85">
              Every route encounters No Travel conditions for this load weight. Use the 0–48h
              forecast slider to find a safer departure window.
            </p>
          </div>
        </div>
      )}

      {routes.map((route) => {
        const selected = route.id === selectedRouteId;
        const s = route.risk_summary;
        const total = Math.max(0.01, route.distance_miles);

        const barSegments: { key: string; miles: number; hex: string; label: string }[] = [
          { key: "low", miles: s.low_miles, hex: RISK_META[0].hex, label: "Low" },
          { key: "mod", miles: s.moderate_miles, hex: RISK_META[1].hex, label: "Moderate" },
          { key: "high", miles: s.high_miles, hex: RISK_META[2].hex, label: "High" },
          { key: "sev", miles: s.severe_miles, hex: RISK_META[3].hex, label: "Severe" },
          { key: "nt", miles: s.no_travel_miles, hex: RISK_META[4].hex, label: "No Travel" },
        ].filter((seg) => seg.miles > 0);

        const badgeClass =
          route.is_recommended && s.severe_miles > 0
            ? "border-amber-500/60 bg-amber-500/15 text-amber-300"
            : route.is_recommended
            ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-300"
            : s.no_travel_miles > 0
            ? "border-purple-400/70 bg-purple-500/25 text-purple-200"
            : "border-slate-700 bg-slate-800 text-slate-300";

        return (
          <button
            key={route.id}
            type="button"
            onClick={() => onSelectRoute(route.id)}
            className={`w-full rounded-xl border p-3.5 text-left transition ${
              selected
                ? "border-sky-400/80 bg-slate-900 shadow-lg shadow-sky-950/50 ring-1 ring-sky-400/40"
                : "border-slate-800 bg-slate-900/55 hover:border-slate-700 hover:bg-slate-900/85"
            }`}
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="flex h-5 w-5 items-center justify-center rounded-full bg-slate-800 text-[11px] font-bold text-slate-200">
                    #{route.rank}
                  </span>
                  <span className="truncate text-sm font-semibold text-white">{route.name}</span>
                </div>
                <div className="mt-0.5 truncate text-xs text-slate-400">{route.via_label}</div>
              </div>

              <span
                className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${badgeClass}`}
              >
                {route.is_recommended ? (
                  <CheckCircle2 className="h-3 w-3" />
                ) : s.no_travel_miles > 0 ? (
                  <AlertTriangle className="h-3 w-3" />
                ) : null}
                {route.status_label}
              </span>
            </div>

            {/* Distance, Drive Time, Arrival ETA */}
            <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-300">
              <span className="inline-flex items-center gap-1 font-medium">
                <RouteIcon className="h-3.5 w-3.5 text-slate-400" />
                {formatMiles(route.distance_miles)}
              </span>
              <span className="inline-flex items-center gap-1 font-medium">
                <Clock className="h-3.5 w-3.5 text-slate-400" />
                {formatDuration(route.duration_seconds)}
              </span>
              <span className="text-slate-400">ETA {formatEta(route.eta_utc)}</span>
            </div>

            {/* Stacked risk-mile distribution bar */}
            <div
              className="mt-2.5 flex h-2 w-full overflow-hidden rounded-full bg-slate-800"
              aria-label="Route weather risk mileage breakdown"
            >
              {barSegments.map((seg) => (
                <div
                  key={seg.key}
                  style={{
                    width: `${(seg.miles / total) * 100}%`,
                    backgroundColor: seg.hex,
                  }}
                  title={`${seg.label}: ${seg.miles.toFixed(1)} mi`}
                />
              ))}
            </div>

            {/* Key ranking criteria metrics */}
            <div className="mt-2.5 grid grid-cols-4 gap-1.5 rounded-lg bg-slate-950/60 p-2 text-center">
              <div>
                <div className="text-[10px] text-slate-400">No Travel</div>
                <div
                  className={`text-xs font-semibold ${
                    s.no_travel_miles > 0 ? "text-purple-300" : "text-slate-300"
                  }`}
                >
                  {s.no_travel_miles.toFixed(1)} mi
                </div>
              </div>
              <div>
                <div className="text-[10px] text-slate-400">Severe</div>
                <div
                  className={`text-xs font-semibold ${
                    s.severe_miles > 0 ? "text-red-300" : "text-slate-300"
                  }`}
                >
                  {s.severe_miles.toFixed(1)} mi
                </div>
              </div>
              <div>
                <div className="text-[10px] text-slate-400">High</div>
                <div
                  className={`text-xs font-semibold ${
                    s.high_miles > 0 ? "text-orange-300" : "text-slate-300"
                  }`}
                >
                  {s.high_miles.toFixed(1)} mi
                </div>
              </div>
              <div>
                <div className="text-[10px] text-slate-400">Avg Risk</div>
                <div className="text-xs font-semibold text-slate-200">
                  {s.avg_risk_score.toFixed(2)}/4
                </div>
              </div>
            </div>

            <p className="mt-2 text-[11px] leading-relaxed text-slate-300">
              {route.recommendation_reason}
            </p>

            {(s.load_escalated_count > 0 || s.gust_advisory_count > 0) && (
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {s.load_escalated_count > 0 && (
                  <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-300">
                    {s.load_escalated_count} checkpoint{s.load_escalated_count > 1 ? "s" : ""} escalated by load weight
                  </span>
                )}
                {s.gust_advisory_count > 0 && (
                  <span className="rounded bg-orange-500/15 px-1.5 py-0.5 text-[10px] font-medium text-orange-300">
                    {s.gust_advisory_count} high-gust advisory
                  </span>
                )}
              </div>
            )}
          </button>
        );
      })}
    </div>
  );
}
