import { FormEvent, useState } from "react";
import { Loader2, Navigation, Scale, Clock, Compass } from "lucide-react";
import { geocodePlaces } from "../api/client";
import type { AnalyzeTripRequest, PlacePoint, SampleInterval } from "../types/routing";
import { getShortTimeZoneName, toDateTimeLocalInput } from "../utils/format";
import { PlaceAutocomplete } from "./PlaceAutocomplete";

export interface ExampleCorridor {
  label: string;
  origin: PlacePoint;
  destination: PlacePoint;
  weight: number;
}

export const EXAMPLE_CORRIDORS: ExampleCorridor[] = [
  {
    label: "Denver → Chicago",
    origin: { lat: 39.7392, lng: -104.9903, label: "Denver, CO" },
    destination: { lat: 41.8781, lng: -87.6298, label: "Chicago, IL" },
    weight: 45000,
  },
  {
    label: "Seattle → Salt Lake City",
    origin: { lat: 47.6062, lng: -122.3321, label: "Seattle, WA" },
    destination: { lat: 40.7608, lng: -111.891, label: "Salt Lake City, UT" },
    weight: 35000,
  },
  {
    label: "Buffalo → Boston",
    origin: { lat: 42.8864, lng: -78.8784, label: "Buffalo, NY" },
    destination: { lat: 42.3601, lng: -71.0589, label: "Boston, MA" },
    weight: 20000,
  },
];

const LOAD_PRESETS = [
  { label: "20,000 lb", value: 20000, hint: "Standard" },
  { label: "35,000 lb", value: 35000, hint: ">30k wind rule" },
  { label: "45,000 lb", value: 45000, hint: ">40k wind rule" },
];

const INTERVALS: SampleInterval[] = [10, 25, 50];

interface TripFormProps {
  loading: boolean;
  loadingStage: string;
  onSubmit: (req: AnalyzeTripRequest) => void;
}

export function TripForm({ loading, loadingStage, onSubmit }: TripFormProps) {
  const [origin, setOrigin] = useState<PlacePoint | null>(EXAMPLE_CORRIDORS[0].origin);
  const [originText, setOriginText] = useState(EXAMPLE_CORRIDORS[0].origin.label);
  const [destination, setDestination] = useState<PlacePoint | null>(
    EXAMPLE_CORRIDORS[0].destination
  );
  const [destText, setDestText] = useState(EXAMPLE_CORRIDORS[0].destination.label);
  const [departureLocal, setDepartureLocal] = useState(() => {
    const now = new Date();
    now.setMinutes(0, 0, 0);
    now.setHours(now.getHours() + 1);
    return toDateTimeLocalInput(now);
  });
  const [loadWeight, setLoadWeight] = useState<number>(45000);
  const [interval, setInterval] = useState<SampleInterval>(25);
  const [formError, setFormError] = useState<string | null>(null);
  const [resolving, setResolving] = useState(false);

  const tzShort = getShortTimeZoneName();

  async function resolvePlace(
    selected: PlacePoint | null,
    rawText: string,
    fieldName: string
  ): Promise<PlacePoint> {
    const trimmed = rawText.trim();
    if (!trimmed) {
      throw new Error(`Please enter a ${fieldName}.`);
    }
    if (selected && selected.label === trimmed) {
      return selected;
    }
    const hits = await geocodePlaces(trimmed);
    if (!hits.length) {
      throw new Error(`Could not find "${trimmed}". Try a US city and state (e.g., Denver, CO).`);
    }
    return { lat: hits[0].lat, lng: hits[0].lng, label: hits[0].label };
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setFormError(null);

    if (!departureLocal) {
      setFormError("Please select a departure date and time.");
      return;
    }
    const parsedDep = new Date(departureLocal);
    if (Number.isNaN(parsedDep.getTime())) {
      setFormError("Invalid departure date/time.");
      return;
    }
    if (Number.isNaN(loadWeight) || loadWeight < 0 || loadWeight > 200000) {
      setFormError("Load weight must be between 0 and 200,000 lb.");
      return;
    }

    try {
      setResolving(true);
      const [resolvedOrigin, resolvedDest] = await Promise.all([
        resolvePlace(origin, originText, "origin"),
        resolvePlace(destination, destText, "destination"),
      ]);
      setOrigin(resolvedOrigin);
      setOriginText(resolvedOrigin.label);
      setDestination(resolvedDest);
      setDestText(resolvedDest.label);

      onSubmit({
        origin: resolvedOrigin,
        destination: resolvedDest,
        departure_time: parsedDep.toISOString(),
        load_weight_lb: loadWeight,
        sample_interval_miles: interval,
      });
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Unable to resolve locations.");
    } finally {
      setResolving(false);
    }
  }

  function applyExample(ex: ExampleCorridor) {
    setOrigin(ex.origin);
    setOriginText(ex.origin.label);
    setDestination(ex.destination);
    setDestText(ex.destination.label);
    setLoadWeight(ex.weight);
    setFormError(null);
    const parsedDep = new Date(departureLocal);
    const depIso = Number.isNaN(parsedDep.getTime())
      ? new Date().toISOString()
      : parsedDep.toISOString();
    onSubmit({
      origin: ex.origin,
      destination: ex.destination,
      departure_time: depIso,
      load_weight_lb: ex.weight,
      sample_interval_miles: interval,
    });
  }

  const busy = loading || resolving;

  return (
    <form onSubmit={handleSubmit} className="space-y-3.5">
      <div className="space-y-2.5">
        <PlaceAutocomplete
          id="origin-input"
          label="Origin"
          placeholder="City, State (e.g., Denver, CO)"
          dotColor="#38BDF8"
          value={origin}
          text={originText}
          onTextChange={(t) => {
            setOriginText(t);
            if (origin && origin.label !== t) setOrigin(null);
          }}
          onSelect={setOrigin}
        />

        <PlaceAutocomplete
          id="dest-input"
          label="Destination"
          placeholder="City, State (e.g., Chicago, IL)"
          dotColor="#F43F5E"
          value={destination}
          text={destText}
          onTextChange={(t) => {
            setDestText(t);
            if (destination && destination.label !== t) setDestination(null);
          }}
          onSelect={setDestination}
        />
      </div>

      {/* Quick live US corridor chips */}
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="text-[11px] font-medium text-slate-400">Examples:</span>
        {EXAMPLE_CORRIDORS.map((ex) => (
          <button
            key={ex.label}
            type="button"
            disabled={busy}
            onClick={() => applyExample(ex)}
            className="rounded-md border border-slate-700/80 bg-slate-800/70 px-2 py-0.5 text-[11px] text-slate-300 transition hover:border-sky-500/60 hover:bg-slate-800 hover:text-white disabled:opacity-50"
          >
            {ex.label}
          </button>
        ))}
      </div>

      {/* Departure time */}
      <div>
        <div className="mb-1 flex items-center justify-between">
          <label
            htmlFor="departure-input"
            className="flex items-center gap-1.5 text-xs font-medium text-slate-300"
          >
            <Clock className="h-3.5 w-3.5 text-slate-400" />
            Departure Date &amp; Time
          </label>
          <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-medium text-slate-400">
            {tzShort}
          </span>
        </div>
        <input
          id="departure-input"
          type="datetime-local"
          value={departureLocal}
          onChange={(e) => setDepartureLocal(e.target.value)}
          className="w-full rounded-lg border border-slate-700/90 bg-slate-900/90 px-3 py-2 text-sm text-slate-100 transition focus:border-sky-400 focus:outline-none focus:ring-1 focus:ring-sky-400"
        />
      </div>

      {/* Load weight + presets */}
      <div>
        <div className="mb-1 flex items-center justify-between">
          <label
            htmlFor="load-weight-input"
            className="flex items-center gap-1.5 text-xs font-medium text-slate-300"
          >
            <Scale className="h-3.5 w-3.5 text-slate-400" />
            Cargo Load Weight (lb)
          </label>
          <span className="text-[11px] text-slate-400">
            {loadWeight > 40000
              ? "Wind ≥35 mph escalated"
              : loadWeight > 30000
              ? "Wind ≥45 mph escalated"
              : "Base wind rules"}
          </span>
        </div>
        <input
          id="load-weight-input"
          type="number"
          min={0}
          max={200000}
          step={500}
          value={Number.isNaN(loadWeight) ? "" : loadWeight}
          onChange={(e) => setLoadWeight(e.target.value === "" ? 0 : Number(e.target.value))}
          className="w-full rounded-lg border border-slate-700/90 bg-slate-900/90 px-3 py-2 text-sm text-slate-100 transition focus:border-sky-400 focus:outline-none focus:ring-1 focus:ring-sky-400"
        />
        <div className="mt-1.5 grid grid-cols-3 gap-1.5">
          {LOAD_PRESETS.map((p) => {
            const active = loadWeight === p.value;
            return (
              <button
                key={p.value}
                type="button"
                onClick={() => setLoadWeight(p.value)}
                className={`rounded-md border px-2 py-1 text-left transition ${
                  active
                    ? "border-sky-400/70 bg-sky-500/15 text-sky-200"
                    : "border-slate-700/80 bg-slate-900/70 text-slate-300 hover:border-slate-600"
                }`}
              >
                <div className="text-xs font-semibold">{p.label}</div>
                <div className="text-[10px] text-slate-400">{p.hint}</div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Sampling interval */}
      <div>
        <div className="mb-1 flex items-center gap-1.5 text-xs font-medium text-slate-300">
          <Compass className="h-3.5 w-3.5 text-slate-400" />
          Weather Sampling Interval
        </div>
        <div className="grid grid-cols-3 gap-1.5 rounded-lg border border-slate-800 bg-slate-900/80 p-1">
          {INTERVALS.map((val) => {
            const active = interval === val;
            return (
              <button
                key={val}
                type="button"
                onClick={() => setInterval(val)}
                className={`rounded-md py-1.5 text-xs font-semibold transition ${
                  active
                    ? "bg-sky-500 text-slate-950 shadow-sm"
                    : "text-slate-300 hover:bg-slate-800 hover:text-white"
                }`}
              >
                Every {val} mi
              </button>
            );
          })}
        </div>
      </div>

      {formError && (
        <div className="rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-200">
          {formError}
        </div>
      )}

      <button
        type="submit"
        disabled={busy}
        className="flex w-full items-center justify-center gap-2 rounded-lg bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 shadow-lg shadow-sky-500/20 transition hover:bg-sky-400 disabled:cursor-not-allowed disabled:opacity-60"
      >
        {busy ? (
          <>
            <Loader2 className="h-4 w-4 animate-spin" />
            <span>{resolving ? "Resolving locations..." : loadingStage}</span>
          </>
        ) : (
          <>
            <Navigation className="h-4 w-4" />
            <span>Analyze Safest Routes</span>
          </>
        )}
      </button>
    </form>
  );
}
