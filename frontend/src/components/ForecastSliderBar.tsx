import { useEffect, useRef, useState } from "react";
import { Pause, Play, Truck } from "lucide-react";
import type { HeatmapMetric } from "../types/routing";
import { formatForecastClock } from "../utils/format";
import { RISK_LEVELS, RISK_META } from "../utils/riskColors";

const METRICS: { id: HeatmapMetric; label: string }[] = [
  { id: "risk", label: "Combined Risk" },
  { id: "wind", label: "Wind" },
  { id: "rain", label: "Rain" },
  { id: "snow", label: "Snow" },
];

interface ForecastSliderBarProps {
  baseTimeUtc: string;
  routeDurationHours: number;
  metric: HeatmapMetric;
  onMetricChange: (metric: HeatmapMetric) => void;
  onFrameUpdate: (hourFloat: number, isAnimating: boolean) => void;
}

export function ForecastSliderBar({
  baseTimeUtc,
  routeDurationHours,
  metric,
  onMetricChange,
  onFrameUpdate,
}: ForecastSliderBarProps) {
  const [playing, setPlaying] = useState(false);
  const [displayHour, setDisplayHour] = useState(0);
  const hourRef = useRef(0);
  const draggingRef = useRef(false);
  const rafRef = useRef<number | null>(null);
  const lastTsRef = useRef<number | null>(null);
  const lastLabelUpdateRef = useRef(0);

  // Reset slider to departure (0h) when a new trip is analyzed
  useEffect(() => {
    setPlaying(false);
    hourRef.current = 0;
    setDisplayHour(0);
    onFrameUpdate(0, false);
  }, [baseTimeUtc, onFrameUpdate]);

  // Ref-driven 60fps playback loop: updates canvas + truck at 60fps, throttles React label to ~15fps
  useEffect(() => {
    if (!playing) {
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
      lastTsRef.current = null;
      onFrameUpdate(hourRef.current, false);
      return;
    }

    const prefersReduced =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const hoursPerSecond = prefersReduced ? 2.0 : 3.5;

    const tick = (now: number) => {
      if (lastTsRef.current === null) {
        lastTsRef.current = now;
      }
      const dtSec = Math.min(0.1, (now - lastTsRef.current) / 1000);
      lastTsRef.current = now;

      let next = hourRef.current + dtSec * hoursPerSecond;
      if (next > 48) next = 0;
      hourRef.current = next;

      onFrameUpdate(next, true);

      if (now - lastLabelUpdateRef.current >= 65) {
        lastLabelUpdateRef.current = now;
        setDisplayHour(next);
      }
      rafRef.current = requestAnimationFrame(tick);
    };

    rafRef.current = requestAnimationFrame(tick);
    return () => {
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
      onFrameUpdate(hourRef.current, false);
    };
  }, [playing, onFrameUpdate]);

  function handleSliderInput(val: number) {
    hourRef.current = val;
    setDisplayHour(val);
    onFrameUpdate(val, draggingRef.current);
  }

  const tripSpanPct = Math.min(100, (routeDurationHours / 48) * 100);
  const truckPct = Math.min(100, (displayHour / 48) * 100);
  const roundedHour = Math.round(displayHour * 4) / 4;

  return (
    <div className="pointer-events-auto w-full max-w-2xl rounded-2xl border border-slate-700/80 bg-slate-950/92 p-3.5 shadow-2xl backdrop-blur-md">
      {/* Top row: Play button + Clock + Metric tabs */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={() => setPlaying((p) => !p)}
            aria-label={playing ? "Pause forecast playback" : "Play 48-hour forecast playback"}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-sky-500 text-slate-950 transition hover:bg-sky-400"
          >
            {playing ? <Pause className="h-4 w-4" /> : <Play className="ml-0.5 h-4 w-4" />}
          </button>

          <div>
            <div className="flex items-center gap-2">
              <span className="text-xs font-semibold text-white">
                +{Math.floor(roundedHour)}h{" "}
                {Math.round((roundedHour % 1) * 60) > 0
                  ? `${Math.round((roundedHour % 1) * 60)}m`
                  : ""}
              </span>
              <span className="text-xs text-slate-300">
                {formatForecastClock(baseTimeUtc, roundedHour)}
              </span>
            </div>
            <div className="flex items-center gap-1.5 text-[10px] text-slate-400">
              <Truck className="h-3 w-3 text-sky-400" />
              <span>
                {displayHour >= routeDurationHours
                  ? "Truck arrived at destination"
                  : `Truck in transit (${Math.round(
                      (displayHour / Math.max(0.1, routeDurationHours)) * 100
                    )}% of drive)`}
              </span>
            </div>
          </div>
        </div>

        {/* Metric selector */}
        <div
          className="flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-900/90 p-0.5"
          role="group"
          aria-label="Heatmap weather layer"
        >
          {METRICS.map((m) => {
            const active = m.id === metric;
            return (
              <button
                key={m.id}
                type="button"
                onClick={() => onMetricChange(m.id)}
                className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition ${
                  active
                    ? "bg-sky-500 text-slate-950"
                    : "text-slate-300 hover:bg-slate-800 hover:text-white"
                }`}
              >
                {m.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Slider with trip duration span indicator */}
      <div className="mt-3">
        <div className="relative flex items-center">
          {/* Trip span track bar */}
          <div className="pointer-events-none absolute inset-x-0 h-1.5 overflow-hidden rounded-full bg-slate-800">
            <div
              className="h-full bg-sky-500/35"
              style={{ width: `${tripSpanPct}%` }}
              title="Active route driving window"
            />
            <div
              className="absolute top-0 bottom-0 left-0 bg-sky-400"
              style={{ width: `${truckPct}%` }}
            />
          </div>

          <input
            type="range"
            min={0}
            max={48}
            step={0.25}
            value={displayHour}
            aria-label="Forecast hour offset from departure (0 to 48 hours)"
            onPointerDown={() => {
              draggingRef.current = true;
              setPlaying(false);
            }}
            onPointerUp={() => {
              draggingRef.current = false;
              onFrameUpdate(hourRef.current, false);
            }}
            onPointerCancel={() => {
              draggingRef.current = false;
              onFrameUpdate(hourRef.current, false);
            }}
            onChange={(e) => handleSliderInput(Number(e.target.value))}
            className="relative z-10 h-5 w-full cursor-pointer appearance-none bg-transparent accent-sky-400"
          />
        </div>

        <div className="mt-0.5 flex justify-between text-[10px] text-slate-400">
          <span>Departure (0h)</span>
          <span>+12h</span>
          <span>+24h</span>
          <span>+36h</span>
          <span>+48h</span>
        </div>
      </div>

      {/* Legend + route color clarity note */}
      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 pt-2">
        <div className="flex flex-wrap items-center gap-2.5">
          {RISK_LEVELS.map((lvl) => (
            <span key={lvl} className="inline-flex items-center gap-1 text-[10px] text-slate-300">
              <span
                className="h-2.5 w-2.5 rounded-sm"
                style={{ backgroundColor: RISK_META[lvl].hex }}
                aria-hidden="true"
              />
              {RISK_META[lvl].label}
            </span>
          ))}
        </div>
        <span className="text-[10px] text-slate-400">
          Route colors use arrival time · Heatmap shows forecast at +{Math.round(displayHour)}h
        </span>
      </div>
    </div>
  );
}
