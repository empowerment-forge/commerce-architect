import type { TaxRateSnapshot } from "../../api/invoices";

export function invoiceNumber(number: number) {
  return String(number).padStart(6, "0");
}

export function invoiceSearch(query: string) {
  return /^0[0-9]{5}$/.test(query) ? query.replace(/^0+(?=[0-9])/, "") : query;
}

export function fixedAdjustmentValue(value: string): string {
  const parts = /^([0-9]+)(?:\.([0-9]{1,4}))?$/.exec(value);
  if (!parts) return value;
  const [, whole, fraction = ""] = parts;
  const cents = BigInt(whole) * 100n + BigInt(fraction.slice(0, 2).padEnd(2, "0"));
  const rounded = cents + (fraction.charAt(2) >= "5" ? 1n : 0n);
  return `${rounded / 100n}.${String(rounded % 100n).padStart(2, "0")}`;
}

// Format decimal strings without floating-point conversion or rounding saved precision.
export function displayDecimal(value: string, places: number, maximumPlaces?: number) {
  const parts = /^([0-9]+)(?:\.([0-9]+))?$/.exec(value);
  if (!parts) return value;
  const [, whole, fraction = ""] = parts;
  if (maximumPlaces !== undefined && fraction.length > maximumPlaces) return value;
  const significant = fraction.replace(/0+$/, "").padEnd(places, "0");
  return significant ? `${whole}.${significant}` : whole;
}

export function invoiceMoney(value: string) {
  return `$${displayDecimal(value, 2).replace(/\B(?=(\d{3})+\.)/g, ",")}`;
}

export const ratePattern = "[0-9]+(\\.[0-9]{1,2})?";

export function taxRateLabel(profile: TaxRateSnapshot) {
  const jurisdiction = [profile.country, profile.region, profile.locality].filter(Boolean).join(" / ");
  return `${profile.name} · ${displayDecimal(profile.rate, 2)}%${jurisdiction ? ` · ${jurisdiction}` : ""}`;
}
