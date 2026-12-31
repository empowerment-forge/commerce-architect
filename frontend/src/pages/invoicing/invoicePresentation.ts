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
