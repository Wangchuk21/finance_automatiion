import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import type { DataDomain } from "@/components/ui/domain-toggle";
import { useAuth } from "@/context/AuthContext";

export const DOMAIN_STORAGE_KEY = "finance-bt-domain";

const ALL_DOMAINS: DataDomain[] = ["emi", "sales_stock"];

function readInitialDomain(): DataDomain {
  try {
    return localStorage.getItem(DOMAIN_STORAGE_KEY) === "sales_stock"
      ? "sales_stock"
      : "emi";
  } catch {
    return "emi";
  }
}

/** Fallback for older /auth/me responses that omit allowed_domains. */
function domainsForRole(role: string): DataDomain[] {
  if (role === "admin") return ALL_DOMAINS;
  if (role === "sales_stock") return ["sales_stock"];
  return ["emi"];
}

interface DomainContextType {
  /** Active workspace, always one the user is allowed to access. */
  domain: DataDomain;
  /** Workspaces this account may access (admin has both). */
  allowedDomains: DataDomain[];
  /** Only accounts with both workspaces can switch between them. */
  canSwitch: boolean;
  setDomain: (value: DataDomain) => void;
}

const DomainContext = createContext<DomainContextType | null>(null);

export function DomainProvider({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const [storedDomain, setStoredDomain] = useState<DataDomain>(readInitialDomain);

  const allowedKey = user?.allowed_domains?.join(",") || "";
  const allowedDomains: DataDomain[] = React.useMemo(
    () =>
      allowedKey
        ? ALL_DOMAINS.filter((d) => allowedKey.split(",").includes(d))
        : domainsForRole(user?.role ?? ""),
    [allowedKey, user?.role]
  );

  const canSwitch = allowedDomains.length > 1;
  const domain: DataDomain = allowedDomains.includes(storedDomain)
    ? storedDomain
    : allowedDomains[0];

  const setDomain = useCallback(
    (value: DataDomain) => {
      if (!allowedDomains.includes(value)) return;
      setStoredDomain(value);
      try {
        if (value === "emi") localStorage.removeItem(DOMAIN_STORAGE_KEY);
        else localStorage.setItem(DOMAIN_STORAGE_KEY, value);
      } catch {
        // localStorage may be unavailable; the in-memory value still applies.
      }
    },
    [allowedDomains]
  );

  // Clear a persisted workspace the current account cannot access.
  useEffect(() => {
    if (!allowedDomains.includes(storedDomain)) {
      setStoredDomain(allowedDomains[0]);
      try {
        localStorage.removeItem(DOMAIN_STORAGE_KEY);
      } catch {
        // Ignore storage failures.
      }
    }
  }, [allowedDomains, storedDomain]);

  const value = useMemo(
    () => ({ domain, allowedDomains, canSwitch, setDomain }),
    [domain, allowedDomains, canSwitch, setDomain]
  );

  return <DomainContext.Provider value={value}>{children}</DomainContext.Provider>;
}

export function useDomain(): DomainContextType {
  const context = useContext(DomainContext);
  if (!context) {
    throw new Error("useDomain must be used within a DomainProvider");
  }
  return context;
}
