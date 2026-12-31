import { useEffect, useEffectEvent, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import type { AuthenticatedRequester } from "../../api/client";
import { contactsApi } from "../../api/contacts";
import type { Contact, ContactDraft } from "../../api/contacts";
import type { BillTo } from "../../api/invoices";
import { ContactForm, contactButton as button, contactInput as input } from "../ContactForm";
import { combineBillingName } from "./billingName";
import type { BillingName } from "./billingName";
import { Feedback } from "../../components/Feedback";
import { Field } from "./InvoiceFields";

type Props = {
  organizationId: number;
  request: AuthenticatedRequester;
  onAccessError: (error: unknown) => boolean;
};

type ContactPage = Awaited<ReturnType<ReturnType<typeof contactsApi>["list"]>>;
type Choice = { phone: string; email: string; address: string };

function choiceFor(contact: Contact): Choice {
  return {
    phone: contact.phone_numbers.length === 1 ? "0" : "",
    email: contact.email_addresses.length === 1 ? "0" : "",
    address: contact.postal_addresses.length === 1 ? "0" : "",
  };
}

function billingFrom(contact: Contact, choices: Choice): BillTo {
  const selected = contact.postal_addresses[Number.parseInt(choices.address, 10)];
  const address = selected && {
    line1: selected.line1, line2: selected.line2, locality: selected.locality,
    region: selected.region, postal_code: selected.postal_code, country: selected.country,
  };
  return {
    name: combineBillingName(contact),
    company_name: contact.company_name,
    phone: contact.phone_numbers[Number.parseInt(choices.phone, 10)]?.value ?? "",
    email: contact.email_addresses[Number.parseInt(choices.email, 10)]?.value ?? "",
    address: address ?? {},
  };
}

export function InvoiceContactPicker({ organizationId, request, onAccessError, apply, close }: Props & {
  apply: (billTo: BillTo, names: BillingName) => void; close: () => void;
}) {
  const [filters, setFilters] = useState({ query: "", page: 1 });
  const [inputValue, setInputValue] = useState("");
  const [loaded, setLoaded] = useState<{ filters: typeof filters; page: ContactPage | null }>();
  const [contact, setContact] = useState<Contact>();
  const [choices, setChoices] = useState<Choice>();
  const [notice, setNotice] = useState("");
  const selection = useRef<AbortController | null>(null);
  const [selecting, setSelecting] = useState(false);
  const accessError = useEffectEvent(onAccessError);
  useEffect(() => () => selection.current?.abort(), []);
  useEffect(() => {
    const controller = new AbortController();
    contactsApi(request, organizationId, controller.signal).list(filters.query, filters.page).then(
      (page) => { if (!controller.signal.aborted) setLoaded({ filters, page }); },
      (error: unknown) => {
        if (!controller.signal.aborted && !accessError(error)) setLoaded({ filters, page: null });
      },
    );
    return () => controller.abort();
  }, [filters, request, organizationId]);

  async function select(id: string) {
    if (selection.current) return;
    const controller = new AbortController();
    selection.current = controller;
    setNotice("");
    setSelecting(true);
    try {
      const result = await contactsApi(request, organizationId, controller.signal).detail(id);
      if (controller.signal.aborted) return;
      setContact(result);
      setChoices(choiceFor(result));
    } catch (error) {
      if (!controller.signal.aborted && !onAccessError(error)) setNotice("Could not open that contact.");
    } finally {
      if (!controller.signal.aborted) {
        selection.current = null;
        setSelecting(false);
      }
    }
  }

  const result = loaded?.filters === filters ? loaded.page : undefined;
  return (
    <section className="space-y-3 rounded border p-3" aria-label="Choose billing contact">
      {contact && choices ? (
        <>
          <h4 className="break-words font-medium">{contact.display_name}</h4>
          {(["address", "phone", "email"] as const).map((channel) => {
            const entries = channel === "address" ? contact.postal_addresses.map(
              (entry) => ({ label: entry.label, value: [entry.line1, entry.locality, entry.country].filter(Boolean).join(", ") }),
            ) : channel === "phone" ? contact.phone_numbers : contact.email_addresses;
            return entries.length > 0 && <Field key={channel} label={`Contact ${channel}`}>
              <select className={input} value={choices[channel]}
                onChange={(event) => setChoices({ ...choices, [channel]: event.target.value })}>
                <option value="">Leave blank</option>
                {entries.map((entry, index) => <option key={index} value={index}>{entry.label} · {entry.value}</option>)}
              </select>
            </Field>;
          })}
          <button className={button} type="button" onClick={() => apply(billingFrom(contact, choices), { first_name: contact.first_name, last_name: contact.last_name })}>Use billing details</button>
          <button className={button} type="button" onClick={() => setContact(undefined)}>Choose another contact</button>
        </>
      ) : (
        <>
          <div className="flex flex-wrap items-end gap-2">
            <Field label="Find a contact"><input className={input} value={inputValue} maxLength={255}
              onChange={(event) => setInputValue(event.target.value)} onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  setFilters({ query: inputValue, page: 1 });
                }
              }} /></Field>
            <button className={button} type="button" disabled={selecting}
              onClick={() => setFilters({ query: inputValue, page: 1 })}>Search contacts</button>
          </div>
          {result === undefined && <p role="status">Loading contacts…</p>}
          {result === null && <>
            <Feedback tone="error">Could not load contacts.</Feedback>
            <button className={button} type="button" onClick={() => setFilters({ ...filters })}>Retry contacts</button>
          </>}
          {result && <>
            {result.results.length === 0 && <p>No matching contacts.</p>}
            <ul className="space-y-1">
              {result.results.map((item) => <li key={item.id}><button className={button} type="button" disabled={selecting}
                onClick={() => void select(item.id)}>{item.display_name}</button></li>)}
            </ul>
            <div className="flex flex-wrap gap-2">
              {filters.page > 1 && <button className={button} type="button" disabled={selecting}
                onClick={() => setFilters({ ...filters, page: filters.page - 1 })}>Previous contacts</button>}
              {result.has_more && <button className={button} type="button" disabled={selecting}
                onClick={() => setFilters({ ...filters, page: filters.page + 1 })}>More contacts</button>}
            </div>
          </>}
        </>
      )}
      <button className={button} type="button" onClick={close}>Close contact picker</button>
      {notice && <Feedback tone="error">{notice}</Feedback>}
    </section>
  );
}

function contactDraft(billing: BillTo, names: BillingName): ContactDraft {
  const address = billing.address;
  return {
    ...names,
    company_name: billing.company_name ?? "",
    preferred_contact_method: "unspecified",
    notes: "",
    phone_numbers: billing.phone?.trim() ? [{ label: "other", value: billing.phone }] : [],
    email_addresses: billing.email?.trim() ? [{ label: "other", value: billing.email }] : [],
    postal_addresses: address && Object.values(address).some((value) => value.trim()) ? [{
      label: "other", line1: address.line1 ?? "", line2: address.line2 ?? "", locality: address.locality ?? "",
      region: address.region ?? "", postal_code: address.postal_code ?? "", country: address.country ?? "",
    }] : [],
  };
}

export function SaveBillingContact({ organizationId, request, onAccessError, billing, names, close }: Props & {
  billing: BillTo; names: BillingName; close: (saved: boolean) => void;
}) {
  const [draft, setDraft] = useState(() => contactDraft(billing, names));
  const [feedback, setFeedback] = useState<{ message: string; errors: Record<string, unknown> }>({ message: "", errors: {} });
  const pending = useRef<AbortController | null>(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => () => pending.current?.abort(), []);

  async function save() {
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setSaving(true);
    setFeedback({ message: "", errors: {} });
    try {
      await contactsApi(request, organizationId, controller.signal).save(undefined, draft);
      if (!controller.signal.aborted) close(true);
    } catch (error) {
      if (controller.signal.aborted || onAccessError(error)) return;
      const errors = error instanceof ApiError ? error.body.errors : undefined;
      setFeedback({
        message: "The contact could not be saved. Your invoice draft is still available.",
        errors: errors && typeof errors === "object" ? errors as Record<string, unknown> : {},
      });
    } finally {
      if (!controller.signal.aborted) {
        pending.current = null;
        setSaving(false);
      }
    }
  }
  return (
    <section className="space-y-2 rounded border p-3" aria-label="Save to Contacts">
      <h4 className="font-medium">Save to Contacts</h4>
      <p>Confirm the first and last names and the labels for each contact entry.</p>
      <ContactForm draft={draft} change={setDraft} pending={saving} cancel={() => close(false)}
        save={() => void save()} {...feedback} />
    </section>
  );
}
