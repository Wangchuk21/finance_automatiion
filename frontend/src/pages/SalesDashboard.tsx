"use client";

import * as React from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  Calendar,
  Download,
  Filter,
  FileText,
  MapPin,
  Package,
  ShoppingCart,
  TrendingUp,
} from "lucide-react";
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
  type SalesMonthlyRegionResponse,
  type SalesSummaryResponse,
} from "@/lib/api";
import { cn, formatNumber } from "@/lib/utils";

const SELECT_CLASS =
  "flex h-9 w-full rounded-button border border-input bg-background px-3 py-1.5 text-sm text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2";

const REGION_COLORS = ["#5FBB49", "#F37B26", "#1F4FD8", "#7C3AED", "#0EA5E9", "#DC2626", "#6B7280"];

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

export function SalesDashboard() {
  const { label: asOfLabel } = useAsOf();
  const [summary, setSummary] = React.useState<SalesSummaryResponse | null>(null);
  const [regionSummary, setRegionSummary] = React.useState<SalesSummaryResponse | null>(null);
  const [itemSummary, setItemSummary] = React.useState<SalesSummaryResponse | null>(null);
  const [monthlyRegion, setMonthlyRegion] = React.useState<SalesMonthlyRegionResponse | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [region, setRegion] = React.useState("");
  const [costCenter, setCostCenter] = React.useState("");
  const [paymentType, setPaymentType] = React.useState("");
  const [chartMetric, setChartMetric] = React.useState<"amount" | "qty">("amount");

  React.useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoading(true);
      setError(null);
      const params = {
        region: region || undefined,
        cost_center: costCenter || undefined,
        payment_type: paymentType || undefined,
      };
      try {
        const [totals, regions, items, monthly] = await Promise.all([
          salesStockReportsApi.salesSummary({ ...params, group_by: "item_sub_group" }),
          salesStockReportsApi.salesSummary({ ...params, group_by: "region" }),
          salesStockReportsApi.salesSummary({ ...params, group_by: "item_code" }),
          salesStockReportsApi.salesMonthlyRegion(params),
        ]);
        if (!cancelled) {
          setSummary(totals);
          setRegionSummary(regions);
          setItemSummary(items);
          setMonthlyRegion(monthly);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load sales dashboard");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [region, costCenter, paymentType]);

  const totals = summary?.totals;
  const regionGroups = React.useMemo(
    () => [...(regionSummary?.groups ?? [])].sort((a, b) => b.amount - a.amount),
    [regionSummary]
  );
  const topItems = React.useMemo(
    () => [...(itemSummary?.groups ?? [])].sort((a, b) => b.amount - a.amount).slice(0, 8),
    [itemSummary]
  );
  const regionChartData = regionGroups.map((group) => ({
    region: group.name,
    amount: group.amount,
    qty: group.qty,
  }));
  const monthlyRows = monthlyRegion?.rows ?? [];
  const monthlyChartData = monthlyRows.map((row) => ({
    month: row.month,
    amount: row.totals.amount,
    qty: row.totals.qty,
  }));
  const regionNames = monthlyRegion?.regions ?? [];
  const monthlyByRegionData = monthlyRows.map((row) => ({
    month: row.month,
    ...Object.fromEntries(
      regionNames.map((name) => [name, row.regions[name]?.amount ?? 0])
    ),
  }));

  const handleExport = () => {
    const lines = ["Month,Region,Sales Amount,Quantity,Rows"];
    for (const row of monthlyRows) {
      for (const name of regionNames) {
        const cell = row.regions[name];
        if (!cell) continue;
        lines.push(
          [row.month, name, cell.amount.toFixed(2), cell.qty, cell.rows]
            .map((value) => `"${String(value).replace(/"/g, '""')}"`)
            .join(",")
        );
      }
      lines.push(
        [row.month, "Total", row.totals.amount.toFixed(2), row.totals.qty, row.totals.rows]
          .map((value) => `"${String(value).replace(/"/g, '""')}"`)
          .join(",")
      );
    }
    downloadCsv(lines.join("\n"), "btl-sales-monthly-by-region.csv");
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-text-primary">Sales Dashboard</h1>
          <p className="mt-1 text-sm text-text-secondary">
            Mobile Handset sales · As of {asOfLabel}
            {summary ? ` · ${formatNumber(totals?.rows ?? 0)} rows` : ""}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge variant="primary">Handset only</Badge>
          <Button variant="outline" size="sm" className="gap-2" onClick={handleExport} disabled={!summary}>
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
              {(regionSummary?.groups ?? []).map((group) => (
                <option key={group.name} value={group.name}>
                  {group.name}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1">
            <span className="text-xs font-medium text-text-secondary">Cost center</span>
            <Input
              value={costCenter}
              onChange={(event) => setCostCenter(event.target.value)}
              placeholder="All cost centers"
            />
          </label>
          <label className="space-y-1">
            <span className="text-xs font-medium text-text-secondary">Payment type</span>
            <Input
              value={paymentType}
              onChange={(event) => setPaymentType(event.target.value)}
              placeholder="All payment types"
            />
          </label>
        </CardContent>
      </Card>

      {error && (
        <Card className="border-critical/50 bg-critical-light/10 p-6">
          <p className="text-sm text-critical">{error}</p>
        </Card>
      )}

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Kpi
          icon={<TrendingUp className="h-4 w-4" />}
          label="Sales amount"
          value={`Nu. ${formatNumber(totals?.amount ?? 0)}`}
        />
        <Kpi icon={<Package className="h-4 w-4" />} label="Quantity" value={formatQty(totals?.qty ?? 0)} />
        <Kpi
          icon={<FileText className="h-4 w-4" />}
          label="References"
          value={formatNumber(totals?.references ?? 0)}
        />
        <Kpi
          icon={<ShoppingCart className="h-4 w-4" />}
          label="Outstanding"
          value={`Nu. ${formatNumber(totals?.outstanding ?? 0)}`}
        />
      </div>

      <Card>
        <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3 pb-2">
          <div>
            <CardTitle className="text-lg flex items-center gap-2">
              <Calendar className="h-4 w-4 text-text-secondary" />
              Monthly sales
            </CardTitle>
            <p className="mt-1 text-xs text-text-secondary">
              How much was sold in each posting month.
            </p>
          </div>
          <div className="inline-flex rounded-button border border-border p-0.5">
            {(["amount", "qty"] as const).map((metric) => (
              <button
                key={metric}
                type="button"
                onClick={() => setChartMetric(metric)}
                className={cn(
                  "rounded-md px-3 py-1 text-xs font-medium capitalize transition-colors",
                  chartMetric === metric
                    ? "bg-primary text-white"
                    : "text-text-secondary hover:bg-neutral-light"
                )}
              >
                {metric === "amount" ? "Amount" : "Quantity"}
              </button>
            ))}
          </div>
        </CardHeader>
        <CardContent>
          <div className="h-[300px]">
            {loading ? (
              <Skeleton />
            ) : monthlyChartData.length === 0 ? (
              <p className="pt-16 text-center text-sm text-text-secondary">
                No sales data for the selected filters.
              </p>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={monthlyChartData} margin={{ top: 8, right: 16, left: 8, bottom: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E5E7EB" vertical={false} />
                  <XAxis dataKey="month" tick={{ fill: "#6B7280", fontSize: 11 }} interval={0} />
                  <YAxis
                    tick={{ fill: "#6B7280", fontSize: 11 }}
                    tickFormatter={(value) =>
                      value >= 1e6 ? `${(value / 1e6).toFixed(1)}M` : `${Math.round(value / 1e3)}K`
                    }
                  />
                  <Tooltip
                    formatter={(value) =>
                      chartMetric === "amount"
                        ? `Nu. ${formatNumber(Number(value))}`
                        : formatQty(Number(value))
                    }
                  />
                  <Bar
                    dataKey={chartMetric}
                    fill="#5FBB49"
                    maxBarSize={64}
                    radius={[4, 4, 0, 0]}
                  />
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
          <div className="mt-4 overflow-x-auto rounded-lg border border-border">
            <Table className="text-sm [&_td]:px-3 [&_th]:px-3">
              <TableHeader>
                <TableRow>
                  <TableHead>Month</TableHead>
                  <TableHead className="text-right">Sales amount</TableHead>
                  <TableHead className="text-right">Quantity</TableHead>
                  <TableHead className="text-right">Rows</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {monthlyRows.map((row) => (
                  <TableRow key={row.month}>
                    <TableCell className="font-medium">{row.month}</TableCell>
                    <TableCell className="text-right tabular-nums">
                      Nu. {formatNumber(row.totals.amount)}
                    </TableCell>
                    <TableCell className="text-right tabular-nums">{formatQty(row.totals.qty)}</TableCell>
                    <TableCell className="text-right tabular-nums">{formatNumber(row.totals.rows)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
              <TableFooter>
                <TableRow>
                  <TableCell>Total</TableCell>
                  <TableCell className="text-right tabular-nums">
                    Nu. {formatNumber(monthlyRegion?.totals.amount ?? 0)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {formatQty(monthlyRegion?.totals.qty ?? 0)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {formatNumber(monthlyRegion?.totals.rows ?? 0)}
                  </TableCell>
                </TableRow>
              </TableFooter>
            </Table>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-lg flex items-center gap-2">
            <MapPin className="h-4 w-4 text-text-secondary" />
            Sales by region
          </CardTitle>
          <p className="mt-1 text-xs text-text-secondary">EMI-derived regions from sales cost centers.</p>
        </CardHeader>
        <CardContent>
          <div className="h-[300px]">
            {loading ? (
              <Skeleton />
            ) : regionChartData.length === 0 ? (
              <p className="pt-16 text-center text-sm text-text-secondary">No region data.</p>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={regionChartData} margin={{ top: 8, right: 16, left: 8, bottom: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E5E7EB" vertical={false} />
                  <XAxis dataKey="region" tick={{ fill: "#6B7280", fontSize: 11 }} interval={0} />
                  <YAxis
                    tick={{ fill: "#6B7280", fontSize: 11 }}
                    tickFormatter={(value) =>
                      value >= 1e6 ? `${(value / 1e6).toFixed(1)}M` : `${Math.round(value / 1e3)}K`
                    }
                  />
                  <Tooltip formatter={(value) => `Nu. ${formatNumber(Number(value))}`} />
                  <Legend wrapperStyle={{ fontSize: "12px" }} />
                  <Bar dataKey="amount" fill="#F37B26" maxBarSize={64} radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-lg flex items-center gap-2">
            <MapPin className="h-4 w-4 text-text-secondary" />
            Monthly sales by region
          </CardTitle>
          <p className="mt-1 text-xs text-text-secondary">
            Stacked sales amount for each month, split by EMI region.
          </p>
        </CardHeader>
        <CardContent>
          <div className="h-[320px]">
            {loading ? (
              <Skeleton />
            ) : monthlyByRegionData.length === 0 ? (
              <p className="pt-16 text-center text-sm text-text-secondary">
                No monthly region data for the selected filters.
              </p>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={monthlyByRegionData} margin={{ top: 8, right: 16, left: 8, bottom: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E5E7EB" vertical={false} />
                  <XAxis dataKey="month" tick={{ fill: "#6B7280", fontSize: 11 }} interval={0} />
                  <YAxis
                    tick={{ fill: "#6B7280", fontSize: 11 }}
                    tickFormatter={(value) =>
                      value >= 1e6 ? `${(value / 1e6).toFixed(1)}M` : `${Math.round(value / 1e3)}K`
                    }
                  />
                  <Tooltip formatter={(value, name) => [`Nu. ${formatNumber(Number(value))}`, String(name)]} />
                  <Legend wrapperStyle={{ fontSize: "12px" }} />
                  {regionNames.map((name, index) => (
                    <Bar
                      key={name}
                      dataKey={name}
                      stackId="region"
                      fill={REGION_COLORS[index % REGION_COLORS.length]}
                      maxBarSize={72}
                    />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
          <div className="mt-4 overflow-x-auto rounded-lg border border-border">
            <Table className="text-sm [&_td]:px-3 [&_th]:px-3">
              <TableHeader>
                <TableRow>
                  <TableHead className="min-w-[100px]">Month</TableHead>
                  {regionNames.map((name) => (
                    <TableHead key={name} className="min-w-[130px] text-right">
                      {name}
                    </TableHead>
                  ))}
                  <TableHead className="min-w-[130px] text-right">Total</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {monthlyRows.map((row) => (
                  <TableRow key={row.month}>
                    <TableCell className="font-medium">{row.month}</TableCell>
                    {regionNames.map((name) => (
                      <TableCell key={name} className="text-right tabular-nums">
                        {row.regions[name] ? `Nu. ${formatNumber(row.regions[name].amount)}` : "—"}
                      </TableCell>
                    ))}
                    <TableCell className="text-right font-medium tabular-nums">
                      Nu. {formatNumber(row.totals.amount)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
              <TableFooter>
                <TableRow>
                  <TableCell>Total</TableCell>
                  {regionNames.map((name) => (
                    <TableCell key={name} className="text-right tabular-nums">
                      Nu. {formatNumber(monthlyRegion?.region_totals[name]?.amount ?? 0)}
                    </TableCell>
                  ))}
                  <TableCell className="text-right tabular-nums">
                    Nu. {formatNumber(monthlyRegion?.totals.amount ?? 0)}
                  </TableCell>
                </TableRow>
              </TableFooter>
            </Table>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-lg">Top handsets by sales amount</CardTitle>
          <p className="mt-1 text-xs text-text-secondary">Top 8 item codes after filters.</p>
        </CardHeader>
        <CardContent className="p-0">
          {loading ? (
            <Skeleton />
          ) : (
            <div className="overflow-x-auto">
              <Table className="text-sm [&_td]:px-3 [&_th]:px-3">
                <TableHeader>
                  <TableRow>
                    <TableHead>Item</TableHead>
                    <TableHead className="text-right">Qty</TableHead>
                    <TableHead className="text-right">Amount</TableHead>
                    <TableHead className="text-right">Rows</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {topItems.map((group) => (
                    <TableRow key={group.name}>
                      <TableCell className="font-medium">{group.name}</TableCell>
                      <TableCell className="text-right tabular-nums">{formatQty(group.qty)}</TableCell>
                      <TableCell className="text-right tabular-nums">
                        Nu. {formatNumber(group.amount)}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">{formatNumber(group.rows)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
                <TableFooter>
                  <TableRow>
                    <TableCell>All handsets</TableCell>
                    <TableCell className="text-right tabular-nums">{formatQty(totals?.qty ?? 0)}</TableCell>
                    <TableCell className="text-right tabular-nums">
                      Nu. {formatNumber(totals?.amount ?? 0)}
                    </TableCell>
                    <TableCell className="text-right tabular-nums">{formatNumber(totals?.rows ?? 0)}</TableCell>
                  </TableRow>
                </TableFooter>
              </Table>
              {topItems.length === 0 && (
                <p className="p-8 text-center text-sm text-text-secondary">
                  No sales data for the selected filters.
                </p>
              )}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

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
