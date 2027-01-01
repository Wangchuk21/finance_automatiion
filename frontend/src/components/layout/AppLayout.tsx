"use client";

import * as React from "react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import { Sidebar } from "./Sidebar";
import { Header } from "./Header";
import { useAsOf } from "@/context/AsOfContext";
import { useDomain } from "@/context/DomainContext";
import { cn } from "@/lib/utils";

const SALES_STOCK_PATHS = ["/", "/sales-dashboard", "/reports", "/uploads", "/settings"];

export function AppLayout() {
  const [sidebarCollapsed, setSidebarCollapsed] = React.useState(false);
  const { asOf } = useAsOf();
  const { domain } = useDomain();
  const location = useLocation();
  const navigate = useNavigate();

  // Keep direct URLs consistent with the selected workspace.
  React.useEffect(() => {
    if (domain === "sales_stock" && !SALES_STOCK_PATHS.includes(location.pathname)) {
      navigate("/", { replace: true });
    }
  }, [domain, location.pathname, navigate]);

  return (
    <div className="min-h-screen bg-background">
      <Sidebar collapsed={sidebarCollapsed} onToggle={() => setSidebarCollapsed(!sidebarCollapsed)} />
      <div
        className={cn(
          "transition-all duration-200 min-h-screen",
          sidebarCollapsed ? "lg:ml-16" : "lg:ml-64"
        )}
      >
        <Header onMenuClick={() => setSidebarCollapsed(!sidebarCollapsed)} />
        <main className="w-full p-6">
          {/* Remount the page whenever the workspace or cutoff changes so every
              API call, drill-down and detail panel reloads with fresh state. */}
          <Outlet key={`${domain}-${asOf || "latest"}`} />
        </main>
      </div>
    </div>
  );
}