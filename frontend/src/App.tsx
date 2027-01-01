import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { Toaster } from "@/components/ui/toaster";
import { TooltipProvider } from "@/components/ui/tooltip";
import { AuthProvider } from "@/context/AuthContext";
import { DomainProvider } from "@/context/DomainContext";
import { AsOfProvider } from "@/context/AsOfContext";
import { RouteGuard, PublicOnlyGuard } from "@/components/auth/RouteGuard";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { AppLayout } from "@/components/layout/AppLayout";
import { Dashboard } from "@/pages/Dashboard";
import { UploadPage } from "@/pages/UploadPage";
import { ReportsPage } from "@/pages/ReportsPage";
import { ContractsPage } from "@/pages/ContractsPage";
import { RemindersPage } from "@/pages/RemindersPage";
import { CreditCheckPage } from "@/pages/CreditCheckPage";
import { SettingsPage } from "@/pages/SettingsPage";
import { LoginPage } from "@/pages/LoginPage";
import { SetPasswordPage } from "@/pages/SetPasswordPage";

const EMI_ROLES = ["admin", "finance_uploader", "viewer", "finance_due"];
const SALES_STOCK_ROLES = ["admin", "sales_stock"];
const UPLOAD_ROLES = ["admin", "finance_uploader", "finance_due", "sales_stock"];

function AppRoutes() {
  return (
    <Routes>
      {/* Public routes */}
      <Route
        path="/login"
        element={
          <PublicOnlyGuard>
            <LoginPage />
          </PublicOnlyGuard>
        }
      />
      <Route path="/set-password" element={<SetPasswordPage />} />

      {/* Protected app routes */}
      <Route element={<RouteGuard />}>
        <Route path="/" element={<AppLayout />}>
          <Route index element={<Dashboard />} />
          <Route
            path="uploads"
            element={
              <RouteGuard allowedRoles={UPLOAD_ROLES}>
                <UploadPage />
              </RouteGuard>
            }
          />
          <Route
            path="sales-dashboard"
            element={
              <RouteGuard allowedRoles={SALES_STOCK_ROLES}>
                <Dashboard />
              </RouteGuard>
            }
          />
          <Route path="reports" element={<ReportsPage />} />
          <Route
            path="contracts"
            element={
              <RouteGuard allowedRoles={EMI_ROLES}>
                <ContractsPage />
              </RouteGuard>
            }
          />
          <Route
            path="reminders"
            element={
              <RouteGuard allowedRoles={["admin", "finance_uploader", "finance_due"]}>
                <RemindersPage />
              </RouteGuard>
            }
          />
          <Route
            path="credit-check"
            element={
              <RouteGuard allowedRoles={EMI_ROLES}>
                <CreditCheckPage />
              </RouteGuard>
            }
          />
          <Route
            path="settings"
            element={
              <RouteGuard allowedRoles={["admin"]}>
                <SettingsPage />
              </RouteGuard>
            }
          />
        </Route>
      </Route>

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <DomainProvider>
          <AsOfProvider>
            <TooltipProvider>
              <ErrorBoundary>
                <AppRoutes />
              </ErrorBoundary>
              <Toaster />
            </TooltipProvider>
          </AsOfProvider>
        </DomainProvider>
      </AuthProvider>
    </BrowserRouter>
  );
}

export default App;
