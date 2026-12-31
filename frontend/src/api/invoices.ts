import type { AuthenticatedRequester } from "./client";
import type { ContactAddress } from "./contacts";

export type Address = Omit<ContactAddress, "label">;
type Party = { address?: Partial<Address>; phone?: string; email?: string };
export type Letterhead = Party & { business_name?: string };
export type BillTo = Party & { name?: string; company_name?: string };
export type Terms =
  | { kind: "due_on_receipt" }
  | { kind: "net_days"; days?: number }
  | { kind: "fixed_date"; date?: string | null };
export type Line = { description: string; quantity: string; unit_price: string };
export type Adjustment = { mode: "fixed" | "percentage"; value: string };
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
export type Invoice = Omit<InvoiceFields, "lines" | "discount" | "tax"> & InvoiceSummary & {
  revision: number;
  has_graphic: boolean;
  lines: (Line & { extended_amount: string })[];
  discount: Adjustment & { amount: string };
  tax: Adjustment & { amount: string };
  subtotal: string;
  discounted_subtotal: string;
  last_email_attempt: EmailAttempt | null;
  created_at: string;
  updated_at: string;
  issued_at: string | null;
  voided_at: string | null;
};
export type InvoicePage = { results: InvoiceSummary[]; page: number; has_more: boolean };
export type InvoiceSettings = {
  letterhead: Letterhead;
  starting_number: number;
  starting_number_locked: boolean;
  has_graphic: boolean;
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
    saveSettings: (body: { letterhead: Letterhead; starting_number?: number }) => patch<InvoiceSettings>("settings/", body),
    uploadGraphic: (graphic: File) => {
      const body = new FormData();
      body.set("graphic", graphic);
      return post<InvoiceSettings>("settings/graphic/", body);
    },
    removeGraphic: () => remove("settings/graphic/"),
  };
}
