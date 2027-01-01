import type { ReactNode } from "react";
import { ValidationField, ValidationForm } from "../components/ValidationForm";
import { flattenValidationErrors } from "../components/validationMessages";
import { useMemo } from "react";
import { addressFields, contactMethods } from "../api/contacts";
import type { ContactAddress, ContactDraft } from "../api/contacts";

export const contactButton = "rounded-md border border-slate-300 px-3 py-2 text-sm font-medium disabled:opacity-50";
export const contactInput = "block w-full rounded-md border border-slate-400 px-3 py-2";

const nameFields = { first_name: "First name", last_name: "Last name", company_name: "Company name" } as const;
const phoneAndEmail = {
  phone_numbers: ["Phone", "tel", 50],
  email_addresses: ["Email", "email", 254],
} as const;
const blankAddress: ContactAddress = { label: "other", line1: "", line2: "", locality: "", region: "", postal_code: "", country: "" };

function Field({ label, field, children }: {
  label: string; field: string; children: Parameters<typeof ValidationField>[0]["children"];
}) {
  return <div><ValidationField label={label} field={field}>{children}</ValidationField></div>;
}

type Collection = "phone_numbers" | "email_addresses" | "postal_addresses";
type Entry = { label: string } & Record<string, string>;

function EntryFields<T extends Entry>({ collection, title, entries, blank, change, children }: {
  collection: Collection;
  title: string;
  entries: T[];
  blank: T;
  change: (entries: T[]) => void;
  children: (entry: T, prefix: string, field: string, update: (field: string, value: string) => void) => ReactNode;
}) {
  const labels = collection === "phone_numbers" ? ["home", "work", "mobile", "other"] : ["home", "work", "other"];
  return (
    <div className="space-y-2">
      {entries.map((entry, index) => {
        const prefix = `contact-${collection}-${index}`;
        const field = `${collection}.${index}`;
        const update = (field: string, value: string) =>
          change(entries.map((item, position) => position === index ? { ...item, [field]: value } : item));
        return (
          <fieldset className="space-y-2 rounded border border-slate-200 p-3" key={prefix}>
            <legend>{title} {index + 1}</legend>
            <Field label="Label" field={`${field}.label`}>
              <select className={contactInput} id={`${prefix}-label`} value={entry.label}
                onChange={(event) => update("label", event.target.value)}>
                {labels.map((label) => <option key={label} value={label}>{label[0].toUpperCase() + label.slice(1)}</option>)}
              </select>
            </Field>
            {children(entry, prefix, field, update)}
            <button className={contactButton} type="button"
              onClick={() => change(entries.filter((_, position) => position !== index))}>
              Remove {title.toLowerCase()} {index + 1}
            </button>
          </fieldset>
        );
      })}
      <button className={contactButton} type="button" disabled={entries.length >= 20}
        onClick={() => change([...entries, blank])}>Add {title.toLowerCase()}</button>
    </div>
  );
}

export function ContactForm({ draft, change, cancel, save, pending, message, errors }: {
  draft: ContactDraft;
  change: (draft: ContactDraft) => void;
  cancel: () => void;
  save: () => void;
  pending: boolean;
  message: string;
  errors: Record<string, unknown>;
}) {
  const set = <K extends keyof ContactDraft>(key: K, value: ContactDraft[K]) => change({ ...draft, [key]: value });
  const validation = useMemo(() => flattenValidationErrors(errors), [errors]);
  return (
    <ValidationForm className="space-y-3" autoComplete="off" noValidate
      feedback={message ? { text: message, tone: "error" } : undefined} fieldErrors={validation}
      onSubmit={(event) => { event.preventDefault(); save(); }}
      actions={<div className="flex flex-wrap gap-2">
        <button className={contactButton} type="submit" disabled={pending}>Save contact</button>
        <button className={contactButton} type="button" onClick={cancel} disabled={pending}>Cancel</button>
      </div>}>
      {pending && <p role="status">Saving contact…</p>}
      <fieldset className="min-w-0 space-y-3" disabled={pending}>
        {Object.entries(nameFields).map(([key, label]) => {
          const name = key as keyof typeof nameFields;
          const id = `contact-${name}`;
          return (
            <Field key={name} label={label} field={name}>
              <input className={contactInput} id={id} maxLength={255} value={draft[name]}
                onChange={(event) => set(name, event.target.value)} />
            </Field>
          );
        })}
        <Field label="Preferred contact method" field="preferred_contact_method">
          <select className={contactInput} id="contact-method" value={draft.preferred_contact_method}
            onChange={(event) => set("preferred_contact_method", event.target.value as ContactDraft["preferred_contact_method"])}>
            {Object.entries(contactMethods).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </Field>
        {(["phone_numbers", "email_addresses"] as const).map((collection) => {
          const [title, type, length] = phoneAndEmail[collection];
          return (
            <EntryFields key={collection} collection={collection} title={title} entries={draft[collection]}
              change={(entries) => set(collection, entries)}
              blank={{ label: "other", value: "" }}>
              {(entry, prefix, key, update) => (
                <Field label={title} field={`${key}.value`}>
                  <input className={contactInput} id={`${prefix}-value`} type={type} maxLength={length} required
                    value={entry.value}
                    onChange={(event) => update("value", event.target.value)} />
                </Field>
              )}
            </EntryFields>
          );
        })}
        <EntryFields collection="postal_addresses" title="Postal address" entries={draft.postal_addresses}
          change={(entries) => set("postal_addresses", entries)}
          blank={blankAddress}>
          {(entry, prefix, key, update) => Object.entries(addressFields).map(([field, [label, length]]) => (
            <Field key={field} label={label} field={`${key}.${field}`}>
              <input className={contactInput} id={`${prefix}-${field}`} maxLength={length} required={field === "line1"}
                value={entry[field as keyof ContactAddress]}
                onChange={(event) => update(field, event.target.value)} />
            </Field>
          ))}
        </EntryFields>
        <Field label="Notes" field="notes">
          <textarea className={contactInput} id="contact-notes" maxLength={2000} value={draft.notes}
            onChange={(event) => set("notes", event.target.value)} />
        </Field>
      </fieldset>
    </ValidationForm>
  );
}
