import { useEffect, useEffectEvent, useRef, useState } from "react";
import { Feedback } from "../components/Feedback";

import { ApiError, SessionExpiredError } from "../api/client";
import type { AuthenticatedRequester } from "../api/client";
import { addressFields, contactMethods, contactsApi } from "../api/contacts";
import type { Contact, ContactDraft } from "../api/contacts";
import { ContactForm, contactButton, contactInput } from "./ContactForm";

type Page = Awaited<ReturnType<ReturnType<typeof contactsApi>["list"]>>;
type Location = { kind: "list" } | { kind: "open"; id: string } | { kind: "detail"; contact: Contact }
  | { kind: "form"; contact?: Contact };
type ReadResult = { target: Location; query: string; page: number; data: Page | Contact | null };

function contactDraft(contact?: Contact): ContactDraft {
  return {
    first_name: contact?.first_name ?? "",
    last_name: contact?.last_name ?? "",
    company_name: contact?.company_name ?? "",
    preferred_contact_method: contact?.preferred_contact_method ?? "unspecified",
    notes: contact?.notes ?? "",
    phone_numbers: contact?.phone_numbers ?? [],
    email_addresses: contact?.email_addresses ?? [],
    postal_addresses: contact?.postal_addresses ?? [],
  };
}

function ContactDetails({ contact }: { contact: Contact }) {
  const fields = [
    ["First name", contact.first_name], ["Last name", contact.last_name], ["Company name", contact.company_name],
    ["Preferred contact method", contactMethods[contact.preferred_contact_method]],
    ...contact.phone_numbers.map(({ label, value }) => [`Phone · ${label}`, value]),
    ...contact.email_addresses.map(({ label, value }) => [`Email · ${label}`, value]),
    ...contact.postal_addresses.map(({ label, ...address }) => [
      `Postal address · ${label}`, Object.keys(addressFields).map((key) => address[key as keyof typeof address]).filter(Boolean).join("\n"),
    ]),
    ["Notes", contact.notes],
  ];
  return (
    <dl className="space-y-3">
      {fields.map(([label, value], index) => value && (
        <div key={index}>
          <dt className="text-sm font-medium capitalize">{label}</dt>
          <dd className="whitespace-pre-wrap break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function ContactsArea({ organizationId, permissions, request, onAuthorizationLost, onSignInAgain }: {
  organizationId: number;
  permissions: string[];
  request: AuthenticatedRequester;
  onAuthorizationLost: () => void;
  onSignInAgain: () => void;
}) {
  const canEdit = permissions.includes("contacts.edit");
  const canDelete = permissions.includes("contacts.delete");
  const [location, setLocation] = useState<Location>({ kind: "list" });
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [result, setResult] = useState<ReadResult | null>(null);
  const [draft, setDraft] = useState<ContactDraft>(() => contactDraft());
  const [confirm, setConfirm] = useState(false);
  const [pending, setPending] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [notice, setNotice] = useState<{ text: string; error?: boolean }>();
  const [errors, setErrors] = useState<Record<string, unknown>>({});
  const mutation = useRef<AbortController | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);

  const go = (target: Location) => {
    setLocation(target);
    setConfirm(false);
    setFeedback("");
    setNotice(undefined);
    setErrors({});
  };
  const unavailable = () => {
    go({ kind: "list" });
    setNotice({ text: "This contact is unavailable.", error: true });
  };
  const handleAccessError = (error: unknown) => {
    if (error instanceof SessionExpiredError) return true;
    if (error instanceof ApiError && error.status === 401) {
      onSignInAgain();
      return true;
    }
    if (error instanceof ApiError && error.status === 403 && error.body.code === "operator_not_authorized") {
      onAuthorizationLost();
      return true;
    }
    return false;
  };
  const handleReadError = useEffectEvent((error: unknown, target: Location, search: string, number: number) => {
    if (handleAccessError(error)) return;
    if (target.kind === "open" && error instanceof ApiError && error.status === 404) {
      unavailable();
      return;
    }
    setResult({ target, query: search, page: number, data: null });
  });

  useEffect(() => () => mutation.current?.abort(), []);
  useEffect(() => {
    heading.current?.focus();
  }, [location]);

  useEffect(() => {
    if (location.kind !== "list" && location.kind !== "open") return;
    const controller = new AbortController();
    const api = contactsApi(request, organizationId, controller.signal);
    const load = () => {
      const operation = location.kind === "open" ? api.detail(location.id) : api.list(query, page);
      operation.then(
        (data) => {
          if (!controller.signal.aborted) setResult({ target: location, query, page, data });
        },
        (error: unknown) => {
          if (!controller.signal.aborted) handleReadError(error, location, query, page);
        },
      );
    };
    const timer = query.trim() && location.kind === "list" ? window.setTimeout(load, 200) : undefined;
    if (timer === undefined) load();
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [location, organizationId, page, query, request]);

  async function write(action: "save" | "delete") {
    if (mutation.current || (action === "save" && (!canEdit || location.kind !== "form"))
      || (action === "delete" && (!canDelete || !confirm || location.kind !== "detail"))) return;

    const contact = location.kind === "form" || location.kind === "detail" ? location.contact : undefined;
    const controller = new AbortController();
    mutation.current = controller;
    const api = contactsApi(request, organizationId, controller.signal);
    setPending(true);
    setFeedback("");
    setErrors({});
    try {
      if (action === "delete" && contact) {
        await api.remove(contact.id);
        if (controller.signal.aborted) return;
        go({ kind: "list" });
        setNotice({ text: "Contact deleted." });
      } else {
        const saved = await api.save(contact, draft);
        if (controller.signal.aborted) return;
        go({ kind: "detail", contact: saved });
        setNotice({ text: "Contact saved." });
      }
      setDraft(contactDraft());
    } catch (error) {
      if (controller.signal.aborted || handleAccessError(error)) return;
      if (error instanceof ApiError && error.status === 404) {
        unavailable();
      } else if (action === "save" && error instanceof ApiError && error.status === 400) {
        const fields = error.body.errors;
        if (fields && typeof fields === "object" && !Array.isArray(fields)) setErrors(fields as Record<string, unknown>);
        setFeedback("Check the contact fields and try again.");
      } else {
        setFeedback(action === "delete" ? "Contact could not be deleted. Try again." : "Contact could not be saved. Try again.");
      }
    } finally {
      if (!controller.signal.aborted) {
        mutation.current = null;
        setPending(false);
      }
    }
  }

  const current = result?.target === location && result.query === query && result.page === page ? result : null;
  const contact = location.kind === "detail" ? location.contact
    : current?.data && "display_name" in current.data ? current.data : null;
  const list = current?.data && "results" in current.data ? current.data : null;
  const headingText = location.kind === "list" ? "Contacts" : location.kind === "form"
    ? location.contact ? "Edit contact" : "Add contact" : contact?.display_name ?? "Contact details";

  return (
    <div className="min-w-0 space-y-3">
      <h3 className="break-words text-lg font-semibold" tabIndex={-1} ref={heading}>{headingText}</h3>
      {location.kind === "list" && (
        <>
          <div className="flex flex-wrap items-end gap-2">
            <div className="min-w-0 flex-1 basis-48">
              <label className="block text-sm font-medium" htmlFor="contact-search">Search contacts</label>
              <input className={contactInput} id="contact-search" type="search" autoComplete="off" value={query} maxLength={255}
                onChange={(event) => { setResult(null); setQuery(event.target.value); setPage(1); setNotice(undefined); }} />
            </div>
            {canEdit && <button className={contactButton} type="button" onClick={() => {
              setDraft(contactDraft());
              go({ kind: "form" });
            }}>Add contact</button>}
          </div>
          {notice && <Feedback tone={notice.error ? "error" : "success"}>{notice.text}</Feedback>}
          {list && (
            <>
              {list.results.length > 0 ? (
                <ul className="divide-y divide-slate-200">
                  {list.results.map((row) => (
                    <li key={row.id}>
                      <button className="block w-full break-words px-2 py-2 text-left hover:bg-slate-50" type="button"
                        onClick={() => go({ kind: "open", id: row.id })}>
                        <span className="block font-medium">{row.display_name}</span>
                        {(row.first_name || row.last_name) && row.company_name &&
                          <span className="block text-sm text-slate-700">{row.company_name}</span>}
                      </button>
                    </li>
                  ))}
                </ul>
              ) : <p role="status">{page > 1 ? "No contacts on this page." : query.trim() ? "No matching contacts." : "No contacts yet."}</p>}
              {(page > 1 || list.has_more) && (
                <nav aria-label="Contact pages" className="flex flex-wrap items-center gap-2">
                  <button className={contactButton} type="button" disabled={page === 1}
                    onClick={() => { setResult(null); setPage(page - 1); }}>Previous page</button>
                  <span>Page {page}</span>
                  <button className={contactButton} type="button" disabled={!list.has_more}
                    onClick={() => { setResult(null); setPage(page + 1); }}>Next page</button>
                </nav>
              )}
            </>
          )}
        </>
      )}
      {location.kind === "open" && (
        <button className={contactButton} type="button" onClick={() => go({ kind: "list" })}>Back to contacts</button>
      )}
      {(location.kind === "list" || location.kind === "open") && !current && <p role="status">
        {location.kind === "list" ? "Loading contacts…" : "Loading contact…"}
      </p>}
      {current && !current.data && (
        <>
          <button className={contactButton} type="button" onClick={() => setLocation({ ...location })}>Try again</button>
          <Feedback tone="error">Contacts could not be loaded.</Feedback>
        </>
      )}
      {contact && (
        <>
          {!confirm && (
            <div className="flex flex-wrap gap-2">
              {location.kind === "detail" && <button className={contactButton} type="button"
                onClick={() => go({ kind: "list" })}>Back to contacts</button>}
              {canEdit && <button className={contactButton} type="button" onClick={() => {
                setDraft(contactDraft(contact));
                go({ kind: "form", contact });
              }}>Edit</button>}
              {canDelete && <button className={contactButton} type="button" onClick={() => {
                go({ kind: "detail", contact });
                setConfirm(true);
              }}>Delete</button>}
            </div>
          )}
          {canDelete && confirm && (
            <fieldset className="space-y-2 rounded border border-slate-300 p-3" disabled={pending}>
              <legend>Delete contact?</legend>
              <p>This permanently removes the contact.</p>
              <div className="flex flex-wrap gap-2">
                <button className={contactButton} type="button" onClick={() => void write("delete")}>Confirm delete</button>
                <button className={contactButton} type="button" onClick={() => go({ kind: "detail", contact })}>Cancel</button>
              </div>
            </fieldset>
          )}
          {pending && <p role="status">Deleting contact…</p>}
          {feedback && <Feedback tone="error">{feedback}</Feedback>}
          {notice && <Feedback tone={notice.error ? "error" : "success"}>{notice.text}</Feedback>}
          <ContactDetails contact={contact} />
        </>
      )}
      {canEdit && location.kind === "form" && (
        <ContactForm draft={draft} change={setDraft} pending={pending} message={feedback} errors={errors}
          cancel={() => {
            setDraft(contactDraft());
            go(location.contact ? { kind: "detail", contact: location.contact } : { kind: "list" });
          }} save={() => void write("save")} />
      )}
    </div>
  );
}
