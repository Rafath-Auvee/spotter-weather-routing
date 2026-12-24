import type { AnalyzedRoute, HeatmapData, HeatmapMetric, RouteCheckpoint } from "../types/routing";

const DEG_TO_RAD = Math.PI / 180;
const RAD_TO_DEG = 180 / Math.PI;
const EARTH_RADIUS_MI = 3958.7613;

function latToMercatorY(lat: number): number {
  const clamped = Math.max(-85, Math.min(85, lat));
  const rad = clamped * DEG_TO_RAD;
  return (1 - Math.log(Math.tan(rad) + 1 / Math.cos(rad)) / Math.PI) / 2;
}

function mercatorYToLat(y: number): number {
  const n = Math.PI - 2 * Math.PI * y;
  return RAD_TO_DEG * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n)));
}

function lngToMercatorX(lng: number): number {
  return (lng + 180) / 360;
}

function approxMilesSquared(
  lat1: number,
  lng1: number,
  lat2: number,
  lng2: number,
  cosMeanLat: number
): number {
  const dy = (lat2 - lat1) * 69.0;
  const dx = (lng2 - lng1) * 69.0 * cosMeanLat;
  return dx * dx + dy * dy;
}

function pointToSegmentMilesSq(
  px: number,
  py: number,
  ax: number,
  ay: number,
  bx: number,
  by: number,
  cosMeanLat: number
): number {
  const scaleX = 69.0 * cosMeanLat;
  const scaleY = 69.0;
  const pX = px * scaleX;
  const pY = py * scaleY;
  const aX = ax * scaleX;
  const aY = ay * scaleY;
  const bX = bx * scaleX;
  const bY = by * scaleY;

  const dx = bX - aX;
  const dy = bY - aY;
  const lenSq = dx * dx + dy * dy;
  if (lenSq === 0) {
    const ex = pX - aX;
    const ey = pY - aY;
    return ex * ex + ey * ey;
  }
  const t = Math.max(0, Math.min(1, ((pX - aX) * dx + (pY - aY) * dy) / lenSq));
  const cx = aX + t * dx;
  const cy = aY + t * dy;
  const ex = pX - cx;
  const ey = pY - cy;
  return ex * ex + ey * ey;
}

interface ColorStop {
  v: number;
  r: number;
  g: number;
  b: number;
  a: number;
}

// Smoothly mapped directly to the exact domain thresholds — never sums density!
const COLOR_STOPS: Record<HeatmapMetric, ColorStop[]> = {
  risk: [
    { v: 0.0, r: 16, g: 185, b: 129, a: 36 }, // Low: subtle emerald tint
    { v: 0.5, r: 52, g: 211, b: 153, a: 72 },
    { v: 1.0, r: 245, g: 158, b: 11, a: 140 }, // Moderate: amber
    { v: 2.0, r: 249, g: 115, b: 22, a: 175 }, // High: orange
    { v: 3.0, r: 239, g: 68, b: 68, a: 205 }, // Severe: red
    { v: 4.0, r: 168, g: 85, b: 247, a: 232 }, // No Travel: vivid purple (distinct from Severe red)
  ],
  wind: [
    { v: 0, r: 14, g: 165, b: 233, a: 18 },
    { v: 18, r: 16, g: 185, b: 129, a: 55 },
    { v: 25, r: 245, g: 158, b: 11, a: 135 },
    { v: 35, r: 249, g: 115, b: 22, a: 175 },
    { v: 45, r: 239, g: 68, b: 68, a: 205 },
    { v: 55, r: 168, g: 85, b: 247, a: 232 },
  ],
  rain: [
    { v: 0.0, r: 56, g: 189, b: 248, a: 0 },
    { v: 0.03, r: 56, g: 189, b: 248, a: 55 },
    { v: 0.1, r: 245, g: 158, b: 11, a: 135 },
    { v: 0.25, r: 249, g: 115, b: 22, a: 175 },
    { v: 0.5, r: 239, g: 68, b: 68, a: 205 },
    { v: 1.0, r: 168, g: 85, b: 247, a: 232 },
  ],
  snow: [
    { v: 0.0, r: 147, g: 197, b: 253, a: 0 },
    { v: 0.1, r: 147, g: 197, b: 253, a: 65 },
    { v: 0.5, r: 245, g: 158, b: 11, a: 135 },
    { v: 1.0, r: 249, g: 115, b: 22, a: 175 },
    { v: 2.0, r: 239, g: 68, b: 68, a: 205 },
    { v: 3.0, r: 168, g: 85, b: 247, a: 232 },
  ],
};

function sampleColor(
  value: number,
  stops: ColorStop[]
): [number, number, number, number] {
  if (value <= stops[0].v) {
    const s = stops[0];
    return [s.r, s.g, s.b, s.a];
  }
  const last = stops[stops.length - 1];
  if (value >= last.v) {
    return [last.r, last.g, last.b, last.a];
  }
  for (let i = 0; i < stops.length - 1; i++) {
    const a = stops[i];
    const b = stops[i + 1];
    if (value >= a.v && value <= b.v) {
      const t = (value - a.v) / (b.v - a.v);
      return [
        a.r + (b.r - a.r) * t,
        a.g + (b.g - a.g) * t,
        a.b + (b.b - a.b) * t,
        a.a + (b.a - a.a) * t,
      ];
    }
  }
  return [last.r, last.g, last.b, last.a];
}

export class CorridorHeatmapRenderer {
  readonly width: number;
  readonly height: number;
  readonly coordinates: [[number, number], [number, number], [number, number], [number, number]];

  private readonly heatmap: HeatmapData;
  private readonly activeCount: number;
  private readonly pixelOffsets: Uint32Array;
  private readonly maskAlphas: Float32Array;
  private readonly idx0: Uint16Array;
  private readonly idx1: Uint16Array;
  private readonly idx2: Uint16Array;
  private readonly idx3: Uint16Array;
  private readonly w0: Float32Array;
  private readonly w1: Float32Array;
  private readonly w2: Float32Array;
  private readonly w3: Float32Array;
  private readonly pointValues: Float32Array;
  private imageData: ImageData | null = null;

  constructor(heatmap: HeatmapData, routes: AnalyzedRoute[], targetWidth = 240) {
    this.heatmap = heatmap;
    const [west, south, east, north] = heatmap.bbox;
    this.coordinates = [
      [west, north],
      [east, north],
      [east, south],
      [west, south],
    ];

    const xMin = lngToMercatorX(west);
    const xMax = lngToMercatorX(east);
    const yTop = latToMercatorY(north);
    const yBot = latToMercatorY(south);

    const aspect = (yBot - yTop) / Math.max(1e-6, xMax - xMin);
    this.width = targetWidth;
    this.height = Math.max(96, Math.min(260, Math.round(targetWidth * aspect)));

    const meanLat = (south + north) / 2;
    const cosMeanLat = Math.max(0.2, Math.cos(meanLat * DEG_TO_RAD));

    // Downsample route vertices for fast one-time corridor distance check
    const routeSegments: [number, number, number, number][] = [];
    for (const r of routes) {
      const coords = r.geometry.coordinates;
      const step = Math.max(1, Math.floor(coords.length / 120));
      let prev = coords[0];
      for (let i = step; i < coords.length; i += step) {
        const cur = coords[i];
        routeSegments.push([prev[0], prev[1], cur[0], cur[1]]);
        prev = cur;
      }
      const last = coords[coords.length - 1];
      if (prev !== last) {
        routeSegments.push([prev[0], prev[1], last[0], last[1]]);
      }
    }

    const pts = heatmap.points;
    const nPts = pts.length;
    this.pointValues = new Float32Array(nPts);

    const maxCorridorMi = 48;
    const fadeStartMi = 28;
    const maxCorridorSq = maxCorridorMi * maxCorridorMi;

    const tmpOffsets: number[] = [];
    const tmpAlphas: number[] = [];
    const tmpI0: number[] = [];
    const tmpI1: number[] = [];
    const tmpI2: number[] = [];
    const tmpI3: number[] = [];
    const tmpW0: number[] = [];
    const tmpW1: number[] = [];
    const tmpW2: number[] = [];
    const tmpW3: number[] = [];

    // Precompute Web Mercator pixel grid once per trip
    for (let py = 0; py < this.height; py++) {
      const v = (py + 0.5) / this.height;
      const mercY = yTop + v * (yBot - yTop);
      const lat = mercatorYToLat(mercY);

      for (let px = 0; px < this.width; px++) {
        const u = (px + 0.5) / this.width;
        const lng = west + u * (east - west);

        // Distance to nearest route polyline segment
        let minRouteSq = Infinity;
        for (let s = 0; s < routeSegments.length; s++) {
          const seg = routeSegments[s];
          const dSq = pointToSegmentMilesSq(
            lng,
            lat,
            seg[0],
            seg[1],
            seg[2],
            seg[3],
            cosMeanLat
          );
          if (dSq < minRouteSq) minRouteSq = dSq;
        }
        if (minRouteSq > maxCorridorSq || nPts === 0) continue;

        const distMi = Math.sqrt(minRouteSq);
        const maskAlpha =
          distMi <= fadeStartMi
            ? 1.0
            : Math.max(0, 1 - (distMi - fadeStartMi) / (maxCorridorMi - fadeStartMi));
        if (maskAlpha <= 0.01) continue;

        // Find 4 nearest weather grid points for smooth IDW interpolation
        let d0 = Infinity,
          d1 = Infinity,
          d2 = Infinity,
          d3 = Infinity;
        let i0 = 0,
          i1 = 0,
          i2 = 0,
          i3 = 0;

        for (let j = 0; j < nPts; j++) {
          const dSq = approxMilesSquared(lat, lng, pts[j].lat, pts[j].lng, cosMeanLat);
          if (dSq < d0) {
            d3 = d2; i3 = i2;
            d2 = d1; i2 = i1;
            d1 = d0; i1 = i0;
            d0 = dSq; i0 = j;
          } else if (dSq < d1) {
            d3 = d2; i3 = i2;
            d2 = d1; i2 = i1;
            d1 = dSq; i1 = j;
          } else if (dSq < d2) {
            d3 = d2; i3 = i2;
            d2 = dSq; i2 = j;
          } else if (dSq < d3) {
            d3 = dSq; i3 = j;
          }
        }

        const eps = 4.0; // smooths cell centers cleanly (~2 mi softness)
        const wt0 = 1 / (d0 + eps);
        const wt1 = nPts > 1 ? 1 / (d1 + eps) : 0;
        const wt2 = nPts > 2 ? 1 / (d2 + eps) : 0;
        const wt3 = nPts > 3 ? 1 / (d3 + eps) : 0;
        const wSum = wt0 + wt1 + wt2 + wt3;

        tmpOffsets.push((py * this.width + px) * 4);
        tmpAlphas.push(maskAlpha);
        tmpI0.push(i0);
        tmpI1.push(i1);
        tmpI2.push(i2);
        tmpI3.push(i3);
        tmpW0.push(wt0 / wSum);
        tmpW1.push(wt1 / wSum);
        tmpW2.push(wt2 / wSum);
        tmpW3.push(wt3 / wSum);
      }
    }

    this.activeCount = tmpOffsets.length;
    this.pixelOffsets = Uint32Array.from(tmpOffsets);
    this.maskAlphas = Float32Array.from(tmpAlphas);
    this.idx0 = Uint16Array.from(tmpI0);
    this.idx1 = Uint16Array.from(tmpI1);
    this.idx2 = Uint16Array.from(tmpI2);
    this.idx3 = Uint16Array.from(tmpI3);
    this.w0 = Float32Array.from(tmpW0);
    this.w1 = Float32Array.from(tmpW1);
    this.w2 = Float32Array.from(tmpW2);
    this.w3 = Float32Array.from(tmpW3);
  }

  renderFrame(ctx: CanvasRenderingContext2D, hourFloat: number, metric: HeatmapMetric): void {
    const maxHour = this.heatmap.hours.length - 1;
    const clamped = Math.max(0, Math.min(maxHour, hourFloat));
    const h0 = Math.floor(clamped);
    const h1 = Math.min(maxHour, Math.ceil(clamped));
    const frac = clamped - h0;

    // Blend weather values between floor(t) and ceil(t) across all grid points
    const pts = this.heatmap.points;
    const vals = this.pointValues;
    for (let i = 0; i < pts.length; i++) {
      const series = pts[i][metric];
      const v0 = series[h0] ?? 0;
      const v1 = series[h1] ?? v0;
      vals[i] = v0 + (v1 - v0) * frac;
    }

    if (!this.imageData || this.imageData.width !== this.width || this.imageData.height !== this.height) {
      this.imageData = ctx.createImageData(this.width, this.height);
    }
    const buf = this.imageData.data;
    buf.fill(0);

    const stops = COLOR_STOPS[metric];
    const count = this.activeCount;
    for (let k = 0; k < count; k++) {
      const interpVal =
        vals[this.idx0[k]] * this.w0[k] +
        vals[this.idx1[k]] * this.w1[k] +
        vals[this.idx2[k]] * this.w2[k] +
        vals[this.idx3[k]] * this.w3[k];

      const [r, g, b, a] = sampleColor(interpVal, stops);
      const finalA = Math.round(a * this.maskAlphas[k]);
      if (finalA <= 0) continue;

      const off = this.pixelOffsets[k];
      buf[off] = r;
      buf[off + 1] = g;
      buf[off + 2] = b;
      buf[off + 3] = finalA;
    }

    ctx.putImageData(this.imageData, 0, 0);
  }
}

export interface TruckPosition {
  lng: number;
  lat: number;
  mileMarker: number;
  arrived: boolean;
  nearestCheckpoint: RouteCheckpoint;
}

/** Interpolate truck position along the active route at slider hour `hourOffset` (0 = departure). */
export function interpolateTruckPosition(
  route: AnalyzedRoute,
  hourOffset: number
): TruckPosition | null {
  const cps = route.checkpoints;
  if (!cps.length) return null;

  const targetSec = Math.max(0, hourOffset * 3600);
  const lastCp = cps[cps.length - 1];

  if (targetSec >= route.duration_seconds || cps.length === 1) {
    return {
      lng: lastCp.lng,
      lat: lastCp.lat,
      mileMarker: route.distance_miles,
      arrived: true,
      nearestCheckpoint: lastCp,
    };
  }

  // Locate enclosing checkpoints by elapsed_seconds
  let i = 0;
  while (i < cps.length - 2 && cps[i + 1].elapsed_seconds < targetSec) {
    i++;
  }
  const a = cps[i];
  const b = cps[i + 1];
  const span = Math.max(1, b.elapsed_seconds - a.elapsed_seconds);
  const f = Math.max(0, Math.min(1, (targetSec - a.elapsed_seconds) / span));

  // Walk simplified route polyline by exact cumulative Haversine fraction so the truck hugs roads smoothly
  const coords = route.geometry.coordinates;
  const targetMile = a.mile_marker + (b.mile_marker - a.mile_marker) * f;
  const targetFrac = Math.max(0, Math.min(1, targetMile / (route.distance_miles || 1)));
  let totalGeomMi = 0;
  const edgeMi: number[] = new Array(Math.max(0, coords.length - 1));
  for (let k = 0; k < coords.length - 1; k++) {
    const d = haversineMilesJs(coords[k][1], coords[k][0], coords[k + 1][1], coords[k + 1][0]);
    edgeMi[k] = d;
    totalGeomMi += d;
  }

  let lng = a.lng + (b.lng - a.lng) * f;
  let lat = a.lat + (b.lat - a.lat) * f;
  if (totalGeomMi > 0) {
    const goal = targetFrac * totalGeomMi;
    let acc = 0;
    for (let k = 0; k < edgeMi.length; k++) {
      if (acc + edgeMi[k] >= goal || k === edgeMi.length - 1) {
        const ef = edgeMi[k] > 0 ? Math.max(0, Math.min(1, (goal - acc) / edgeMi[k])) : 0;
        lng = coords[k][0] + (coords[k + 1][0] - coords[k][0]) * ef;
        lat = coords[k][1] + (coords[k + 1][1] - coords[k][1]) * ef;
        break;
      }
      acc += edgeMi[k];
    }
  }

  const nearestCheckpoint = f < 0.5 ? a : b;
  return {
    lng,
    lat,
    mileMarker: Math.round(targetMile * 10) / 10,
    arrived: false,
    nearestCheckpoint,
  };
}

export function haversineMilesJs(lat1: number, lng1: number, lat2: number, lng2: number): number {
  const dLat = (lat2 - lat1) * DEG_TO_RAD;
  const dLng = (lng2 - lng1) * DEG_TO_RAD;
  const s =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(lat1 * DEG_TO_RAD) * Math.cos(lat2 * DEG_TO_RAD) * Math.sin(dLng / 2) ** 2;
  return 2 * EARTH_RADIUS_MI * Math.asin(Math.min(1, Math.sqrt(s)));
}
