import type { AuthenticatedRequester } from "./client";

export const contactMethods = { unspecified: "Unspecified", text: "Text", email: "Email", voice: "Voice" };

export type ContactEntry = { label: string; value: string };
export const addressFields = {
  line1: ["Address line 1", 255],
  line2: ["Address line 2", 255],
  locality: ["City or locality", 100],
  region: ["State or region", 100],
  postal_code: ["Postal code", 32],
  country: ["Country", 100],
} as const;
export type ContactAddress = { label: string } & Record<keyof typeof addressFields, string>;
export type ContactDraft = {
  first_name: string;
  last_name: string;
  company_name: string;
  preferred_contact_method: keyof typeof contactMethods;
  notes: string;
  phone_numbers: ContactEntry[];
  email_addresses: ContactEntry[];
  postal_addresses: ContactAddress[];
};
export type ContactSummary = Pick<ContactDraft, "first_name" | "last_name" | "company_name"> & {
  id: string;
  display_name: string;
};
export type Contact = ContactSummary & ContactDraft & { created_at: string; updated_at: string };
type ContactPage = { results: ContactSummary[]; page: number; has_more: boolean };

export function contactsApi(request: AuthenticatedRequester, organizationId: number, signal: AbortSignal) {
  const base = `/api/operator/organizations/${organizationId}/contacts/`;
  const options = { signal, acceptJson: true, cache: "no-store" } as const;
  return {
    list: (query: string, page: number) => query.trim()
      ? request<ContactPage>(`${base}search/`, { ...options, method: "POST", body: { query, page } })
      : request<ContactPage>(`${base}?page=${page}`, options),
    detail: (id: string) => request<Contact>(`${base}${id}/`, options),
    save: (contact: Contact | undefined, draft: ContactDraft) => {
      if (!contact) return request<Contact>(base, { ...options, method: "POST", body: draft });
      const url = `${base}${contact.id}/`;
      const changes = (Object.keys(draft) as (keyof ContactDraft)[]).filter(
        (field) => JSON.stringify(draft[field]) !== JSON.stringify(contact[field]),
      );
      if (!changes.length) return request<Contact>(url, options);
      const body = Object.fromEntries(changes.map((field) => [field, draft[field]]));
      return request<Contact>(url, { ...options, method: "PATCH", body });
    },
    remove: (id: string) => request<null>(`${base}${id}/`, { ...options, method: "DELETE", expectedStatus: 204 }),
  };
}
