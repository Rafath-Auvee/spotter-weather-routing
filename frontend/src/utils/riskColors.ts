import type { RiskLevelNum } from "../types/routing";

export const RISK_META: Record<
  RiskLevelNum,
  {
    label: string;
    hex: string;
    bgClass: string;
    textClass: string;
    borderClass: string;
    rgb: [number, number, number];
  }
> = {
  0: {
    label: "Low",
    hex: "#10B981",
    bgClass: "bg-emerald-500/15",
    textClass: "text-emerald-300",
    borderClass: "border-emerald-500/40",
    rgb: [16, 185, 129],
  },
  1: {
    label: "Moderate",
    hex: "#F59E0B",
    bgClass: "bg-amber-500/15",
    textClass: "text-amber-300",
    borderClass: "border-amber-500/40",
    rgb: [245, 158, 11],
  },
  2: {
    label: "High",
    hex: "#F97316",
    bgClass: "bg-orange-500/20",
    textClass: "text-orange-300",
    borderClass: "border-orange-500/45",
    rgb: [249, 115, 22],
  },
  3: {
    label: "Severe",
    hex: "#EF4444",
    bgClass: "bg-red-500/20",
    textClass: "text-red-300",
    borderClass: "border-red-500/50",
    rgb: [239, 68, 68],
  },
  4: {
    label: "No Travel",
    hex: "#A855F7",
    bgClass: "bg-purple-500/25",
    textClass: "text-purple-200",
    borderClass: "border-purple-400/70",
    rgb: [168, 85, 247],
  },
};

export const RISK_LEVELS: RiskLevelNum[] = [0, 1, 2, 3, 4];
