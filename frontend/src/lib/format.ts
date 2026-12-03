export type CompanyType = "MANUFACTURER" | "DISTRIBUTOR" | "SUPPLIER" | "DEALER" | "RETAILER";

export const TIER_LABELS: Record<CompanyType, string> = {
  MANUFACTURER: "Manufacturer",
  DISTRIBUTOR: "Distributor",
  SUPPLIER: "Supplier",
  DEALER: "Dealer",
  RETAILER: "Retailer",
};

export function formatMoney(decimalString: string): string {
  const num = Number(decimalString);
  if (Number.isNaN(num)) return decimalString;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
  }).format(num);
}

export function formatUtcTimestamp(iso: string | null | undefined): string {
  if (!iso) return "—";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return dt.toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
}
