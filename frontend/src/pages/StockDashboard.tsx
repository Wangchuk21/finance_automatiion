"use client";

import * as React from "react";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer,
} from "recharts";
import { Download, Filter, Package, Layers, Tag, MapPin } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableFooter,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useAsOf } from "@/context/AsOfContext";
import {
  salesStockReportsApi,
  type StockRegionalBrandResponse,
} from "@/lib/api";
import { cn, formatNumber } from "@/lib/utils";

const SELECT_CLASS =
  "flex h-9 w-full rounded-button border border-input bg-background px-3 py-1.5 text-sm text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2";

function formatQty(value: number): string {
  return new Intl.NumberFormat("en-IN", { maximumFractionDigits: 3 }).format(value);
}

function downloadCsv(content: string, filename: string) {
  const blob = new Blob(["\uFEFF" + content], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function StockDashboard() {
  const { label: asOfLabel } = useAsOf();
  const [data, setData] = React.useState<StockRegionalBrandResponse | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [region, setRegion] = React.useState("");
  const [brand, setBrand] = React.useState("");
  const [materialGroup, setMaterialGroup] = React.useState("");
  const [allSnapshots, setAllSnapshots] = React.useState(false);
  const [chartMetric, setChartMetric] = React.useState<"qty" | "value">("qty");

  React.useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoading(true);
      setError(null);
      try {
        const result = await salesStockReportsApi.stockRegionalBrand({
          region: region || undefined,
          brand: brand || undefined,
          material_group: materialGroup || undefined,
          all_snapshots: allSnapshots || undefined,
        });
        if (!cancelled) setData(result);
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load stock dashboard");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [region, brand, materialGroup, allSnapshots]);

  const brands = data?.brands ?? [];
  const chartField = chartMetric === "qty" ? "balance_qty" : "balance_value";
  const topBrands = React.useMemo(() => {
    return [...brands]
      .sort(
        (a, b) =>
          (data?.brand_totals[b]?.[chartField] ?? 0) -
          (data?.brand_totals[a]?.[chartField] ?? 0)
      )
      .slice(0, 6);
  }, [brands, data, chartField]);

  const chartData = React.useMemo(() => {
    return (data?.rows ?? []).map((row) => ({
      region: row.region,
      ...Object.fromEntries(
        topBrands.map((name) => [name, row.brands[name]?.[chartField] ?? 0])
      ),
    }));
  }, [data, topBrands, chartField]);

  const handleExport = () => {
    if (!data) return;
    const lines = ["Region,Brand,Balance Qty,Balance Value,Rows"];
    for (const row of data.rows) {
      for (const [brandName, cell] of Object.entries(row.brands)) {
        lines.push(
          [
            row.region,
            brandName,
            cell.balance_qty,
            cell.balance_value.toFixed(2),
            cell.rows,
          ]
            .map((value) => `"${String(value).replace(/"/g, '""')}"`)
            .join(",")
        );
      }
    }
    downloadCsv(lines.join("\n"), "btl-regional-stock-by-brand.csv");
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-text-primary">Stock Dashboard</h1>
          <p className="mt-1 text-sm text-text-secondary">
            Regional Stock by Brand · As of {asOfLabel}
            {data?.as_of ? ` · Snapshot ${data.as_of}` : ""}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge variant="primary">EMI regions</Badge>
          <Button variant="outline" size="sm" className="gap-2" onClick={handleExport} disabled={!data}>
            <Download className="h-4 w-4" />
            Download CSV
          </Button>
        </div>
      </div>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center gap-2 text-base">
            <Filter className="h-4 w-4 text-text-secondary" />
            Filters
          </CardTitle>
        </CardHeader>
        <CardContent className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="space-y-1">
            <span className="text-xs font-medium text-text-secondary">Region</span>
            <select
              value={region}
              onChange={(event) => setRegion(event.target.value)}
              className={SELECT_CLASS}
            >
              <option value="">All regions</option>
              {(data?.regions ?? []).map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1">
            <span className="text-xs font-medium text-text-secondary">Brand</span>
            <select
              value={brand}
              onChange={(event) => setBrand(event.target.value)}
              className={SELECT_CLASS}
            >
              <option value="">All brands</option>
              {brands.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1">
            <span className="text-xs font-medium text-text-secondary">Material group</span>
            <Input
              value={materialGroup}
              onChange={(event) => setMaterialGroup(event.target.value)}
              placeholder="All material groups"
            />
          </label>
          <label className="flex items-end gap-2 pb-2 text-sm text-text-secondary">
            <input
              type="checkbox"
              checked={allSnapshots}
              onChange={(event) => setAllSnapshots(event.target.checked)}
              className="h-4 w-4 rounded border-input"
            />
            Include all snapshots
          </label>
        </CardContent>
      </Card>

      {error && (
        <Card className="border-critical/50 bg-critical-light/10 p-6">
          <p className="text-sm text-critical">{error}</p>
        </Card>
      )}

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Kpi icon={<Package className="h-4 w-4" />} label="Stock value" value={`Nu. ${formatNumber(data?.totals.balance_value ?? 0)}`} />
        <Kpi icon={<Layers className="h-4 w-4" />} label="Balance qty" value={formatQty(data?.totals.balance_qty ?? 0)} />
        <Kpi icon={<Tag className="h-4 w-4" />} label="Brands" value={formatNumber(brands.length)} />
        <Kpi icon={<MapPin className="h-4 w-4" />} label="Regions" value={formatNumber(data?.regions.length ?? 0)} />
      </div>

      <Card>
        <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3 pb-2">
          <div>
            <CardTitle className="text-lg">
              Stock {chartMetric === "qty" ? "quantity" : "value"} by region and brand
            </CardTitle>
            <p className="mt-1 text-xs text-text-secondary">
              Top {topBrands.length} brands by balance {chartMetric === "qty" ? "quantity" : "value"}.
              Unmapped brands are grouped as Unspecified.
            </p>
          </div>
          <div className="inline-flex rounded-button border border-border p-0.5">
            {(["qty", "value"] as const).map((metric) => (
              <button
                key={metric}
                type="button"
                onClick={() => setChartMetric(metric)}
                className={cn(
                  "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                  chartMetric === metric
                    ? "bg-primary text-white"
                    : "text-text-secondary hover:bg-neutral-light"
                )}
              >
                {metric === "qty" ? "Quantity" : "Value"}
              </button>
            ))}
          </div>
        </CardHeader>
        <CardContent>
          <div className="h-[380px]">
            {loading ? (
              <Skeleton />
            ) : chartData.length === 0 ? (
              <p className="pt-16 text-center text-sm text-text-secondary">No stock data for the selected filters.</p>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData} margin={{ top: 8, right: 16, left: 8, bottom: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E5E7EB" vertical={false} />
                  <XAxis dataKey="region" tick={{ fill: "#6B7280", fontSize: 11 }} interval={0} />
                  <YAxis
                    tick={{ fill: "#6B7280", fontSize: 11 }}
                    tickFormatter={(value) =>
                      value >= 1e6 ? `${(value / 1e6).toFixed(1)}M` : `${Math.round(value / 1e3)}K`
                    }
                  />
                  <Tooltip
                    formatter={(value, name) => [
                      chartMetric === "qty"
                        ? formatQty(Number(value))
                        : `Nu. ${formatNumber(Number(value))}`,
                      String(name),
                    ]}
                  />
                  <Legend wrapperStyle={{ fontSize: "12px" }} />
                  {topBrands.map((name, index) => (
                    <Bar
                      key={name}
                      dataKey={name}
                      stackId="brand"
                      fill={BRAND_COLORS[index % BRAND_COLORS.length]}
                      maxBarSize={64}
                    />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-lg">Stock Balance by Brand</CardTitle>
          <p className="mt-1 text-xs text-text-secondary">
            Cell value is stock balance value; quantity is shown underneath.
          </p>
        </CardHeader>
        <CardContent className="p-0">
          {loading ? (
            <Skeleton />
          ) : (
            <div className="overflow-x-auto">
              <Table className="text-sm [&_td]:px-3 [&_th]:px-3">
                <TableHeader>
                  <TableRow>
                    <TableHead className="min-w-[180px]">Region</TableHead>
                    {brands.map((name) => (
                      <TableHead key={name} className="min-w-[130px] text-right">
                        {name}
                      </TableHead>
                    ))}
                    <TableHead className="min-w-[150px] text-right">Total</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {(data?.rows ?? []).map((row) => (
                    <TableRow key={row.region}>
                      <TableCell className="font-medium">{row.region}</TableCell>
                      {brands.map((name) => {
                        const cell = row.brands[name];
                        return (
                          <TableCell key={name} className="text-right tabular-nums">
                            <div>{cell ? `Nu. ${formatNumber(cell.balance_value)}` : "—"}</div>
                            {cell && (
                              <div className="text-xs text-text-secondary">
                                {formatQty(cell.balance_qty)} qty
                              </div>
                            )}
                          </TableCell>
                        );
                      })}
                      <TableCell className="text-right font-medium tabular-nums">
                        <div>Nu. {formatNumber(row.totals.balance_value)}</div>
                        <div className="text-xs text-text-secondary">
                          {formatQty(row.totals.balance_qty)} qty
                        </div>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
                <TableFooter>
                  <TableRow>
                    <TableCell>Total</TableCell>
                    {brands.map((name) => (
                      <TableCell key={name} className="text-right tabular-nums">
                        <div>Nu. {formatNumber(data?.brand_totals[name]?.balance_value ?? 0)}</div>
                        <div className="text-xs text-text-secondary">
                          {formatQty(data?.brand_totals[name]?.balance_qty ?? 0)} qty
                        </div>
                      </TableCell>
                    ))}
                    <TableCell className="text-right tabular-nums">
                      <div>Nu. {formatNumber(data?.totals.balance_value ?? 0)}</div>
                      <div className="text-xs text-text-secondary">
                        {formatQty(data?.totals.balance_qty ?? 0)} qty
                      </div>
                    </TableCell>
                  </TableRow>
                </TableFooter>
              </Table>
              {!data?.rows.length && (
                <p className="p-8 text-center text-sm text-text-secondary">
                  No stock data for the selected filters.
                </p>
              )}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

const BRAND_COLORS = [
  "#5FBB49",
  "#F37B26",
  "#1F4FD8",
  "#7C3AED",
  "#0EA5E9",
  "#DC2626",
  "#6B7280",
];

function Kpi({
  icon,
  label,
  value,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
}) {
  return (
    <Card>
      <CardContent className="flex items-center gap-3 p-4">
        <span className="rounded-lg bg-primary/10 p-2 text-primary">{icon}</span>
        <div className="min-w-0">
          <p className="truncate text-xs text-text-secondary">{label}</p>
          <p className="truncate text-lg font-semibold text-text-primary">{value}</p>
        </div>
      </CardContent>
    </Card>
  );
}

function Skeleton() {
  return (
    <div className="space-y-2 p-6">
      {[1, 2, 3, 4, 5].map((index) => (
        <div key={index} className="h-10 rounded bg-neutral-light/70" />
      ))}
    </div>
  );
}
