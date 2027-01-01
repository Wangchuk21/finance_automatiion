"use client";

import * as React from "react";
import { BarChart2, Boxes, CalendarClock, Check, ChevronLeft, ChevronRight, Download, FileText, MapPin, Pencil, Search, Table as TableIcon, TrendingUp, X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  contractsApi,
  reportsApi,
  salesStockReportsApi,
  type ContractFacets,
  type ReportByBrandItem,
  type ReportByRegionItem,
  type ReportDueItem,
  type ReportOverdueItem,
  type ReportFormat,
  type SalesDetailItem,
  type SalesDetailResponse,
  type SalesGranularity,
  type SalesGroupBy,
  type SalesReportParams,
  type SalesSummaryGroup,
  type SalesSummaryResponse,
  type SalesTrendItem,
  type SalesTrendResponse,
  type StockByItemItem,
  type StockByItemResponse,
  type StockGroupBy,
  type StockItem,
  type StockListResponse,
  type StockMovementResponse,
  type StockReportParams,
  type StockVariance,
} from "@/lib/api";
import { useAsOf } from "@/context/AsOfContext";
import { useAuth } from "@/context/AuthContext";
import { useDomain } from "@/context/DomainContext";
import { cn, formatDate, formatMonthYear, formatNumber, getStatusBadgeVariant } from "@/lib/utils";

type TabKey = "overdue" | "by-region" | "by-brand" | "dues" | "sales" | "stock";
type SalesTabKey = "summary" | "detail" | "trend";
type StockTabKey = "on_hand" | "movement" | "by_item";

type TabDef = { key: TabKey; label: string; icon: React.ComponentType<{ className?: string }> };

const EMI_TABS: TabDef[] = [
  { key: "overdue", label: "Overdue", icon: CalendarClock },
  { key: "by-region", label: "By Region & Cost Center", icon: MapPin },
  { key: "by-brand", label: "By Brand", icon: TableIcon },
  { key: "dues", label: "Dues by Installment", icon: TableIcon },
];

const SALES_STOCK_TABS: TabDef[] = [
  { key: "sales", label: "Sales", icon: TrendingUp },
  { key: "stock", label: "Stock", icon: Boxes },
];

const TABS_BY_DOMAIN: Record<"emi" | "sales_stock", TabDef[]> = {
  emi: EMI_TABS,
  sales_stock: SALES_STOCK_TABS,
};

const SALES_TABS: Array<{ key: SalesTabKey; label: string }> = [
  { key: "summary", label: "Summary" },
  { key: "detail", label: "Detail" },
  { key: "trend", label: "Trend" },
];

const STOCK_TABS: Array<{ key: StockTabKey; label: string }> = [
  { key: "on_hand", label: "On Hand" },
  { key: "movement", label: "Movement" },
  { key: "by_item", label: "By Item" },
];

const SALES_GROUP_OPTIONS: Array<{ value: SalesGroupBy; label: string }> = [
  { value: "brand", label: "Brand" },
  { value: "region", label: "Region" },
  { value: "item_group", label: "Item Group" },
  { value: "item_sub_group", label: "Item Sub Group" },
  { value: "item_code", label: "Item Code" },
  { value: "cost_center", label: "Cost Center" },
  { value: "warehouse", label: "Warehouse" },
  { value: "payment_type", label: "Payment Type" },
  { value: "credit_sale", label: "Credit Sale" },
  { value: "reference", label: "Reference" },
];

const STOCK_GROUP_OPTIONS: Array<{ value: StockGroupBy; label: string }> = [
  { value: "item", label: "Item" },
  { value: "brand", label: "Brand" },
  { value: "region", label: "Region" },
  { value: "material_group", label: "Material Group" },
];

const PAGE_SIZE = 100;
const EXPORT_LIMIT = 10000;

function formatQty(value: number): string {
  return new Intl.NumberFormat("en-IN", { maximumFractionDigits: 3 }).format(value);
}

const SELECT_CLASS =
  "flex h-9 w-full rounded-button border border-input bg-background px-3 py-1.5 text-sm text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2";

function csvCell(value: unknown): string {
  return `"${String(value ?? "").replace(/"/g, '""')}"`;
}

type RowEditHandler = (
  kind: "sales" | "stock",
  id: number,
  field: string,
  value: unknown
) => Promise<void>;

function EditableValue({
  value,
  display,
  field,
  rowId,
  kind,
  canEdit,
  onSave,
  inputType = "text",
  options,
  className,
}: {
  value: string | number | boolean | null | undefined;
  display: React.ReactNode;
  field: string;
  rowId: number | undefined;
  kind: "sales" | "stock";
  canEdit: boolean;
  onSave: RowEditHandler;
  inputType?: string;
  options?: string[];
  className?: string;
}) {
  const [editing, setEditing] = React.useState(false);
  const [draft, setDraft] = React.useState(value == null ? "" : String(value));
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!editing) setDraft(value == null ? "" : String(value));
  }, [value, editing]);

  if (!canEdit || rowId == null) {
    return <span className={className}>{display}</span>;
  }

  const cancel = () => {
    setDraft(value == null ? "" : String(value));
    setError(null);
    setEditing(false);
  };

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const next = options ? draft : inputType === "number" ? (draft === "" ? null : Number(draft)) : draft === "" ? null : draft;
      await onSave(kind, rowId, field, next);
      setEditing(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save");
    } finally {
      setSaving(false);
    }
  };

  if (!editing) {
    return (
      <span
        role="button"
        tabIndex={0}
        title="Click to edit"
        onClick={() => setEditing(true)}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") setEditing(true);
        }}
        className={cn(
          "group inline-flex cursor-pointer items-center rounded px-1 -mx-1 hover:bg-primary/10 hover:text-primary",
          className
        )}
      >
        {display}
        <Pencil className="ml-1 h-3 w-3 shrink-0 opacity-0 transition-opacity group-hover:opacity-100" />
      </span>
    );
  }

  return (
    <span className="inline-flex min-w-[140px] flex-col gap-1">
      <span className="flex items-center gap-1">
        {options ? (
          <select
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            autoFocus
            className={cn(SELECT_CLASS, "h-7 w-28 px-2 text-xs")}
          >
            {options.map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
        ) : (
          <Input
            type={inputType}
            step={inputType === "number" ? "any" : undefined}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            autoFocus
            className="h-7 w-32 px-2 text-xs"
          />
        )}
        <Button variant="ghost" size="icon" className="h-7 w-7" disabled={saving} onClick={save} title="Save">
          <Check className="h-3.5 w-3.5" />
        </Button>
        <Button variant="ghost" size="icon" className="h-7 w-7" disabled={saving} onClick={cancel} title="Cancel">
          <X className="h-3.5 w-3.5" />
        </Button>
      </span>
      {error && <span className="text-[10px] text-critical">{error}</span>}
    </span>
  );
}

export function ReportsPage() {
  const { asOf, label: asOfLabel } = useAsOf();
  const { domain } = useDomain();
  const { user } = useAuth();
  const canEditRows = user?.role === "admin";
  const [refreshKey, setRefreshKey] = React.useState(0);
  const [editError, setEditError] = React.useState<string | null>(null);
  const [tab, setTab] = React.useState<TabKey>(() =>
    domain === "emi" ? "overdue" : "sales"
  );
  const [facets, setFacets] = React.useState<ContractFacets | null>(null);
  const [region, setRegion] = React.useState("");
  const [costCenter, setCostCenter] = React.useState("");
  const [channel, setChannel] = React.useState("");
  const [brand, setBrand] = React.useState("");
  const [state, setState] = React.useState("");
  const [fromMonth, setFromMonth] = React.useState("");
  const [toMonth, setToMonth] = React.useState("");
  const [overdueSearch, setOverdueSearch] = React.useState("");
  const [duesSearch, setDuesSearch] = React.useState("");

  const [loading, setLoading] = React.useState(true);
  const [overdueItems, setOverdueItems] = React.useState<ReportOverdueItem[]>([]);
  const [overdueSum, setOverdueSum] = React.useState(0);
  const [regionItems, setRegionItems] = React.useState<ReportByRegionItem[]>([]);
  const [brandItems, setBrandItems] = React.useState<ReportByBrandItem[]>([]);
  const [duesItems, setDuesItems] = React.useState<ReportDueItem[]>([]);
  const [duesDue, setDuesDue] = React.useState(0);
  const [duesBalance, setDuesBalance] = React.useState(0);
  const [error, setError] = React.useState<string | null>(null);

  // Sales reports
  const [salesTab, setSalesTab] = React.useState<SalesTabKey>("summary");
  const [salesGroupBy, setSalesGroupBy] = React.useState<SalesGroupBy>("item_sub_group");
  const [salesFrom, setSalesFrom] = React.useState("");
  const [salesTo, setSalesTo] = React.useState("");
  const [salesItemCode, setSalesItemCode] = React.useState("");
  const [salesItemGroup, setSalesItemGroup] = React.useState("");
  const [salesCostCenter, setSalesCostCenter] = React.useState("");
  const [salesWarehouse, setSalesWarehouse] = React.useState("");
  const [salesPaymentType, setSalesPaymentType] = React.useState("");
  const [salesReference, setSalesReference] = React.useState("");
  const [salesCustomer, setSalesCustomer] = React.useState("");
  const [salesCreditSale, setSalesCreditSale] = React.useState<"" | "true" | "false">("");
  const [salesBrand, setSalesBrand] = React.useState("");
  const [salesRegion, setSalesRegion] = React.useState("");
  const [salesGranularity, setSalesGranularity] = React.useState<SalesGranularity>("month");
  const [salesPage, setSalesPage] = React.useState(0);
  const [salesSummary, setSalesSummary] = React.useState<SalesSummaryResponse | null>(null);
  const [salesDetail, setSalesDetail] = React.useState<SalesDetailResponse | null>(null);
  const [salesTrend, setSalesTrend] = React.useState<SalesTrendResponse | null>(null);

  // Stock reports
  const [stockTab, setStockTab] = React.useState<StockTabKey>("on_hand");
  const [stockFrom, setStockFrom] = React.useState("");
  const [stockTo, setStockTo] = React.useState("");
  const [stockMaterialCode, setStockMaterialCode] = React.useState("");
  const [stockMaterialGroup, setStockMaterialGroup] = React.useState("");
  const [stockWarehouse, setStockWarehouse] = React.useState("");
  const [stockBrand, setStockBrand] = React.useState("");
  const [stockRegion, setStockRegion] = React.useState("");
  const [stockGroupBy, setStockGroupBy] = React.useState<StockGroupBy>("item");
  const [stockAllSnapshots, setStockAllSnapshots] = React.useState(false);
  const [stockPage, setStockPage] = React.useState(0);
  const [stockOnHand, setStockOnHand] = React.useState<StockListResponse | null>(null);
  const [stockMovement, setStockMovement] = React.useState<StockMovementResponse | null>(null);
  const [stockByItem, setStockByItem] = React.useState<StockByItemResponse | null>(null);
  const [exporting, setExporting] = React.useState(false);

  React.useEffect(() => {
    contractsApi.facets().then(setFacets).catch(() => {});
  }, []);

  const filters = React.useMemo(
    () => ({
      region: region || undefined,
      cost_center: costCenter || undefined,
      channel: channel || undefined,
      brand: brand || undefined,
      state: state || undefined,
      from_month: tab === "dues" && fromMonth ? fromMonth : undefined,
      to_month: tab === "dues" && toMonth ? toMonth : undefined,
    }),
    [region, costCenter, channel, brand, state, fromMonth, toMonth, tab]
  );

  const salesParams = React.useMemo<SalesReportParams>(
    () => ({
      as_of: asOf ?? undefined,
      from_date: salesFrom || undefined,
      to_date: salesTo || undefined,
      item_code: salesItemCode || undefined,
      item_group: salesItemGroup || undefined,
      cost_center: salesCostCenter || undefined,
      warehouse: salesWarehouse || undefined,
      payment_type: salesPaymentType || undefined,
      credit_sale: salesCreditSale ? salesCreditSale === "true" : undefined,
      reference: salesReference || undefined,
      customer: salesCustomer || undefined,
      brand: salesBrand || undefined,
      region: salesRegion || undefined,
      group_by: salesGroupBy,
      granularity: salesTab === "trend" ? salesGranularity : undefined,
      skip: salesTab === "detail" ? salesPage * PAGE_SIZE : undefined,
      limit: salesTab === "detail" ? PAGE_SIZE : undefined,
    }),
    [asOf, salesFrom, salesTo, salesItemCode, salesItemGroup, salesCostCenter, salesWarehouse,
      salesPaymentType, salesCreditSale, salesReference, salesCustomer, salesBrand, salesRegion,
      salesGroupBy, salesGranularity, salesTab, salesPage]
  );

  const stockParams = React.useMemo<StockReportParams>(
    () => ({
      as_of: asOf ?? undefined,
      from_date: stockFrom || undefined,
      to_date: stockTo || undefined,
      material_code: stockMaterialCode || undefined,
      material_group: stockMaterialGroup || undefined,
      warehouse: stockWarehouse || undefined,
      brand: stockBrand || undefined,
      region: stockRegion || undefined,
      group_by: stockGroupBy,
      all_snapshots: stockAllSnapshots,
      skip: stockTab === "by_item" ? undefined : stockPage * PAGE_SIZE,
      limit: stockTab === "by_item" ? undefined : PAGE_SIZE,
    }),
    [asOf, stockFrom, stockTo, stockMaterialCode, stockMaterialGroup, stockWarehouse,
      stockBrand, stockRegion, stockGroupBy, stockAllSnapshots, stockTab, stockPage]
  );

  React.useEffect(() => {
    setSalesPage(0);
  }, [salesTab, salesGroupBy, salesFrom, salesTo, salesItemCode, salesItemGroup,
    salesCostCenter, salesWarehouse, salesPaymentType, salesCreditSale, salesReference,
    salesCustomer, salesBrand, salesRegion, salesGranularity, asOf]);

  React.useEffect(() => {
    setStockPage(0);
  }, [stockTab, stockFrom, stockTo, stockMaterialCode, stockMaterialGroup, stockWarehouse,
    stockBrand, stockRegion, stockGroupBy, stockAllSnapshots, asOf]);

  React.useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoading(true);
      setError(null);
      try {
        if (tab === "overdue") {
          const res = await reportsApi.overdue({ ...filters, limit: 10000 });
          if (!cancelled) {
            setOverdueItems(res.items);
            setOverdueSum(res.total_overdue);
          }
        } else if (tab === "by-region") {
          const res = await reportsApi.byRegion(filters);
          if (!cancelled) setRegionItems(res.items);
        } else if (tab === "by-brand") {
          const res = await reportsApi.byBrand(filters);
          if (!cancelled) setBrandItems(res.items);
        } else if (tab === "dues") {
          const res = await reportsApi.dues({ ...filters, limit: 10000 });
          if (!cancelled) {
            setDuesItems(res.items);
            setDuesDue(res.total_due);
            setDuesBalance(res.total_balance);
          }
        } else if (tab === "sales") {
          if (salesTab === "summary") {
            const res = await salesStockReportsApi.salesSummary(salesParams);
            if (!cancelled) setSalesSummary(res);
          } else if (salesTab === "detail") {
            const res = await salesStockReportsApi.salesDetail(salesParams);
            if (!cancelled) setSalesDetail(res);
          } else {
            const res = await salesStockReportsApi.salesTrend(salesParams);
            if (!cancelled) setSalesTrend(res);
          }
        } else if (tab === "stock") {
          if (stockTab === "on_hand") {
            const res = await salesStockReportsApi.stockOnHand(stockParams);
            if (!cancelled) setStockOnHand(res);
          } else if (stockTab === "movement") {
            const res = await salesStockReportsApi.stockMovement(stockParams);
            if (!cancelled) setStockMovement(res);
          } else {
            const res = await salesStockReportsApi.stockByItem(stockParams);
            if (!cancelled) setStockByItem(res);
          }
        }
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to load report");
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load();
    return () => {
      cancelled = true;
    };
  }, [tab, filters, salesTab, salesParams, stockTab, stockParams, refreshKey]);

  const handleRowEdit: RowEditHandler = React.useCallback(async (kind, id, field, value) => {
    setEditError(null);
    try {
      const payload = field === "credit_sale" ? { [field]: value === "true" } : { [field]: value };
      await salesStockReportsApi.updateRow(kind, id, payload);
      setRefreshKey((key) => key + 1);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not save row";
      setEditError(message);
      throw err;
    }
  }, []);

  const costCenterOptions = React.useMemo(() => {
    const all = facets?.cost_centers ?? [];
    if (!region) return all;
    return all.filter((entry) => entry.region === region);
  }, [facets, region]);

  const filteredOverdue = React.useMemo(() => {
    if (!overdueSearch.trim()) return overdueItems;
    const q = overdueSearch.toLowerCase();
    return overdueItems.filter((item) =>
      [item.reference, item.customer, item.cid, item.mobile, item.region, item.cost_center]
        .join(" ")
        .toLowerCase()
        .includes(q)
    );
  }, [overdueItems, overdueSearch]);

  const filteredDues = React.useMemo(() => {
    if (!duesSearch.trim()) return duesItems;
    const q = duesSearch.toLowerCase();
    return duesItems.filter((item) =>
      [item.reference, item.customer, item.region, item.cost_center]
        .join(" ")
        .toLowerCase()
        .includes(q)
    );
  }, [duesItems, duesSearch]);

  const exportOverdue = () => {
    const headers = ["Reference", "Customer", "CID", "Mobile", "Region", "Cost Center", "Brand", "Payment Type", "EMI/Month", "EMI Months", "EMI Left", "Outstanding", "Balance Due", "Overdue Amount", "Status", "Start", "End"];
    const rows = filteredOverdue.map((i) => [i.reference, i.customer, i.cid, i.mobile, i.region, i.cost_center, i.brand, i.payment_type, i.monthly_deduction, i.emi_months ?? "", i.months_left ?? "", i.outstanding, i.balance_due, i.overdue_amount, i.status, i.start_date ?? "", i.end_date ?? ""]);
    const csv = [headers, ...rows].map((r) => r.map(csvCell).join(",")).join("\n");
    downloadCsv(csv, `overdue-report-${new Date().toISOString().slice(0, 10)}.csv`);
  };

  const exportByRegion = () => {
    const headers = ["Region", "Cost Center", "Contracts", "Monthly EMI", "Outstanding", "Collected", "Balance Due"];
    const rows = regionItems.map((i) => [i.region, i.cost_center, i.contracts, i.monthly_deduction, i.outstanding, i.collected, i.balance_due]);
    const csv = [headers, ...rows].map((r) => r.map(csvCell).join(",")).join("\n");
    downloadCsv(csv, `by-region-report-${new Date().toISOString().slice(0, 10)}.csv`);
  };

  const exportByBrand = () => {
    const headers = ["Brand", "Contracts", "Monthly EMI", "Outstanding", "Collected", "Balance Due"];
    const rows = brandItems.map((i) => [i.brand, i.contracts, i.monthly_deduction, i.outstanding, i.collected, i.balance_due]);
    const csv = [headers, ...rows].map((r) => r.map(csvCell).join(",")).join("\n");
    downloadCsv(csv, `by-brand-report-${new Date().toISOString().slice(0, 10)}.csv`);
  };

  const exportDues = () => {
    const headers = ["Due Month", "Reference", "Customer", "Region", "Cost Center", "Brand", "Payment Type", "Due", "Received", "Balance", "Installment Status", "Contract Status"];
    const rows = filteredDues.map((i) => [i.due_month ?? "", i.reference, i.customer, i.region, i.cost_center, i.brand, i.payment_type, i.due_amount, i.received_amount, i.balance, i.status, i.contract_status]);
    const csv = [headers, ...rows].map((r) => r.map(csvCell).join(",")).join("\n");
    downloadCsv(csv, `dues-report-${new Date().toISOString().slice(0, 10)}.csv`);
  };

  const salesExportRows = salesTab === "summary"
    ? salesSummary?.totals.rows ?? 0
    : salesTab === "detail"
      ? salesDetail?.total ?? 0
      : salesTrend?.items.length ?? 0;
  const stockExportRows = stockTab === "by_item"
    ? stockByItem?.total ?? 0
    : stockTab === "on_hand"
      ? stockOnHand?.total ?? 0
      : stockMovement?.total ?? 0;
  const canExport = tab === "sales"
    ? salesTab === "summary"
      ? (salesSummary?.groups.length ?? 0) > 0
      : salesTab === "detail"
        ? (salesDetail?.items.length ?? 0) > 0
        : (salesTrend?.items.length ?? 0) > 0
    : stockTab === "by_item"
      ? (stockByItem?.items.length ?? 0) > 0
      : stockTab === "on_hand"
        ? (stockOnHand?.items.length ?? 0) > 0
        : (stockMovement?.items.length ?? 0) > 0;
  const exportRowCount = tab === "sales" ? salesExportRows : stockExportRows;

  const handleSalesStockExport = async (format: ReportFormat) => {
    setExporting(true);
    try {
      if (tab === "sales") {
        const blob = await salesStockReportsApi.exportSales({
          ...salesParams,
          report: salesTab,
          format,
          skip: undefined,
          limit: EXPORT_LIMIT,
        });
        downloadBlob(blob, `btl-sales-${salesTab}.${format}`);
      } else if (tab === "stock") {
        const blob = await salesStockReportsApi.exportStock({
          ...stockParams,
          report: stockTab,
          format,
          skip: undefined,
          limit: EXPORT_LIMIT,
        });
        downloadBlob(blob, `btl-stock-${stockTab}.${format}`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Export failed");
    } finally {
      setExporting(false);
    }
  };

  const salesCards: Array<{ label: string; value: string }> = (() => {
    if (salesTab === "summary") {
      const totals = salesSummary?.totals;
      return totals
        ? [
            { label: "Rows", value: formatNumber(totals.rows) },
            { label: "References", value: formatNumber(totals.references) },
            { label: "Amount", value: `Nu. ${formatNumber(totals.amount)}` },
            { label: "Qty", value: formatQty(totals.qty) },
            { label: "Collections", value: `Nu. ${formatNumber(totals.collections)}` },
            { label: "Outstanding", value: `Nu. ${formatNumber(totals.outstanding)}` },
          ]
        : [];
    }
    if (salesTab === "detail") {
      const items = salesDetail?.items ?? [];
      return [
        { label: "Rows on page", value: formatNumber(items.length) },
        { label: "Total rows", value: formatNumber(salesDetail?.total ?? 0) },
        { label: "Page amount", value: `Nu. ${formatNumber(items.reduce((sum, i) => sum + i.amount, 0))}` },
      ];
    }
    const items = salesTrend?.items ?? [];
    return [
      { label: `Periods (${salesGranularity})`, value: formatNumber(items.length) },
      { label: "Amount", value: `Nu. ${formatNumber(items.reduce((sum, i) => sum + i.amount, 0))}` },
      { label: "Qty", value: formatQty(items.reduce((sum, i) => sum + i.qty, 0)) },
    ];
  })();

  const stockCards: Array<{ label: string; value: string }> = (() => {
    if (stockTab === "by_item") {
      const totals = stockByItem?.items ?? [];
      return [
        { label: "Items", value: formatNumber(totals.length) },
        { label: "Sales amount", value: `Nu. ${formatNumber(totals.reduce((sum, i) => sum + i.sales_amount, 0))}` },
        { label: "Estimated margin", value: `Nu. ${formatNumber(totals.reduce((sum, i) => sum + i.estimated_margin, 0))}` },
      ];
    }
    const totals = stockTab === "on_hand" ? stockOnHand?.totals : stockMovement?.totals;
    if (!totals) return [];
    if (stockTab === "on_hand") {
      return [
        { label: "Balance qty", value: formatQty(totals.balance_qty ?? 0) },
        { label: "Stock value", value: `Nu. ${formatNumber(totals.balance_value ?? 0)}` },
        { label: "Total rows", value: formatNumber(stockOnHand?.total ?? 0) },
      ];
    }
    return [
      { label: "Opening qty", value: formatQty(totals.opening_qty ?? 0) },
      { label: "Receipt qty", value: formatQty(totals.receipt_qty ?? 0) },
      { label: "Issue qty", value: formatQty(totals.issue_qty ?? 0) },
      { label: "Balance qty", value: formatQty(totals.balance_qty ?? 0) },
      { label: "Variances", value: formatNumber(totals.variance_count ?? 0) },
    ];
  })();

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-text-primary">Reports</h1>
          <p className="text-sm text-text-secondary mt-1">
            {domain === "emi"
              ? `Review EMI dues and contracts. As of ${asOfLabel}.`
              : `Review sales and stock. As of ${asOfLabel}.${canEditRows ? " Click any cell in a row table to edit it." : ""}`}
          </p>
          {editError && <p className="mt-1 text-xs text-critical">{editError}</p>}
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2">
          {(tab === "sales" || tab === "stock") && exportRowCount > EXPORT_LIMIT && (
            <span className="text-xs text-warning-dark">Downloads include the first {formatNumber(EXPORT_LIMIT)} rows only.</span>
          )}
          {tab === "overdue" && <Button variant="outline" size="sm" className="gap-2" onClick={exportOverdue} disabled={loading || filteredOverdue.length === 0}><Download className="h-4 w-4" />Export CSV</Button>}
          {tab === "by-region" && <Button variant="outline" size="sm" className="gap-2" onClick={exportByRegion} disabled={loading || regionItems.length === 0}><Download className="h-4 w-4" />Export CSV</Button>}
          {tab === "by-brand" && <Button variant="outline" size="sm" className="gap-2" onClick={exportByBrand} disabled={loading || brandItems.length === 0}><Download className="h-4 w-4" />Export CSV</Button>}
          {tab === "dues" && <Button variant="outline" size="sm" className="gap-2" onClick={exportDues} disabled={loading || filteredDues.length === 0}><Download className="h-4 w-4" />Export CSV</Button>}
          {(tab === "sales" || tab === "stock") && <>
            <Button variant="outline" size="sm" className="gap-2" onClick={() => void handleSalesStockExport("xlsx")} disabled={exporting || loading || !canExport}><Download className="h-4 w-4" />Download Excel</Button>
            <Button variant="outline" size="sm" className="gap-2" onClick={() => void handleSalesStockExport("pdf")} disabled={exporting || loading || !canExport}><Download className="h-4 w-4" />Download PDF</Button>
          </>}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {TABS_BY_DOMAIN[domain].map((t) => {
          const Icon = t.icon;
          const active = tab === t.key;
          return (
            <button key={t.key} type="button" onClick={() => setTab(t.key)} className={cn("flex items-center gap-2 rounded-full px-3 py-1.5 text-sm transition-colors", active ? "bg-primary text-primary-foreground" : "bg-card border border-border text-text-secondary hover:text-text-primary")}>
              <Icon className="h-4 w-4" />
              {t.label}
            </button>
          );
        })}
      </div>

      {tab === "sales" && (
        <div className="flex flex-wrap items-center gap-2">
          {SALES_TABS.map((s) => (
            <button key={s.key} type="button" onClick={() => setSalesTab(s.key)} className={cn("rounded-full px-3 py-1.5 text-sm transition-colors", salesTab === s.key ? "bg-primary text-primary-foreground" : "bg-card border border-border text-text-secondary hover:text-text-primary")}>{s.label}</button>
          ))}
        </div>
      )}
      {tab === "stock" && (
        <div className="flex flex-wrap items-center gap-2">
          {STOCK_TABS.map((s) => (
            <button key={s.key} type="button" onClick={() => setStockTab(s.key)} className={cn("rounded-full px-3 py-1.5 text-sm transition-colors", stockTab === s.key ? "bg-primary text-primary-foreground" : "bg-card border border-border text-text-secondary hover:text-text-primary")}>{s.label}</button>
          ))}
        </div>
      )}

      {tab !== "sales" && tab !== "stock" && (
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center gap-2 text-base"><BarChart2 className="h-4 w-4 text-text-secondary" />Filters</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
          <FilterSelect label="Region" value={region} onChange={(v) => { setRegion(v); setCostCenter(""); }} options={["", ...(facets?.regions ?? [])]} />
          <FilterSelect label="Cost center" value={costCenter} onChange={setCostCenter} options={["", ...costCenterOptions.map((e) => e.name)]} display={(v) => v || "All cost centers"} />
          <FilterSelect label="Channel" value={channel} onChange={setChannel} options={["", "external", "internal"]} display={(v) => v ? v.charAt(0).toUpperCase() + v.slice(1) : "All channels"} />
          <FilterSelect label="Brand" value={brand} onChange={setBrand} options={["", ...(facets?.brands ?? [])]} />
          <FilterSelect label="Status" value={state} onChange={setState} options={["", "active", "missing_review", "closed", "reopened"]} display={(v) => v ? v.replace("_", " ").replace(/\b\w/g, c => c.toUpperCase()) : "All statuses"} />
          {tab === "dues" && <>
            <input type="month" value={fromMonth} onChange={(e) => setFromMonth(e.target.value)} className={SELECT_CLASS} />
            <input type="month" value={toMonth} onChange={(e) => setToMonth(e.target.value)} className={SELECT_CLASS} />
          </>}
        </CardContent>
      </Card>
      )}

      {tab === "sales" && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base"><BarChart2 className="h-4 w-4 text-text-secondary" />Sales filters</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <label className="space-y-1">
              <span className="text-xs font-medium text-text-secondary">Group by</span>
              <select value={salesGroupBy} onChange={(e) => setSalesGroupBy(e.target.value as SalesGroupBy)} className={SELECT_CLASS} disabled={salesTab !== "summary"}>
                {SALES_GROUP_OPTIONS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
              </select>
            </label>
            <FilterInput label="From date" type="date" value={salesFrom} onChange={setSalesFrom} />
            <FilterInput label="To date" type="date" value={salesTo} onChange={setSalesTo} />
            <FilterInput label="Item code" value={salesItemCode} onChange={setSalesItemCode} />
            <FilterInput label="Item group" value={salesItemGroup} onChange={setSalesItemGroup} />
            <FilterInput label="Cost center" value={salesCostCenter} onChange={setSalesCostCenter} />
            <FilterInput label="Warehouse" value={salesWarehouse} onChange={setSalesWarehouse} />
            <FilterInput label="Payment type" value={salesPaymentType} onChange={setSalesPaymentType} />
            <FilterInput label="Reference" value={salesReference} onChange={setSalesReference} />
            <FilterInput label="Customer / CID" value={salesCustomer} onChange={setSalesCustomer} />
            <FilterSelect label="Brand" value={salesBrand} onChange={setSalesBrand} options={["", ...(facets?.brands ?? [])]} />
            <FilterSelect label="Region" value={salesRegion} onChange={setSalesRegion} options={["", ...(facets?.regions ?? [])]} />
            <FilterSelect label="Credit sale" value={salesCreditSale} onChange={(v) => setSalesCreditSale(v as "" | "true" | "false")} options={["", "true", "false"]} display={(v) => v ? (v === "true" ? "Yes" : "No") : "All sales"} />
            <FilterSelect label="Trend granularity" value={salesGranularity} onChange={(v) => setSalesGranularity(v as SalesGranularity)} options={["month", "day"]} display={(v) => v === "day" ? "Daily" : "Monthly"} disabled={salesTab !== "trend"} />
          </CardContent>
        </Card>
      )}

      {tab === "stock" && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base"><BarChart2 className="h-4 w-4 text-text-secondary" />Stock filters</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <FilterSelect label="Group by" value={stockGroupBy} onChange={(v) => setStockGroupBy(v as StockGroupBy)} options={STOCK_GROUP_OPTIONS.map((o) => o.value)} display={(v) => STOCK_GROUP_OPTIONS.find((o) => o.value === v)?.label ?? v} disabled={stockTab !== "by_item"} />
            <FilterInput label="From date" type="date" value={stockFrom} onChange={setStockFrom} />
            <FilterInput label="To date" type="date" value={stockTo} onChange={setStockTo} />
            <FilterInput label="Material code" value={stockMaterialCode} onChange={setStockMaterialCode} />
            <FilterInput label="Material group" value={stockMaterialGroup} onChange={setStockMaterialGroup} />
            <FilterInput label="Warehouse" value={stockWarehouse} onChange={setStockWarehouse} />
            <FilterSelect label="Brand" value={stockBrand} onChange={setStockBrand} options={["", ...(facets?.brands ?? [])]} />
            <FilterSelect label="Region" value={stockRegion} onChange={setStockRegion} options={["", ...(facets?.regions ?? [])]} />
            <label className="flex items-end gap-2 pb-2 text-sm text-text-secondary">
              <input type="checkbox" checked={stockAllSnapshots} onChange={(e) => setStockAllSnapshots(e.target.checked)} className="h-4 w-4 rounded border-input" />
              Include all snapshots
            </label>
          </CardContent>
        </Card>
      )}

      {tab === "overdue" && (
        <Card>
          <CardHeader className="flex flex-row items-center justify-between gap-3 space-y-0 pb-3">
            <div>
              <CardTitle className="text-lg">Overdue contracts</CardTitle>
              <p className="mt-1 text-xs text-text-secondary">{loading ? "Loading..." : `${filteredOverdue.length} contracts · Overdue total Nu. ${formatNumber(overdueSum)}`}</p>
            </div>
            <div className="relative w-full max-w-xs">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-text-secondary" />
              <Input value={overdueSearch} onChange={(e) => setOverdueSearch(e.target.value)} placeholder="Search contracts" className="h-9 pl-8" />
            </div>
          </CardHeader>
          <CardContent className="p-0">
            {loading ? <SkeletonRows /> : error ? <ErrorState error={error} /> : filteredOverdue.length === 0 ? <EmptyState /> : <OverdueTable items={filteredOverdue} />}
          </CardContent>
        </Card>
      )}

      {tab === "by-region" && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-lg">Summary by Region & Cost Center</CardTitle>
            <p className="mt-1 text-xs text-text-secondary">All-time outstanding, collected, and balance due grouped by region and cost center.</p>
          </CardHeader>
          <CardContent className="p-0">
            {loading ? <SkeletonRows /> : error ? <ErrorState error={error} /> : regionItems.length === 0 ? <EmptyState /> : <RegionTable items={regionItems} />}
          </CardContent>
        </Card>
      )}

      {tab === "by-brand" && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-lg">Summary by Brand</CardTitle>
            <p className="mt-1 text-xs text-text-secondary">Contracts, EMI, outstanding, collected, and balance due grouped by brand — shows which brand is performing on income.</p>
          </CardHeader>
          <CardContent className="p-0">
            {loading ? <SkeletonRows /> : error ? <ErrorState error={error} /> : brandItems.length === 0 ? <EmptyState /> : <BrandTable items={brandItems} />}
          </CardContent>
        </Card>
      )}

      {tab === "dues" && (
        <Card>
          <CardHeader className="flex flex-row items-center justify-between gap-3 space-y-0 pb-3">
            <div>
              <CardTitle className="text-lg">Installment dues</CardTitle>
              <p className="mt-1 text-xs text-text-secondary">{loading ? "Loading..." : `${filteredDues.length} rows · Due Nu. ${formatNumber(duesDue)} · Balance Nu. ${formatNumber(duesBalance)}`}</p>
            </div>
            <div className="relative w-full max-w-xs">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-text-secondary" />
              <Input value={duesSearch} onChange={(e) => setDuesSearch(e.target.value)} placeholder="Search reference/customer" className="h-9 pl-8" />
            </div>
          </CardHeader>
          <CardContent className="p-0">
            {loading ? <SkeletonRows /> : error ? <ErrorState error={error} /> : filteredDues.length === 0 ? <EmptyState /> : <DuesTable items={filteredDues} />}
          </CardContent>
        </Card>
      )}

      {tab === "sales" && (
        <div className="space-y-4">
          {!loading && !error && salesCards.length > 0 && <TotalCards cards={salesCards} />}
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-lg">Sales {salesTab}</CardTitle>
              <p className="mt-1 text-xs text-text-secondary">
                {salesTab === "summary"
                  ? `Grouped by ${SALES_GROUP_OPTIONS.find((o) => o.value === salesGroupBy)?.label ?? salesGroupBy}`
                  : salesTab === "detail"
                    ? `${formatNumber(salesDetail?.total ?? 0)} matching rows · showing ${PAGE_SIZE} per page`
                    : `${salesGranularity === "day" ? "Daily" : "Monthly"} sales totals`}
              </p>
            </CardHeader>
            <CardContent className="p-0">
              {loading ? (
                <SkeletonRows />
              ) : error ? (
                <ErrorState error={error} />
              ) : salesTab === "summary" ? (
                salesSummary?.groups.length ? <SalesSummaryTable items={salesSummary.groups} /> : <EmptyState />
              ) : salesTab === "detail" ? (
                salesDetail?.items.length ? <SalesDetailTable items={salesDetail.items} canEdit={canEditRows} onSave={handleRowEdit} /> : <EmptyState />
              ) : salesTrend?.items.length ? (
                <SalesTrendTable items={salesTrend.items} />
              ) : (
                <EmptyState />
              )}
            </CardContent>
          </Card>
          {salesTab === "detail" && (
            <Pagination page={salesPage} total={salesDetail?.total ?? 0} pageSize={PAGE_SIZE} onPage={setSalesPage} />
          )}
        </div>
      )}

      {tab === "stock" && (
        <div className="space-y-4">
          {!loading && !error && stockCards.length > 0 && <TotalCards cards={stockCards} />}
          {stockTab === "movement" && !loading && !error && (stockMovement?.variances?.length ?? 0) > 0 && (
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-lg text-critical">Reconciliation variances</CardTitle>
                <p className="mt-1 text-xs text-text-secondary">Opening + receipt − issue ≠ closing balance (first 20 shown).</p>
              </CardHeader>
              <CardContent className="p-0"><StockVarianceTable items={(stockMovement?.variances ?? []).slice(0, 20)} canEdit={canEditRows} onSave={handleRowEdit} /></CardContent>
            </Card>
          )}
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-lg">Stock {stockTab.replace("_", " ")}</CardTitle>
              <p className="mt-1 text-xs text-text-secondary">
                {stockTab === "by_item"
                  ? `${formatNumber(stockByItem?.total ?? 0)} ${STOCK_GROUP_OPTIONS.find((o) => o.value === stockGroupBy)?.label.toLowerCase() ?? "items"} · estimated margin = sales amount − stock issue value`
                  : `${formatNumber(stockTab === "on_hand" ? stockOnHand?.total ?? 0 : stockMovement?.total ?? 0)} rows · showing ${PAGE_SIZE} per page`}
              </p>
            </CardHeader>
            <CardContent className="p-0">
              {loading ? (
                <SkeletonRows />
              ) : error ? (
                <ErrorState error={error} />
              ) : stockTab === "on_hand" ? (
                stockOnHand?.items.length ? <StockOnHandTable items={stockOnHand.items} canEdit={canEditRows} onSave={handleRowEdit} /> : <EmptyState />
              ) : stockTab === "movement" ? (
                stockMovement?.items.length ? <StockMovementTable items={stockMovement.items} canEdit={canEditRows} onSave={handleRowEdit} /> : <EmptyState />
              ) : stockByItem?.items.length ? (
                <StockByItemTable items={stockByItem.items.slice(stockPage * PAGE_SIZE, (stockPage + 1) * PAGE_SIZE)} groupLabel={STOCK_GROUP_OPTIONS.find((o) => o.value === stockGroupBy)?.label ?? "Item"} />
              ) : (
                <EmptyState />
              )}
            </CardContent>
          </Card>
          <Pagination
            page={stockPage}
            total={stockTab === "by_item" ? stockByItem?.total ?? 0 : stockTab === "on_hand" ? stockOnHand?.total ?? 0 : stockMovement?.total ?? 0}
            pageSize={PAGE_SIZE}
            onPage={setStockPage}
          />
        </div>
      )}
    </div>
  );
}

function FilterSelect({ label, value, onChange, options, display, disabled }: { label: string; value: string; onChange: (v: string) => void; options: string[]; display?: (v: string) => string; disabled?: boolean }) {
  return (
    <label className="space-y-1">
      <span className="text-xs font-medium text-text-secondary">{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)} className={SELECT_CLASS} disabled={disabled}>
        {options.map((opt) => (
          <option key={opt || "__all__"} value={opt}>{display ? display(opt) : opt || `All ${label.toLowerCase()}`}</option>
        ))}
      </select>
    </label>
  );
}

function SkeletonRows() {
  return <div className="space-y-2 p-6">{[1,2,3,4,5].map(i => <div key={i} className="h-10 rounded bg-neutral-light/70" />)}</div>;
}

function ErrorState({ error }: { error: string }) {
  return <div className="p-8 text-center text-sm text-critical">{error}</div>;
}

function EmptyState() {
  return <div className="p-10 text-center"><FileText className="mx-auto h-8 w-8 text-text-secondary" /><p className="mt-2 text-sm text-text-secondary">No data for the selected filters.</p></div>;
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

function OverdueTable({ items }: { items: ReportOverdueItem[] }) {
  return (
    <div className="overflow-x-auto">
      <Table className="text-sm [&_td]:px-3 [&_th]:px-3">
        <TableHeader>
          <TableRow>
            <TableHead>Contract</TableHead>
            <TableHead>Customer</TableHead>
            <TableHead>Region / CC</TableHead>
            <TableHead>Brand / Type</TableHead>
            <TableHead className="text-right">EMI / Month</TableHead>
            <TableHead className="text-right">EMI Left</TableHead>
            <TableHead className="text-right">Outstanding</TableHead>
            <TableHead className="text-right">Balance Due</TableHead>
            <TableHead className="text-right">Overdue</TableHead>
            <TableHead>Status</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((item) => (
            <TableRow key={item.id}>
              <TableCell><div className="font-mono text-xs">{item.reference}</div><div className="text-xs text-text-secondary">{item.start_date ? formatDate(item.start_date) : ""}{item.end_date ? ` → ${formatDate(item.end_date)}` : ""}</div></TableCell>
              <TableCell><div className="truncate max-w-[220px]" title={item.customer}>{item.customer || "—"}</div><div className="text-xs text-text-secondary truncate max-w-[220px]" title={[item.cid, item.mobile].filter(Boolean).join(" · ")}>{[item.cid, item.mobile].filter(Boolean).join(" · ") || ""}</div></TableCell>
              <TableCell><div>{item.region || "—"}</div><div className="text-xs text-text-secondary">{item.cost_center || "—"}</div></TableCell>
              <TableCell><div className="truncate max-w-[150px]" title={item.brand}>{item.brand || "—"}</div><div className="text-xs text-text-secondary truncate max-w-[150px]" title={item.payment_type}>{item.payment_type || ""}</div></TableCell>
              <TableCell className="text-right tabular-nums">Nu. {formatNumber(item.monthly_deduction)}</TableCell>
              <TableCell className="text-right">{item.months_left === null ? "—" : <span className={cn("font-medium", item.months_left === 0 ? "text-success" : item.months_left <= 2 ? "text-warning-dark" : "text-text-primary")}>{item.months_left}{item.emi_months ? <span className="ml-1 text-xs font-normal text-text-secondary">of {item.emi_months}</span> : null}</span>}</TableCell>
              <TableCell className="text-right tabular-nums">Nu. {formatNumber(item.outstanding)}</TableCell>
              <TableCell className="text-right tabular-nums">Nu. {formatNumber(item.balance_due)}</TableCell>
              <TableCell className="text-right tabular-nums text-critical">Nu. {formatNumber(item.overdue_amount)}</TableCell>
              <TableCell><Badge variant={getStatusBadgeVariant(item.status)}>{item.status.replace("_", " ")}</Badge></TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function RegionTable({ items }: { items: ReportByRegionItem[] }) {
  const byRegion = React.useMemo(() => {
    const map = new Map<string, ReportByRegionItem[]>();
    for (const item of items) {
      const key = item.region || "Unassigned";
      if (!map.has(key)) map.set(key, []);
      map.get(key)!.push(item);
    }
    return Array.from(map.entries());
  }, [items]);
  return (
    <div className="overflow-x-auto">
      <Table className="text-sm [&_td]:px-3 [&_th]:px-3">
        <TableHeader>
          <TableRow>
            <TableHead>Region / Cost Center</TableHead>
            <TableHead className="text-right">Contracts</TableHead>
            <TableHead className="text-right">Monthly EMI</TableHead>
            <TableHead className="text-right">Outstanding</TableHead>
            <TableHead className="text-right">Collected</TableHead>
            <TableHead className="text-right">Balance Due</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {byRegion.map(([regionName, rows]) => (
            <React.Fragment key={regionName}>
              <TableRow className="bg-neutral-light/40">
                <TableCell colSpan={6} className="font-medium">{regionName}</TableCell>
              </TableRow>
              {rows.map((row, idx) => (
                <TableRow key={`${row.region}-${row.cost_center}-${idx}`}>
                  <TableCell className="pl-6">{row.cost_center || "Unassigned"}</TableCell>
                  <TableCell className="text-right tabular-nums">{row.contracts}</TableCell>
                  <TableCell className="text-right tabular-nums">Nu. {formatNumber(row.monthly_deduction)}</TableCell>
                  <TableCell className="text-right tabular-nums">Nu. {formatNumber(row.outstanding)}</TableCell>
                  <TableCell className="text-right tabular-nums text-success">Nu. {formatNumber(row.collected)}</TableCell>
                  <TableCell className="text-right tabular-nums text-critical">Nu. {formatNumber(row.balance_due)}</TableCell>
                </TableRow>
              ))}
            </React.Fragment>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function BrandTable({ items }: { items: ReportByBrandItem[] }) {
  return (
    <div className="overflow-x-auto">
      <Table className="text-sm [&_td]:px-3 [&_th]:px-3">
        <TableHeader>
          <TableRow>
            <TableHead>Brand</TableHead>
            <TableHead className="text-right">Contracts</TableHead>
            <TableHead className="text-right">Monthly EMI</TableHead>
            <TableHead className="text-right">Outstanding</TableHead>
            <TableHead className="text-right">Collected</TableHead>
            <TableHead className="text-right">Balance Due</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((item) => (
            <TableRow key={item.brand}>
              <TableCell className="font-medium text-text-primary">{item.brand || "Unassigned"}</TableCell>
              <TableCell className="text-right tabular-nums">{item.contracts}</TableCell>
              <TableCell className="text-right tabular-nums">Nu. {formatNumber(item.monthly_deduction)}</TableCell>
              <TableCell className="text-right tabular-nums">Nu. {formatNumber(item.outstanding)}</TableCell>
              <TableCell className="text-right tabular-nums text-success">Nu. {formatNumber(item.collected)}</TableCell>
              <TableCell className="text-right tabular-nums text-critical">Nu. {formatNumber(item.balance_due)}</TableCell>
            </TableRow>
          ))}
          <TableRow className="bg-neutral-light/40 font-semibold">
            <TableCell>Total</TableCell>
            <TableCell className="text-right tabular-nums">
              {items.reduce((sum, i) => sum + i.contracts, 0)}
            </TableCell>
            <TableCell className="text-right tabular-nums">
              Nu. {formatNumber(items.reduce((sum, i) => sum + i.monthly_deduction, 0))}
            </TableCell>
            <TableCell className="text-right tabular-nums">
              Nu. {formatNumber(items.reduce((sum, i) => sum + i.outstanding, 0))}
            </TableCell>
            <TableCell className="text-right tabular-nums text-success">
              Nu. {formatNumber(items.reduce((sum, i) => sum + i.collected, 0))}
            </TableCell>
            <TableCell className="text-right tabular-nums text-critical">
              Nu. {formatNumber(items.reduce((sum, i) => sum + i.balance_due, 0))}
            </TableCell>
          </TableRow>
        </TableBody>
      </Table>
    </div>
  );
}

function DuesTable({ items }: { items: ReportDueItem[] }) {
  return (
    <div className="overflow-x-auto">
      <Table className="text-sm [&_td]:px-3 [&_th]:px-3">
        <TableHeader>
          <TableRow>
            <TableHead>Due Month</TableHead>
            <TableHead>Contract</TableHead>
            <TableHead>Customer</TableHead>
            <TableHead>Region / CC</TableHead>
            <TableHead>Brand / Type</TableHead>
            <TableHead className="text-right">Due</TableHead>
            <TableHead className="text-right">Received</TableHead>
            <TableHead className="text-right">Balance</TableHead>
            <TableHead>Installment</TableHead>
            <TableHead>Contract</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((item) => (
            <TableRow key={item.installment_id}>
              <TableCell className="whitespace-nowrap">{item.due_month ? formatMonthYear(item.due_month) : "—"}</TableCell>
              <TableCell><div className="font-mono text-xs">{item.reference}</div></TableCell>
              <TableCell><div className="truncate max-w-[200px]" title={item.customer}>{item.customer || "—"}</div></TableCell>
              <TableCell><div>{item.region || "—"}</div><div className="text-xs text-text-secondary">{item.cost_center || "—"}</div></TableCell>
              <TableCell><div className="truncate max-w-[150px]" title={item.brand}>{item.brand || "—"}</div><div className="text-xs text-text-secondary truncate max-w-[150px]" title={item.payment_type}>{item.payment_type || ""}</div></TableCell>
              <TableCell className="text-right tabular-nums">Nu. {formatNumber(item.due_amount)}</TableCell>
              <TableCell className="text-right tabular-nums text-success">Nu. {formatNumber(item.received_amount)}</TableCell>
              <TableCell className={cn("text-right tabular-nums", item.balance > 0 ? "text-critical" : "text-text-secondary")}>Nu. {formatNumber(item.balance)}</TableCell>
              <TableCell><Badge variant={getStatusBadgeVariant(item.status)}>{item.status}</Badge></TableCell>
              <TableCell><Badge variant={getStatusBadgeVariant(item.contract_status)}>{item.contract_status.replace("_", " ")}</Badge></TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function FilterInput({ label, value, onChange, placeholder, type = "text" }: { label: string; value: string; onChange: (v: string) => void; placeholder?: string; type?: string }) {
  return (
    <label className="space-y-1">
      <span className="text-xs font-medium text-text-secondary">{label}</span>
      <input type={type} value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder ?? `All ${label.toLowerCase()}`} className={SELECT_CLASS} />
    </label>
  );
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function TotalCards({ cards }: { cards: Array<{ label: string; value: string }> }) {
  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      {cards.map((card) => (
        <Card key={card.label}>
          <CardContent className="p-4 text-center">
            <p className="text-xl font-semibold text-text-primary">{card.value}</p>
            <p className="text-xs text-text-secondary">{card.label}</p>
          </CardContent>
        </Card>
      ))}
    </div>
  );
}

function Pagination({ page, total, pageSize, onPage }: { page: number; total: number; pageSize: number; onPage: (page: number) => void }) {
  if (total <= pageSize) return null;
  const start = page * pageSize + 1;
  const end = Math.min((page + 1) * pageSize, total);
  return (
    <div className="flex flex-wrap items-center justify-end gap-3">
      <span className="text-xs text-text-secondary">Showing {start}–{end} of {formatNumber(total)}</span>
      <Button variant="outline" size="sm" disabled={page === 0} onClick={() => onPage(page - 1)}><ChevronLeft className="h-4 w-4" /></Button>
      <Button variant="outline" size="sm" disabled={end >= total} onClick={() => onPage(page + 1)}><ChevronRight className="h-4 w-4" /></Button>
    </div>
  );
}

function SalesSummaryTable({ items }: { items: SalesSummaryGroup[] }) {
  return (
    <div className="overflow-x-auto">
      <Table className="text-sm [&_td]:px-3 [&_th]:px-3">
        <TableHeader>
          <TableRow>
            <TableHead>Group</TableHead>
            <TableHead className="text-right">Rows</TableHead>
            <TableHead className="text-right">Qty</TableHead>
            <TableHead className="text-right">Amount</TableHead>
            <TableHead className="text-right">Collections</TableHead>
            <TableHead className="text-right">Outstanding</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((item) => (
            <TableRow key={item.name}>
              <TableCell className="font-medium">{item.name || "Unspecified"}</TableCell>
              <TableCell className="text-right tabular-nums">{formatNumber(item.rows)}</TableCell>
              <TableCell className="text-right tabular-nums">{formatQty(item.qty)}</TableCell>
              <TableCell className="text-right tabular-nums">Nu. {formatNumber(item.amount)}</TableCell>
              <TableCell className="text-right tabular-nums text-success">Nu. {formatNumber(item.collections)}</TableCell>
              <TableCell className="text-right tabular-nums text-critical">Nu. {formatNumber(item.outstanding)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function SalesDetailTable({
  items,
  canEdit,
  onSave,
}: {
  items: SalesDetailItem[];
  canEdit: boolean;
  onSave: RowEditHandler;
}) {
  const edit = (item: SalesDetailItem, field: string, value: string | number | boolean | null | undefined, extra?: Partial<Parameters<typeof EditableValue>[0]>) => (
    <EditableValue
      value={value}
      display={value == null || value === "" ? "—" : String(value)}
      field={field}
      rowId={item.id}
      kind="sales"
      canEdit={canEdit}
      onSave={onSave}
      {...extra}
    />
  );

  return (
    <div className="overflow-x-auto">
      <Table className="text-sm [&_td]:px-3 [&_th]:px-3">
        <TableHeader>
          <TableRow>
            <TableHead>Date</TableHead>
            <TableHead>Reference</TableHead>
            <TableHead>Item</TableHead>
            <TableHead>Group / CC / Warehouse</TableHead>
            <TableHead>Customer</TableHead>
            <TableHead>Brand / Region</TableHead>
            <TableHead className="text-right">Qty</TableHead>
            <TableHead className="text-right">Rate</TableHead>
            <TableHead className="text-right">Amount</TableHead>
            <TableHead>Credit</TableHead>
            <TableHead>Contract</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((item) => (
            <TableRow key={item.id}>
              <TableCell className="whitespace-nowrap">{edit(item, "posting_date", item.posting_date, { inputType: "date" })}</TableCell>
              <TableCell className="font-mono text-xs">{edit(item, "reference", item.reference)}</TableCell>
              <TableCell>
                <div className="truncate max-w-[160px]" title={item.item_name ?? undefined}>
                  {edit(item, "item_name", item.item_name || item.item_code, { display: item.item_name || item.item_code || "—" })}
                </div>
                <div className="text-xs text-text-secondary">{edit(item, "item_code", item.item_code)}</div>
              </TableCell>
              <TableCell>
                <div className="truncate max-w-[160px]">{edit(item, "item_group", item.item_group)}</div>
                <div className="text-xs text-text-secondary truncate max-w-[160px]">
                  {edit(item, "cost_center", item.cost_center)} · {edit(item, "warehouse", item.warehouse)}
                </div>
              </TableCell>
              <TableCell>
                <div className="truncate max-w-[180px]" title={item.customer_name ?? undefined}>
                  {edit(item, "customer_name", item.customer_name || item.customer, { display: item.customer_name || item.customer || "—" })}
                </div>
                <div className="text-xs text-text-secondary truncate max-w-[180px]">
                  {edit(item, "cid", item.cid)} · {edit(item, "mobile", item.mobile)}
                </div>
              </TableCell>
              <TableCell>
                <div className="truncate max-w-[140px]">{item.brand || "—"}</div>
                <div className="text-xs text-text-secondary truncate max-w-[140px]">{edit(item, "region", item.region)}</div>
              </TableCell>
              <TableCell className="text-right tabular-nums">{edit(item, "qty", item.qty, { inputType: "number", display: formatQty(item.qty) })}</TableCell>
              <TableCell className="text-right tabular-nums">{edit(item, "rate", item.rate, { inputType: "number", display: formatNumber(item.rate) })}</TableCell>
              <TableCell className="text-right tabular-nums">{edit(item, "amount", item.amount, { inputType: "number", display: `Nu. ${formatNumber(item.amount)}` })}</TableCell>
              <TableCell>
                <EditableValue
                  value={String(item.credit_sale ?? false)}
                  display={<Badge variant={item.credit_sale ? "warning" : "neutral"}>{item.credit_sale ? "Yes" : "No"}</Badge>}
                  field="credit_sale"
                  rowId={item.id}
                  kind="sales"
                  canEdit={canEdit}
                  onSave={onSave}
                  options={["true", "false"]}
                />
              </TableCell>
              <TableCell className="text-xs text-text-secondary">{item.contract_state ? item.contract_state.replace("_", " ") : "—"}{item.contract_received !== null ? ` · paid Nu. ${formatNumber(item.contract_received)}` : ""}{item.contract_outstanding !== null ? ` · due Nu. ${formatNumber(item.contract_outstanding)}` : ""}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function SalesTrendTable({ items }: { items: SalesTrendItem[] }) {
  return (
    <div className="overflow-x-auto">
      <Table className="text-sm [&_td]:px-3 [&_th]:px-3">
        <TableHeader>
          <TableRow>
            <TableHead>Period</TableHead>
            <TableHead className="text-right">Rows</TableHead>
            <TableHead className="text-right">Qty</TableHead>
            <TableHead className="text-right">Amount</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((item) => (
            <TableRow key={item.date}>
              <TableCell className="whitespace-nowrap">{item.date}</TableCell>
              <TableCell className="text-right tabular-nums">{formatNumber(item.rows)}</TableCell>
              <TableCell className="text-right tabular-nums">{formatQty(item.qty)}</TableCell>
              <TableCell className="text-right tabular-nums">Nu. {formatNumber(item.amount)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function StockOnHandTable({
  items,
  canEdit,
  onSave,
}: {
  items: StockItem[];
  canEdit: boolean;
  onSave: RowEditHandler;
}) {
  const edit = (item: StockItem, field: string, value: string | number | null | undefined, extra?: Partial<Parameters<typeof EditableValue>[0]>) => (
    <EditableValue
      value={value}
      display={value == null || value === "" ? "—" : String(value)}
      field={field}
      rowId={item.id}
      kind="stock"
      canEdit={canEdit}
      onSave={onSave}
      {...extra}
    />
  );

  return (
    <div className="overflow-x-auto">
      <Table className="text-sm [&_td]:px-3 [&_th]:px-3">
        <TableHeader>
          <TableRow>
            <TableHead>Material</TableHead>
            <TableHead>Region</TableHead>
            <TableHead>Group / Warehouse</TableHead>
            <TableHead className="text-right">Balance qty</TableHead>
            <TableHead className="text-right">Balance value</TableHead>
            <TableHead className="text-right">MAP</TableHead>
            <TableHead>Period</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((item, index) => (
            <TableRow key={item.id ?? `${item.material_code}-${index}`}>
              <TableCell>
                <div className="font-medium">{edit(item, "material_name", item.material_name || item.material_code, { display: item.material_name || item.material_code || "—" })}</div>
                <div className="font-mono text-xs text-text-secondary">{edit(item, "material_code", item.material_code)}</div>
              </TableCell>
              <TableCell>{edit(item, "region", item.region)}</TableCell>
              <TableCell>
                <div>{edit(item, "material_group", item.material_group)}</div>
                <div className="text-xs text-text-secondary">{edit(item, "warehouse", item.warehouse)}</div>
              </TableCell>
              <TableCell className="text-right tabular-nums">{edit(item, "balance_qty", item.balance_qty, { inputType: "number", display: formatQty(item.balance_qty) })}</TableCell>
              <TableCell className="text-right tabular-nums">{edit(item, "balance_value", item.balance_value, { inputType: "number", display: `Nu. ${formatNumber(item.balance_value)}` })}</TableCell>
              <TableCell className="text-right tabular-nums">{edit(item, "map_price", item.map_price, { inputType: "number", display: `Nu. ${formatNumber(item.map_price ?? 0)}` })}</TableCell>
              <TableCell className="whitespace-nowrap text-xs text-text-secondary">{edit(item, "from_date", item.from_date, { inputType: "date" })} → {edit(item, "to_date", item.to_date, { inputType: "date" })}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function StockMovementTable({
  items,
  canEdit,
  onSave,
}: {
  items: StockItem[];
  canEdit: boolean;
  onSave: RowEditHandler;
}) {
  const edit = (item: StockItem, field: string, value: string | number | null | undefined, extra?: Partial<Parameters<typeof EditableValue>[0]>) => (
    <EditableValue
      value={value}
      display={value == null || value === "" ? "—" : String(value)}
      field={field}
      rowId={item.id}
      kind="stock"
      canEdit={canEdit}
      onSave={onSave}
      {...extra}
    />
  );

  return (
    <div className="overflow-x-auto">
      <Table className="text-sm [&_td]:px-3 [&_th]:px-3">
        <TableHeader>
          <TableRow>
            <TableHead>Material / Warehouse</TableHead>
            <TableHead>Region</TableHead>
            <TableHead>Period</TableHead>
            <TableHead className="text-right">Opening</TableHead>
            <TableHead className="text-right">Receipt</TableHead>
            <TableHead className="text-right">Issue</TableHead>
            <TableHead className="text-right">Balance</TableHead>
            <TableHead className="text-right">Value</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((item, index) => {
            const variance = (item.opening_qty ?? 0) + (item.receipt_qty ?? 0) - (item.issue_qty ?? 0) - item.balance_qty;
            return (
              <TableRow key={`${item.material_code}-${item.warehouse}-${index}`}>
                <TableCell>
                  <div className="font-medium">{edit(item, "material_name", item.material_name || item.material_code, { display: item.material_name || item.material_code || "—" })}</div>
                  <div className="font-mono text-xs text-text-secondary">
                    {edit(item, "material_code", item.material_code)} · {edit(item, "warehouse", item.warehouse)}
                    {Math.abs(variance) > 0.01 && <span className="ml-2 text-critical">variance {formatNumber(variance)}</span>}
                  </div>
                </TableCell>
                <TableCell>{edit(item, "region", item.region)}</TableCell>
                <TableCell className="whitespace-nowrap text-xs text-text-secondary">{edit(item, "from_date", item.from_date, { inputType: "date" })} → {edit(item, "to_date", item.to_date, { inputType: "date" })}</TableCell>
                <TableCell className="text-right tabular-nums">{edit(item, "opening_qty", item.opening_qty, { inputType: "number", display: formatQty(item.opening_qty ?? 0) })}</TableCell>
                <TableCell className="text-right tabular-nums">{edit(item, "receipt_qty", item.receipt_qty, { inputType: "number", display: formatQty(item.receipt_qty ?? 0) })}</TableCell>
                <TableCell className="text-right tabular-nums">{edit(item, "issue_qty", item.issue_qty, { inputType: "number", display: formatQty(item.issue_qty ?? 0) })}</TableCell>
                <TableCell className="text-right tabular-nums">{edit(item, "balance_qty", item.balance_qty, { inputType: "number", display: formatNumber(item.balance_qty) })}</TableCell>
                <TableCell className="text-right tabular-nums">{edit(item, "balance_value", item.balance_value, { inputType: "number", display: `Nu. ${formatNumber(item.balance_value)}` })}</TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </div>
  );
}

function StockVarianceTable({
  items,
  canEdit,
  onSave,
}: {
  items: StockVariance[];
  canEdit: boolean;
  onSave: RowEditHandler;
}) {
  const edit = (item: StockVariance, field: string, value: string | number | null | undefined, extra?: Partial<Parameters<typeof EditableValue>[0]>) => (
    <EditableValue
      value={value}
      display={value == null || value === "" ? "—" : String(value)}
      field={field}
      rowId={item.id}
      kind="stock"
      canEdit={canEdit}
      onSave={onSave}
      {...extra}
    />
  );

  return (
    <div className="overflow-x-auto">
      <Table className="text-sm [&_td]:px-3 [&_th]:px-3">
        <TableHeader>
          <TableRow>
            <TableHead>Material</TableHead>
            <TableHead>Warehouse</TableHead>
            <TableHead>Region</TableHead>
            <TableHead className="text-right">Opening</TableHead>
            <TableHead className="text-right">Receipt</TableHead>
            <TableHead className="text-right">Issue</TableHead>
            <TableHead className="text-right">Balance</TableHead>
            <TableHead className="text-right">Variance</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((item, index) => (
            <TableRow key={item.id ?? `${item.material_code}-${item.warehouse}-${index}`}>
              <TableCell className="font-mono text-xs">{edit(item, "material_code", item.material_code)}</TableCell>
              <TableCell>{edit(item, "warehouse", item.warehouse)}</TableCell>
              <TableCell>{edit(item, "region", item.region)}</TableCell>
              <TableCell className="text-right tabular-nums">{edit(item, "opening_qty", item.opening_qty, { inputType: "number", display: formatQty(item.opening_qty) })}</TableCell>
              <TableCell className="text-right tabular-nums">{edit(item, "receipt_qty", item.receipt_qty, { inputType: "number", display: formatQty(item.receipt_qty) })}</TableCell>
              <TableCell className="text-right tabular-nums">{edit(item, "issue_qty", item.issue_qty, { inputType: "number", display: formatQty(item.issue_qty) })}</TableCell>
              <TableCell className="text-right tabular-nums">{edit(item, "balance_qty", item.balance_qty, { inputType: "number", display: formatQty(item.balance_qty) })}</TableCell>
              <TableCell className="text-right tabular-nums text-critical">{formatQty(item.variance)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function StockByItemTable({ items, groupLabel }: { items: StockByItemItem[]; groupLabel: string }) {
  return (
    <div className="overflow-x-auto">
      <Table className="text-sm [&_td]:px-3 [&_th]:px-3">
        <TableHeader>
          <TableRow>
            <TableHead>{groupLabel}</TableHead>
            <TableHead>Brand / Region</TableHead>
            <TableHead className="text-right">Sold qty</TableHead>
            <TableHead className="text-right">Sales amount</TableHead>
            <TableHead className="text-right">Issue qty</TableHead>
            <TableHead className="text-right">Issue value</TableHead>
            <TableHead className="text-right">Balance qty</TableHead>
            <TableHead className="text-right">Balance value</TableHead>
            <TableHead className="text-right">Est. margin</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((item, index) => (
            <TableRow key={`${item.name}-${index}`}>
              <TableCell><div className="font-medium">{item.item_name || item.item_code || item.name}</div>{item.item_code && <div className="font-mono text-xs text-text-secondary">{item.item_code}</div>}</TableCell>
              <TableCell><div className="text-xs">{item.brand || "—"}</div><div className="text-xs text-text-secondary">{item.region || "—"}</div></TableCell>
              <TableCell className="text-right tabular-nums">{formatQty(item.sold_qty)}</TableCell>
              <TableCell className="text-right tabular-nums">Nu. {formatNumber(item.sales_amount)}</TableCell>
              <TableCell className="text-right tabular-nums">{formatQty(item.issue_qty)}</TableCell>
              <TableCell className="text-right tabular-nums">Nu. {formatNumber(item.issue_value)}</TableCell>
              <TableCell className="text-right tabular-nums">{formatQty(item.balance_qty)}</TableCell>
              <TableCell className="text-right tabular-nums">Nu. {formatNumber(item.balance_value)}</TableCell>
              <TableCell className={cn("text-right tabular-nums", item.estimated_margin >= 0 ? "text-success" : "text-critical")}>Nu. {formatNumber(item.estimated_margin)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
