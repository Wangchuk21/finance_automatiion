"use client";

import type { ComponentType } from "react";
import { Boxes, Wallet } from "lucide-react";
import { cn } from "@/lib/utils";

export type DataDomain = "emi" | "sales_stock";

const OPTIONS: Array<{
  value: DataDomain;
  label: string;
  icon: ComponentType<{ className?: string }>;
}> = [
  { value: "emi", label: "EMI Dues", icon: Wallet },
  { value: "sales_stock", label: "Stock/Sales", icon: Boxes },
];

/** Top-level switch that keeps EMI and sales/stock workflows separate. */
export function DomainToggle({
  value,
  onChange,
  compact = false,
}: {
  value: DataDomain;
  onChange: (value: DataDomain) => void;
  compact?: boolean;
}) {
  return (
    <div
      className="inline-flex rounded-full border border-border bg-card p-1"
      role="group"
      aria-label="Workspace"
    >
      {OPTIONS.map((option) => {
        const Icon = option.icon;
        const active = value === option.value;
        return (
          <button
            key={option.value}
            type="button"
            onClick={() => onChange(option.value)}
            aria-pressed={active}
            title={option.label}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-sm transition-colors",
              compact && "gap-1 px-2.5",
              active
                ? "bg-primary text-primary-foreground"
                : "text-text-secondary hover:text-text-primary"
            )}
          >
            <Icon className="h-4 w-4 shrink-0" />
            {!compact && <span>{option.label}</span>}
          </button>
        );
      })}
    </div>
  );
}
