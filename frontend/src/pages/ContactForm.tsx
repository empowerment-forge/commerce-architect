import type { ReactNode } from "react";
import { Feedback } from "../components/Feedback";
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

function errorMessages(value: unknown): string {
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.filter((item) => typeof item === "string").join(" ");
  if (value && typeof value === "object" && "non_field_errors" in value) return errorMessages(value.non_field_errors);
  return "";
}

function Field({ id, label, error, children }: {
  id: string; label: string; error?: unknown; children: ReactNode;
}) {
  const message = errorMessages(error);
  return (
    <div>
      <label className="block text-sm font-medium" htmlFor={id}>{label}</label>
      {children}
      {message && <Feedback tone="error" announce={false} id={`${id}-error`}>{message}</Feedback>}
    </div>
  );
}

function errorProps(id: string, error: unknown) {
  return errorMessages(error) ? { "aria-invalid": true as const, "aria-describedby": `${id}-error` } : {};
}

type Collection = "phone_numbers" | "email_addresses" | "postal_addresses";
type Entry = { label: string } & Record<string, string>;

function EntryFields<T extends Entry>({ collection, title, entries, blank, change, errors, children }: {
  collection: Collection;
  title: string;
  entries: T[];
  blank: T;
  change: (entries: T[]) => void;
  errors: unknown;
  children: (entry: T, prefix: string, errors: Record<string, unknown>, update: (field: string, value: string) => void) => ReactNode;
}) {
  const labels = collection === "phone_numbers" ? ["home", "work", "mobile", "other"] : ["home", "work", "other"];
  return (
    <div className="space-y-2">
      {entries.map((entry, index) => {
        const prefix = `contact-${collection}-${index}`;
        const rawError: unknown = Array.isArray(errors) ? errors[index] : undefined;
        const itemErrors = rawError && typeof rawError === "object" ? rawError as Record<string, unknown> : {};
        const update = (field: string, value: string) =>
          change(entries.map((item, position) => position === index ? { ...item, [field]: value } : item));
        return (
          <fieldset className="space-y-2 rounded border border-slate-200 p-3" key={prefix}>
            <legend>{title} {index + 1}</legend>
            {errorMessages(rawError) && <Feedback tone="error" announce={false}>{errorMessages(rawError)}</Feedback>}
            <Field id={`${prefix}-label`} label="Label" error={itemErrors.label}>
              <select className={contactInput} id={`${prefix}-label`} value={entry.label}
                {...errorProps(`${prefix}-label`, itemErrors.label)} onChange={(event) => update("label", event.target.value)}>
                {labels.map((label) => <option key={label} value={label}>{label[0].toUpperCase() + label.slice(1)}</option>)}
              </select>
            </Field>
            {children(entry, prefix, itemErrors, update)}
            <button className={contactButton} type="button"
              onClick={() => change(entries.filter((_, position) => position !== index))}>
              Remove {title.toLowerCase()} {index + 1}
            </button>
          </fieldset>
        );
      })}
      {errorMessages(errors) && <Feedback tone="error" announce={false}>{errorMessages(errors)}</Feedback>}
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
  return (
    <form className="space-y-3" autoComplete="off" noValidate onSubmit={(event) => { event.preventDefault(); save(); }}>
      <fieldset className="min-w-0 space-y-3" disabled={pending}>
        {Object.entries(nameFields).map(([key, label]) => {
          const name = key as keyof typeof nameFields;
          const id = `contact-${name}`;
          return (
            <Field key={name} id={id} label={label} error={errors[name]}>
              <input className={contactInput} id={id} maxLength={255} value={draft[name]}
                {...errorProps(id, errors[name])} onChange={(event) => set(name, event.target.value)} />
            </Field>
          );
        })}
        <Field id="contact-method" label="Preferred contact method" error={errors.preferred_contact_method}>
          <select className={contactInput} id="contact-method" value={draft.preferred_contact_method}
            {...errorProps("contact-method", errors.preferred_contact_method)}
            onChange={(event) => set("preferred_contact_method", event.target.value as ContactDraft["preferred_contact_method"])}>
            {Object.entries(contactMethods).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </Field>
        {(["phone_numbers", "email_addresses"] as const).map((collection) => {
          const [title, type, length] = phoneAndEmail[collection];
          return (
            <EntryFields key={collection} collection={collection} title={title} entries={draft[collection]}
              change={(entries) => set(collection, entries)}
              blank={{ label: "other", value: "" }} errors={errors[collection]}>
              {(entry, prefix, itemErrors, update) => (
                <Field id={`${prefix}-value`} label={title} error={itemErrors.value}>
                  <input className={contactInput} id={`${prefix}-value`} type={type} maxLength={length} required
                    value={entry.value} {...errorProps(`${prefix}-value`, itemErrors.value)}
                    onChange={(event) => update("value", event.target.value)} />
                </Field>
              )}
            </EntryFields>
          );
        })}
        <EntryFields collection="postal_addresses" title="Postal address" entries={draft.postal_addresses}
          change={(entries) => set("postal_addresses", entries)}
          blank={blankAddress} errors={errors.postal_addresses}>
          {(entry, prefix, itemErrors, update) => Object.entries(addressFields).map(([field, [label, length]]) => (
            <Field key={field} id={`${prefix}-${field}`} label={label} error={itemErrors[field]}>
              <input className={contactInput} id={`${prefix}-${field}`} maxLength={length} required={field === "line1"}
                value={entry[field as keyof ContactAddress]} {...errorProps(`${prefix}-${field}`, itemErrors[field])}
                onChange={(event) => update(field, event.target.value)} />
            </Field>
          ))}
        </EntryFields>
        <Field id="contact-notes" label="Notes" error={errors.notes}>
          <textarea className={contactInput} id="contact-notes" maxLength={2000} value={draft.notes}
            {...errorProps("contact-notes", errors.notes)} onChange={(event) => set("notes", event.target.value)} />
        </Field>
        <div className="flex flex-wrap gap-2">
          <button className={contactButton} type="submit">Save contact</button>
          <button className={contactButton} type="button" onClick={cancel}>Cancel</button>
        </div>
      </fieldset>
      {pending && <p role="status">Saving contact…</p>}
      {message && <Feedback tone="error">{message} {errorMessages(errors.non_field_errors)}</Feedback>}
    </form>
  );
}
