import { Wind, CloudRain, Snowflake } from "lucide-react";
import type { RouteCheckpoint } from "../types/routing";
import { formatEta } from "../utils/format";
import { RiskBadge } from "./RiskBadge";

interface CheckpointListProps {
  routeName: string;
  checkpoints: RouteCheckpoint[];
  selectedCheckpointIdx: number | null;
  onSelectCheckpoint: (cp: RouteCheckpoint) => void;
}

export function CheckpointList({
  routeName,
  checkpoints,
  selectedCheckpointIdx,
  onSelectCheckpoint,
}: CheckpointListProps) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/60">
      <div className="flex items-center justify-between border-b border-slate-800 px-3.5 py-2.5">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-300">
          {routeName} Checkpoints ({checkpoints.length})
        </h3>
        <span className="text-[11px] text-slate-400">Click to inspect on map</span>
      </div>

      <div className="max-h-72 divide-y divide-slate-800/70 overflow-y-auto">
        {checkpoints.map((cp) => {
          const active = cp.index === selectedCheckpointIdx;
          return (
            <button
              key={cp.index}
              type="button"
              onClick={() => onSelectCheckpoint(cp)}
              className={`flex w-full items-start justify-between gap-2 px-3.5 py-2.5 text-left transition ${
                active ? "bg-sky-500/15" : "hover:bg-slate-800/60"
              }`}
            >
              <div className="min-w-0 space-y-1">
                <div className="flex items-center gap-2 text-xs">
                  <span className="font-semibold text-white">
                    Mile {Math.round(cp.mile_marker)}
                  </span>
                  <span className="text-slate-400">{formatEta(cp.eta_utc)}</span>
                </div>
                <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-300">
                  <span className="inline-flex items-center gap-1">
                    <Wind className="h-3 w-3 text-slate-400" />
                    {cp.weather.wind_mph.toFixed(0)} mph
                    {cp.weather.wind_gusts_mph != null && cp.weather.wind_gusts_mph >= 55 && (
                      <span className="text-orange-300">
                        (gusts {cp.weather.wind_gusts_mph.toFixed(0)})
                      </span>
                    )}
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <CloudRain className="h-3 w-3 text-sky-400" />
                    {cp.weather.rain_in_hr.toFixed(2)} in/h
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <Snowflake className="h-3 w-3 text-indigo-300" />
                    {cp.weather.snow_in_hr.toFixed(2)} in/h
                  </span>
                </div>
                {cp.risk.load_escalated && (
                  <div className="text-[10px] font-medium text-amber-300">{cp.risk.reason}</div>
                )}
              </div>

              <div className="shrink-0 pt-0.5">
                <RiskBadge level={cp.risk.level} compact />
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}
