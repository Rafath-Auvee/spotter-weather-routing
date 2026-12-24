import type { RiskLevelNum } from "../types/routing";
import { RISK_META } from "../utils/riskColors";

interface RiskBadgeProps {
  level: RiskLevelNum;
  compact?: boolean;
}

export function RiskBadge({ level, compact = false }: RiskBadgeProps) {
  const meta = RISK_META[level];
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border font-medium ${meta.bgClass} ${meta.textClass} ${meta.borderClass} ${
        compact ? "px-2 py-0.5 text-[11px]" : "px-2.5 py-0.5 text-xs"
      }`}
    >
      <span
        className="h-2 w-2 shrink-0 rounded-full"
        style={{ backgroundColor: meta.hex }}
        aria-hidden="true"
      />
      {meta.label}
    </span>
  );
}
