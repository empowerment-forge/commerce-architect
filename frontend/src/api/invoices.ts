import type { AuthenticatedRequester } from "./client";
import type { ContactAddress } from "./contacts";
import type { ProductType } from "./operatorProducts";

export type Address = Omit<ContactAddress, "label">;
type Party = { address?: Partial<Address>; phone?: string; email?: string };
export type Letterhead = Party & { business_name?: string };
export type BillTo = Party & { name?: string; company_name?: string };
export type Terms =
  | { kind: "due_on_receipt" }
  | { kind: "net_days"; days?: number }
  | { kind: "fixed_date"; date?: string | null };
export type Adjustment = { mode: "fixed" | "percentage"; value: string };
export type Line = { description: string; quantity: string; unit_price: string; taxable?: boolean; discount: Adjustment };
export type TaxRateSnapshot = { name: string; rate: string; country: string; region: string; locality: string };
export type TaxRateInput = TaxRateSnapshot & { note: string };
export type TaxRate = TaxRateInput & { id: string; archived: boolean; created_at: string; updated_at: string };
export type TaxRatePage = { results: TaxRate[]; page: number; has_more: boolean; default_line_taxable: boolean };
export const invoiceStatuses = { draft: "Draft", issued: "Issued", void: "Void" } as const;
export type InvoiceStatus = keyof typeof invoiceStatuses;
export type InvoiceFields = {
  invoice_date: string | null;
  reference_number: string;
  letterhead: Letterhead;
  bill_to: BillTo;
  terms: Terms;
  lines: Line[];
  discount: Adjustment;
  tax: Adjustment;
  tax_profile_id?: string | null;
  confirm_taxability_review?: boolean;
  notes: string;
  payment_instructions: string;
  graphic_action?: "use_current" | "remove";
};
export type InvoiceSummary = {
  id: string;
  number: number | null;
  status: InvoiceStatus;
  invoice_date: string | null;
  due_date: string | null;
  reference_number: string;
  bill_to_display_name: string;
  currency: "USD";
  total_due: string;
};
export type EmailAttempt = {
  operation_id: string;
  status: "pending" | "submitted" | "failed" | "unknown";
  requested_at: string;
  resolved_at: string | null;
};
export type EmailOperation = { operation_id: string; recipient: string };
export type Invoice = Omit<InvoiceFields, "lines" | "discount" | "tax" | "confirm_taxability_review"> & InvoiceSummary & {
  revision: number;
  has_graphic: boolean;
  lines: (Omit<Line, "taxable" | "discount"> & {
    taxable: boolean | null; extended_amount: string; net_extended_amount: string; discount: Adjustment & { amount: string };
  })[];
  discount: Adjustment & { amount: string };
  tax: Adjustment & { amount: string };
  tax_profile_id: string | null;
  tax_profile: TaxRateSnapshot | null;
  taxability_review_required: boolean;
  taxable_subtotal: string | null;
  nontaxable_subtotal: string | null;
  taxable_discount: string | null;
  discounted_taxable_subtotal: string | null;
  subtotal: string;
  line_discount_total: string;
  net_subtotal: string;
  taxable_net_subtotal: string | null;
  nontaxable_net_subtotal: string | null;
  discounted_subtotal: string;
  last_email_attempt: EmailAttempt | null;
  created_at: string;
  updated_at: string;
  issued_at: string | null;
  voided_at: string | null;
};
export type InvoiceCatalogItem = { name: string; sku: string; product_type: ProductType; price: string };
export type InvoiceCatalogPage = { results: InvoiceCatalogItem[]; page: number; has_more: boolean };
export type InvoicePage = { results: InvoiceSummary[]; page: number; has_more: boolean };
export type InvoiceSettings = {
  letterhead: Letterhead;
  starting_number: number;
  starting_number_locked: boolean;
  has_graphic: boolean;
  default_line_taxable: boolean;
  default_tax_profile_id: string | null;
};

export function invoiceApi(request: AuthenticatedRequester, organizationId: number, signal: AbortSignal) {
  const base = `/api/operator/organizations/${organizationId}/invoices/`;
  const options = { signal, acceptJson: true, cache: "no-store" } as const;
  const post = <T>(path: string, body: unknown) =>
    request<T>(base + path, { ...options, method: "POST", body });
  const patch = <T>(path: string, body: unknown) =>
    request<T>(base + path, { ...options, method: "PATCH", body });
  const remove = (path: string) =>
    request<null>(base + path, { ...options, method: "DELETE", expectedStatus: 204 });
  return {
    searchCatalog: (query: string, page: number) => post<InvoiceCatalogPage>("catalog/search/", { query, page }),
    list: (query: string, page: number, status: InvoiceStatus | "") =>
      query.trim()
        ? post<InvoicePage>("search/", { query, page, ...(status && { status }) })
        : request<InvoicePage>(`${base}?page=${page}${status ? `&status=${status}` : ""}`, options),
    detail: (id: string) => request<Invoice>(`${base}${id}/`, options),
    create: async () => post<Invoice>("", {}),
    save: (invoice: Invoice, changes: Partial<InvoiceFields>) =>
      patch<Invoice>(`${invoice.id}/`, { ...changes, revision: invoice.revision }),
    remove: (invoice: Invoice) => remove(`${invoice.id}/?revision=${invoice.revision}`),
    issue: (invoice: Invoice) => post<Invoice>(`${invoice.id}/issue/`, { revision: invoice.revision }),
    void: (invoice: Invoice) => post<Invoice>(`${invoice.id}/void/`, {}),
    duplicate: (invoice: Invoice) => post<Invoice>(`${invoice.id}/duplicate/`, {}),
    email: (invoice: Invoice, operation: EmailOperation) => post<EmailAttempt>(`${invoice.id}/email/`, operation),
    pdf: (invoice: Invoice, mode: "preview" | "download" | "original") => {
      const path = mode === "original" ? "original/" : invoice.status === "draft" ? "draft/" : "";
      const params = new URLSearchParams();
      if (invoice.status === "draft") params.set("revision", String(invoice.revision));
      if (mode === "download") params.set("download", "1");
      return request<Blob>(`${base}${invoice.id}/pdf/${path}${params.size ? `?${params}` : ""}`, { ...options, binary: true });
    },
    settings: () => request<InvoiceSettings>(`${base}settings/`, options),
    saveSettings: (body: Partial<Pick<InvoiceSettings, "letterhead" | "starting_number" | "default_line_taxable" | "default_tax_profile_id">>) =>
      patch<InvoiceSettings>("settings/", body),
    taxRates: (page: number, scope: "active" | "all") =>
      request<TaxRatePage>(`${base}tax-rates/?page=${page}&scope=${scope}`, options),
    createTaxRate: (data: TaxRateInput) => post<TaxRate>("tax-rates/", data),
    updateTaxRate: (id: string, data: TaxRateInput) => patch<TaxRate>(`tax-rates/${id}/`, data),
    archiveTaxRate: (id: string) => post<TaxRate>(`tax-rates/${id}/archive/`, {}),
    uploadGraphic: (graphic: File) => {
      const body = new FormData();
      body.set("graphic", graphic);
      return post<InvoiceSettings>("settings/graphic/", body);
    },
    removeGraphic: () => remove("settings/graphic/"),
  };
}
