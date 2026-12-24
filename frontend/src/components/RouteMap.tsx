import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import type {
  AnalyzedRoute,
  HeatmapMetric,
  RouteCheckpoint,
  TripAnalysisResponse,
} from "../types/routing";
import { formatEta } from "../utils/format";
import {
  CorridorHeatmapRenderer,
  interpolateTruckPosition,
} from "../utils/heatmapRenderer";
import { RISK_META } from "../utils/riskColors";
import { ForecastSliderBar } from "./ForecastSliderBar";

const BASEMAP_STYLE = "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json";
const US_CENTER: [number, number] = [-96.5, 39.5];

const RISK_COLOR_EXPRESSION: maplibregl.ExpressionSpecification = [
  "match",
  ["get", "risk_level"],
  0,
  RISK_META[0].hex,
  1,
  RISK_META[1].hex,
  2,
  RISK_META[2].hex,
  3,
  RISK_META[3].hex,
  4,
  RISK_META[4].hex,
  "#94A3B8",
];

function escapeHtml(s: string): string {
  return s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function buildCheckpointPopupHtml(cp: RouteCheckpoint): string {
  const meta = RISK_META[cp.risk.level];
  const gustText =
    cp.weather.wind_gusts_mph != null
      ? ` <span style="color:#94a3b8">(gusts ${cp.weather.wind_gusts_mph.toFixed(0)} mph)</span>`
      : "";
  const tempText =
    cp.weather.temp_f != null ? `${Math.round(cp.weather.temp_f)}°F` : "—";

  return `
    <div style="min-width:215px;font-size:12px;line-height:1.45;">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;">
        <strong style="font-size:13px;color:#fff;">Mile ${Math.round(cp.mile_marker)}</strong>
        <span style="background:${meta.hex}26;color:${meta.hex};border:1px solid ${meta.hex}80;border-radius:999px;padding:1px 8px;font-size:11px;font-weight:600;">
          ${escapeHtml(meta.label)}
        </span>
      </div>
      <div style="color:#94a3b8;font-size:11px;margin-bottom:8px;">
        ETA: <span style="color:#e2e8f0;font-weight:500;">${escapeHtml(formatEta(cp.eta_utc))}</span>
      </div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:4px 10px;background:#020617;border-radius:8px;padding:7px 9px;margin-bottom:7px;">
        <div><span style="color:#94a3b8;">Wind:</span> <strong>${cp.weather.wind_mph.toFixed(1)} mph</strong>${gustText}</div>
        <div><span style="color:#94a3b8;">Temp:</span> <strong>${tempText}</strong></div>
        <div><span style="color:#94a3b8;">Rain:</span> <strong>${cp.weather.rain_in_hr.toFixed(2)} in/hr</strong></div>
        <div><span style="color:#94a3b8;">Snow:</span> <strong>${cp.weather.snow_in_hr.toFixed(2)} in/hr</strong></div>
      </div>
      <div style="font-size:11px;color:${cp.risk.load_escalated ? "#fcd34d" : "#cbd5e1"};">
        ${escapeHtml(cp.risk.reason)}
      </div>
    </div>
  `;
}

function buildTruckPopupHtml(
  route: AnalyzedRoute,
  hourOffset: number
): string {
  const pos = interpolateTruckPosition(route, hourOffset);
  if (!pos) return "";
  const cp = pos.nearestCheckpoint;
  const meta = RISK_META[cp.risk.level];
  return `
    <div style="min-width:220px;font-size:12px;line-height:1.45;">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:4px;">
        <strong style="color:#38bdf8;">Truck Position (+${hourOffset.toFixed(1)}h)</strong>
        <span style="background:${meta.hex}26;color:${meta.hex};border:1px solid ${meta.hex}80;border-radius:999px;padding:1px 7px;font-size:10px;font-weight:600;">
          ${escapeHtml(meta.label)}
        </span>
      </div>
      <div style="color:#e2e8f0;font-size:11px;margin-bottom:6px;">
        ${pos.arrived ? "Arrived at destination" : `~Mile ${Math.round(pos.mileMarker)} on ${escapeHtml(route.name)}`}
      </div>
      <div style="background:#020617;border-radius:8px;padding:6px 8px;font-size:11px;margin-bottom:6px;">
        <div>Nearest checkpoint: <strong>Mile ${Math.round(cp.mile_marker)}</strong> (${escapeHtml(formatEta(cp.eta_utc))})</div>
        <div style="color:#cbd5e1;margin-top:2px;">
          Wind ${cp.weather.wind_mph.toFixed(1)} mph · Rain ${cp.weather.rain_in_hr.toFixed(2)} in/h · Snow ${cp.weather.snow_in_hr.toFixed(2)} in/h
        </div>
      </div>
      <div style="color:#94a3b8;font-size:10px;">
        Heatmap aligns approximately here (blended across nearby cells &amp; hours).
      </div>
    </div>
  `;
}

interface RouteMapProps {
  analysis: TripAnalysisResponse | null;
  selectedRouteId: string | null;
  focusedCheckpoint: { checkpoint: RouteCheckpoint; nonce: number } | null;
  onSelectRoute: (routeId: string) => void;
  onSelectCheckpoint: (cp: RouteCheckpoint) => void;
}

function createTruckMarkerElement(): HTMLButtonElement {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.setAttribute("aria-label", "Inspect simulated truck position");
  btn.style.cssText =
    "display:flex;align-items:center;justify-content:center;width:30px;height:30px;" +
    "border-radius:9999px;background:#0ea5e9;border:2.5px solid #ffffff;" +
    "box-shadow:0 4px 14px rgba(2,6,23,0.75);cursor:pointer;transform:translateY(-14px);";
  btn.innerHTML =
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#020617" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">' +
    '<path d="M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2"/>' +
    '<path d="M15 18H9"/><path d="M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.624l-3.48-4.35A1 1 0 0 0 17.52 8H14"/>' +
    '<circle cx="17" cy="18" r="2"/><circle cx="7" cy="18" r="2"/></svg>';
  return btn;
}

export function RouteMap({
  analysis,
  selectedRouteId,
  focusedCheckpoint,
  onSelectRoute,
  onSelectCheckpoint,
}: RouteMapProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const popupRef = useRef<maplibregl.Popup | null>(null);
  const truckMarkerRef = useRef<maplibregl.Marker | null>(null);
  const mapReadyRef = useRef(false);
  const [mapReady, setMapReady] = useState(false);

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const rendererRef = useRef<CorridorHeatmapRenderer | null>(null);
  const currentHourRef = useRef(0);
  const [metric, setMetric] = useState<HeatmapMetric>("risk");
  const metricRef = useRef<HeatmapMetric>("risk");
  metricRef.current = metric;

  const activeRoute = useMemo<AnalyzedRoute | null>(() => {
    if (!analysis || !analysis.routes.length) return null;
    return analysis.routes.find((r) => r.id === selectedRouteId) ?? analysis.routes[0];
  }, [analysis, selectedRouteId]);

  const activeRouteRef = useRef<AnalyzedRoute | null>(null);
  activeRouteRef.current = activeRoute;

  const onSelectRouteRef = useRef(onSelectRoute);
  onSelectRouteRef.current = onSelectRoute;
  const onSelectCheckpointRef = useRef(onSelectCheckpoint);
  onSelectCheckpointRef.current = onSelectCheckpoint;

  // Initialize MapLibre GL map once
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

    const map = new maplibregl.Map({
      container: containerRef.current,
      style: BASEMAP_STYLE,
      center: US_CENTER,
      zoom: 3.8,
      attributionControl: { compact: true },
    });

    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");

    const popup = new maplibregl.Popup({
      closeButton: true,
      closeOnClick: true,
      maxWidth: "280px",
    });
    popupRef.current = popup;

    map.on("load", () => {
      mapReadyRef.current = true;
      setMapReady(true);
    });

    mapRef.current = map;

    return () => {
      truckMarkerRef.current?.remove();
      truckMarkerRef.current = null;
      popup.remove();
      map.remove();
      mapRef.current = null;
      mapReadyRef.current = false;
    };
  }, []);

  // Build offscreen Web Mercator IDW renderer once per trip analysis
  useEffect(() => {
    if (!analysis || !mapReady || !mapRef.current) return;
    const map = mapRef.current;

    const renderer = new CorridorHeatmapRenderer(analysis.heatmap, analysis.routes, 240);
    rendererRef.current = renderer;

    const canvas = document.createElement("canvas");
    canvas.width = renderer.width;
    canvas.height = renderer.height;
    canvasRef.current = canvas;

    const ctx = canvas.getContext("2d");
    if (ctx) {
      // Preserve active slider hour on re-analysis (e.g., changing cargo load at +20h)
      renderer.renderFrame(ctx, currentHourRef.current, metricRef.current);
    }

    // Remove previous heatmap layer & source cleanly
    if (map.getLayer("corridor-heatmap-layer")) map.removeLayer("corridor-heatmap-layer");
    if (map.getSource("corridor-heatmap")) map.removeSource("corridor-heatmap");

    map.addSource("corridor-heatmap", {
      type: "canvas",
      canvas,
      coordinates: renderer.coordinates,
      animate: false,
    });

    // Always place heatmap below the basemap's first symbol layer so city labels stay readable
    const layers = map.getStyle().layers ?? [];
    const beforeId = layers.find((l) => l.type === "symbol")?.id;

    map.addLayer(
      {
        id: "corridor-heatmap-layer",
        type: "raster",
        source: "corridor-heatmap",
        paint: {
          "raster-opacity": 0.9,
          "raster-fade-duration": 0,
        },
      },
      beforeId
    );

    // Ensure initial canvas texture uploads
    const src = map.getSource("corridor-heatmap") as maplibregl.CanvasSource | undefined;
    if (src) {
      src.play();
      requestAnimationFrame(() => src.pause());
    }

    // Fit map smoothly to corridor bounds
    const [west, south, east, north] = analysis.heatmap.bbox;
    const prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    map.fitBounds(
      [
        [west, south],
        [east, north],
      ],
      {
        padding: { top: 48, right: 48, bottom: 165, left: 48 },
        duration: prefersReduced ? 0 : 700,
      }
    );
  }, [analysis, mapReady]);

  // Update route layers, checkpoints, origin/destination pins, and truck marker
  useEffect(() => {
    if (!mapReady || !mapRef.current) return;
    const map = mapRef.current;

    // Close any stale checkpoint/truck popup when switching routes or re-analyzing
    popupRef.current?.remove();
    truckMarkerRef.current?.remove();
    truckMarkerRef.current = null;

    const cleanupIds = [
      "endpoints-label",
      "endpoints-circle",
      "active-checkpoints-circle",
      "active-route-segments",
      "active-route-casing",
      "alt-routes-line",
    ];
    for (const id of cleanupIds) {
      if (map.getLayer(id)) map.removeLayer(id);
    }
    const sourceIds = [
      "endpoints",
      "active-checkpoints",
      "active-route-segments",
      "active-route-full",
      "alt-routes",
    ];
    for (const id of sourceIds) {
      if (map.getSource(id)) map.removeSource(id);
    }

    if (!analysis || !activeRoute) return;

    // 1. Alternative (inactive) routes
    const altFeatures: GeoJSON.Feature<GeoJSON.LineString>[] = analysis.routes
      .filter((r) => r.id !== activeRoute.id)
      .map((r) => ({
        type: "Feature",
        properties: { route_id: r.id, name: r.name },
        geometry: r.geometry,
      }));

    map.addSource("alt-routes", {
      type: "geojson",
      data: { type: "FeatureCollection", features: altFeatures },
    });

    map.addLayer({
      id: "alt-routes-line",
      type: "line",
      source: "alt-routes",
      layout: { "line-join": "round", "line-cap": "round" },
      paint: {
        "line-color": "#64748B",
        "line-width": 4,
        "line-opacity": 0.65,
        "line-dasharray": [2, 1.5],
      },
    });

    // 2. Active route dark casing + risk-colored segments matching route cards
    map.addSource("active-route-full", {
      type: "geojson",
      data: {
        type: "Feature",
        properties: { route_id: activeRoute.id },
        geometry: activeRoute.geometry,
      },
    });

    map.addLayer({
      id: "active-route-casing",
      type: "line",
      source: "active-route-full",
      layout: { "line-join": "round", "line-cap": "round" },
      paint: {
        "line-color": "#020617",
        "line-width": 8.5,
        "line-opacity": 0.9,
      },
    });

    const segmentFeatures: GeoJSON.Feature<GeoJSON.LineString>[] =
      activeRoute.risk_segments.map((seg) => ({
        type: "Feature",
        properties: {
          risk_level: seg.risk_level,
          checkpoint_index: seg.checkpoint_index,
        },
        geometry: {
          type: "LineString",
          coordinates: seg.coordinates,
        },
      }));

    map.addSource("active-route-segments", {
      type: "geojson",
      data: { type: "FeatureCollection", features: segmentFeatures },
    });

    map.addLayer({
      id: "active-route-segments",
      type: "line",
      source: "active-route-segments",
      layout: { "line-join": "round", "line-cap": "round" },
      paint: {
        "line-color": RISK_COLOR_EXPRESSION,
        "line-width": 5,
        "line-opacity": 0.96,
      },
    });

    // 3. Risk-colored checkpoint circles
    const cpFeatures: GeoJSON.Feature<GeoJSON.Point>[] = activeRoute.checkpoints.map((cp) => ({
      type: "Feature",
      properties: {
        index: cp.index,
        risk_level: cp.risk.level,
        mile_marker: cp.mile_marker,
      },
      geometry: {
        type: "Point",
        coordinates: [cp.lng, cp.lat],
      },
    }));

    map.addSource("active-checkpoints", {
      type: "geojson",
      data: { type: "FeatureCollection", features: cpFeatures },
    });

    map.addLayer({
      id: "active-checkpoints-circle",
      type: "circle",
      source: "active-checkpoints",
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 3, 3.5, 7, 6, 10, 8],
        "circle-color": RISK_COLOR_EXPRESSION,
        "circle-stroke-color": "#020617",
        "circle-stroke-width": 1.75,
      },
    });

    // 4. Origin (A) and Destination (B) pins
    const endpointFeatures: GeoJSON.Feature<GeoJSON.Point>[] = [
      {
        type: "Feature",
        properties: { code: "A", color: "#38BDF8" },
        geometry: {
          type: "Point",
          coordinates: [analysis.trip.origin.lng, analysis.trip.origin.lat],
        },
      },
      {
        type: "Feature",
        properties: { code: "B", color: "#F43F5E" },
        geometry: {
          type: "Point",
          coordinates: [analysis.trip.destination.lng, analysis.trip.destination.lat],
        },
      },
    ];

    map.addSource("endpoints", {
      type: "geojson",
      data: { type: "FeatureCollection", features: endpointFeatures },
    });

    map.addLayer({
      id: "endpoints-circle",
      type: "circle",
      source: "endpoints",
      paint: {
        "circle-radius": 11,
        "circle-color": ["get", "color"],
        "circle-stroke-color": "#020617",
        "circle-stroke-width": 2.5,
      },
    });

    map.addLayer({
      id: "endpoints-label",
      type: "symbol",
      source: "endpoints",
      layout: {
        "text-field": ["get", "code"],
        "text-size": 11,
        "text-font": ["Open Sans Bold", "Arial Unicode MS Bold"],
        "text-allow-overlap": true,
      },
      paint: { "text-color": "#020617" },
    });

    // 5. Moving Truck SVG Marker synced to slider hour (elevated so A/B endpoint pins stay visible)
    const initPos = interpolateTruckPosition(activeRoute, currentHourRef.current);
    const truckEl = createTruckMarkerElement();
    truckEl.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const route = activeRouteRef.current;
      if (!route || !popupRef.current) return;
      const pos = interpolateTruckPosition(route, currentHourRef.current);
      if (!pos) return;
      popupRef.current
        .setLngLat([pos.lng, pos.lat])
        .setHTML(buildTruckPopupHtml(route, currentHourRef.current))
        .addTo(map);
    });
    if (initPos) {
      truckMarkerRef.current = new maplibregl.Marker({ element: truckEl, anchor: "center" })
        .setLngLat([initPos.lng, initPos.lat])
        .addTo(map);
    }

    // Event handlers for clicking alternatives and checkpoints
    const handleAltClick = (e: maplibregl.MapLayerMouseEvent) => {
      const rid = e.features?.[0]?.properties?.route_id;
      if (typeof rid === "string") onSelectRouteRef.current(rid);
    };
    const handleCpClick = (e: maplibregl.MapLayerMouseEvent) => {
      const idx = Number(e.features?.[0]?.properties?.index);
      const cp = activeRouteRef.current?.checkpoints.find((c) => c.index === idx);
      if (cp && popupRef.current) {
        onSelectCheckpointRef.current(cp);
        popupRef.current
          .setLngLat([cp.lng, cp.lat])
          .setHTML(buildCheckpointPopupHtml(cp))
          .addTo(map);
      }
    };

    const setPointer = () => {
      map.getCanvas().style.cursor = "pointer";
    };
    const clearPointer = () => {
      map.getCanvas().style.cursor = "";
    };

    map.on("click", "alt-routes-line", handleAltClick);
    map.on("click", "active-checkpoints-circle", handleCpClick);
    map.on("mouseenter", "alt-routes-line", setPointer);
    map.on("mouseleave", "alt-routes-line", clearPointer);
    map.on("mouseenter", "active-checkpoints-circle", setPointer);
    map.on("mouseleave", "active-checkpoints-circle", clearPointer);

    return () => {
      truckMarkerRef.current?.remove();
      truckMarkerRef.current = null;
      map.off("click", "alt-routes-line", handleAltClick);
      map.off("click", "active-checkpoints-circle", handleCpClick);
      map.off("mouseenter", "alt-routes-line", setPointer);
      map.off("mouseleave", "alt-routes-line", clearPointer);
      map.off("mouseenter", "active-checkpoints-circle", setPointer);
      map.off("mouseleave", "active-checkpoints-circle", clearPointer);
    };
  }, [analysis, activeRoute, mapReady]);

  // Pan and open popup when user clicks a checkpoint in the sidebar list (supports re-clicking same checkpoint)
  useEffect(() => {
    if (!focusedCheckpoint || !mapRef.current || !popupRef.current) return;
    const cp = focusedCheckpoint.checkpoint;
    const map = mapRef.current;
    const prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    map.easeTo({
      center: [cp.lng, cp.lat],
      zoom: Math.max(map.getZoom(), 7.5),
      duration: prefersReduced ? 0 : 450,
    });
    popupRef.current
      .setLngLat([cp.lng, cp.lat])
      .setHTML(buildCheckpointPopupHtml(cp))
      .addTo(map);
  }, [focusedCheckpoint]);

  // High-frequency 60fps callback from ForecastSliderBar (zero React re-renders on map/sidebar!)
  const handleFrameUpdate = useCallback((hourFloat: number, isAnimating: boolean) => {
    currentHourRef.current = hourFloat;
    const map = mapRef.current;
    const renderer = rendererRef.current;
    const canvas = canvasRef.current;

    if (map && renderer && canvas) {
      const ctx = canvas.getContext("2d");
      if (ctx) {
        renderer.renderFrame(ctx, hourFloat, metricRef.current);
      }
      const src = map.getSource("corridor-heatmap") as maplibregl.CanvasSource | undefined;
      if (src) {
        if (isAnimating) {
          src.play();
        } else {
          src.play();
          requestAnimationFrame(() => src.pause());
        }
      }
    }

    const route = activeRouteRef.current;
    if (route && truckMarkerRef.current) {
      const pos = interpolateTruckPosition(route, hourFloat);
      if (pos) {
        truckMarkerRef.current.setLngLat([pos.lng, pos.lat]);
      }
    }
  }, []);

  // Re-render canvas immediately when metric switches (Risk / Wind / Rain / Snow)
  const handleMetricChange = useCallback(
    (nextMetric: HeatmapMetric) => {
      metricRef.current = nextMetric;
      setMetric(nextMetric);
      handleFrameUpdate(currentHourRef.current, false);
    },
    [handleFrameUpdate]
  );

  return (
    <div className="relative h-full w-full overflow-hidden bg-slate-950">
      <div ref={containerRef} className="h-full w-full" />

      {/* Empty state overlay before first analysis */}
      {!analysis && (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center p-6">
          <div className="max-w-sm rounded-2xl border border-slate-700/80 bg-slate-950/85 p-5 text-center shadow-2xl backdrop-blur-md">
            <h2 className="text-sm font-semibold text-white">
              Weather-Aware Freight Corridor Map
            </h2>
            <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
              Enter an origin, destination, departure time, and cargo weight — or pick an example
              corridor — to compare up to 3 routes, checkpoint ETAs, and a 48-hour weather heatmap.
            </p>
          </div>
        </div>
      )}

      {/* Floating 0-48h corridor forecast slider bar (clear of bottom-right map attribution) */}
      {analysis && activeRoute && (
        <div className="pointer-events-none absolute inset-x-0 bottom-9 z-20 flex justify-center px-3 sm:px-6">
          <ForecastSliderBar
            baseTimeUtc={analysis.heatmap.base_time_utc}
            routeDurationHours={activeRoute.duration_seconds / 3600}
            metric={metric}
            onMetricChange={handleMetricChange}
            onFrameUpdate={handleFrameUpdate}
          />
        </div>
      )}
    </div>
  );
}
