import { useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import type { AuthenticatedRequester } from "../../api/client";
import { invoiceApi, invoiceStatuses } from "../../api/invoices";
import type { EmailAttempt, EmailOperation, Invoice, InvoiceFields } from "../../api/invoices";
import { Feedback } from "../../components/Feedback";
import type { FeedbackTone } from "../../components/Feedback";
import { contactButton as button, contactInput as input } from "../ContactForm";
import { InvoiceContactPicker, SaveBillingContact } from "./InvoiceContacts";
import { CompositionDetail, Field, InvoiceComposition } from "./InvoiceFields";
import { InvoicePDF } from "./InvoicePDF";
import { InvoiceSettingsPanel } from "./InvoiceSettingsPanel";
import { combineBillingName, suggestBillingName } from "./billingName";
import type { BillingName } from "./billingName";
import { invoiceNumber } from "./invoicePresentation";
import { errorMessage, fieldMessages, uncertain, useInvoiceOperation } from "./useInvoiceOperation";

type Action = "issue" | "void" | "delete" | "email";
const confirmText = {
  issue: ["Issue this invoice?", "Issuing assigns the next invoice number and freezes the document.", "Confirm issue"],
  void: ["Void this invoice?", "The original invoice and number will be retained.", "Confirm void"],
  delete: ["Delete this draft?", "The saved draft and its line items will be removed.", "Confirm deletion"],
  email: ["Send this invoice by email?", "Confirm the recipient for the official PDF attachment.", "Confirm send"],
};
const attemptText: Record<EmailAttempt["status"], string> = {
  pending: "Submission pending",
  submitted: "Accepted for delivery",
  failed: "Submission failed",
  unknown: "Delivery outcome unknown",
};

const attemptTone = { submitted: "success", failed: "error", unknown: "warning" } as const;

function editable(invoice: Invoice): InvoiceFields {
  return {
    invoice_date: invoice.invoice_date,
    reference_number: invoice.reference_number,
    bill_to: invoice.bill_to,
    letterhead: invoice.letterhead,
    terms: invoice.terms,
    lines: invoice.lines.map(({ description, quantity, unit_price }) => ({ description, quantity, unit_price })),
    discount: { mode: invoice.discount.mode, value: invoice.discount.value },
    tax: { mode: invoice.tax.mode, value: invoice.tax.value },
    notes: invoice.notes,
    payment_instructions: invoice.payment_instructions,
  };
}

function changesBetween(previous: InvoiceFields, draft: InvoiceFields): Partial<InvoiceFields> {
  return Object.fromEntries((Object.keys(draft) as (keyof InvoiceFields)[])
    .filter((key) => draft[key] !== undefined && JSON.stringify(draft[key]) !== JSON.stringify(previous[key]))
    .map((key) => [key, draft[key]]));
}

function Confirmation({ action, recipient, setRecipient, pending, mayDuplicate, replay, confirm, close }: {
  action: Action; recipient: string; setRecipient: (value: string) => void; pending: boolean;
  mayDuplicate: boolean; replay: boolean; confirm: () => void; close: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  const [title, description, label] = confirmText[action];
  return <form className="space-y-3 rounded border border-slate-400 p-3" aria-labelledby="invoice-confirmation"
    autoComplete="off" onSubmit={(event) => { event.preventDefault(); confirm(); }}>
    <h4 id="invoice-confirmation" tabIndex={-1} ref={heading} className="font-semibold">{title}</h4>
    <p>{description}</p>
    {action === "email" && <>
      {mayDuplicate && <Feedback tone="warning">The previous handoff is uncertain. A new submission may send a duplicate email.</Feedback>}
      {replay && <p>This checks or resumes the same request.</p>}
      <Field label="Recipient"><input className={input} type="email" required maxLength={254} value={recipient}
        disabled={pending || replay} onChange={(event) => setRecipient(event.target.value)} /></Field>
    </>}
    <div className="flex flex-wrap gap-2">
      <button className={button} type="submit" disabled={pending}>{replay ? "Confirm same request" : label}</button>
      <button className={button} type="button" disabled={pending} onClick={close}>Cancel confirmation</button>
    </div>
  </form>;
}

export function InvoiceEditor({ initial, request, organizationId, permissions, onAccessError, back, open }: {
  initial: Invoice; request: AuthenticatedRequester; organizationId: number; permissions: string[];
  onAccessError: (error: unknown) => boolean; back: (notice?: string, showRecentDrafts?: boolean, tone?: FeedbackTone) => void; open: (invoice: Invoice) => void;
}) {
  const [invoice, setInvoice] = useState(initial);
  const [draft, setDraft] = useState(() => editable(initial));
  const [billingName, setBillingName] = useState(() => suggestBillingName(initial.bill_to.name));
  const [reviewName, setReviewName] = useState(() => Boolean(suggestBillingName(initial.bill_to.name).last_name));
  const [showSettings, setShowSettings] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (!showSettings) heading.current?.focus();
  }, [showSettings]);
  const [manual, setManual] = useState(true);
  const [contact, setContact] = useState<"pick" | "save">();
  const [message, setMessage] = useState<{ text: string; tone: FeedbackTone; errors?: string[] }>();
  const [confirm, setConfirm] = useState<Action>();
  const [recipient, setRecipient] = useState(initial.bill_to.email ?? "");
  const [recovery, setRecovery] = useState<EmailOperation>();
  const [replay, setReplay] = useState(false);
  const [needsRefresh, setNeedsRefresh] = useState(false);
  const [conflict, setConflict] = useState<{ changes: Partial<InvoiceFields>; billingName: BillingName; reviewName: boolean }>();
  const operation = useInvoiceOperation();
  const changes = changesBetween(editable(invoice), draft);
  const dirty = Object.keys(changes).length > 0;
  const canEdit = permissions.includes("invoices.edit");
  const editing = invoice.status === "draft" && canEdit;
  const attempt = invoice.last_email_attempt;
  const pendingEmail = attempt?.status === "pending";
  const busy = operation.pending || Boolean(confirm || contact) || needsRefresh;

  function adopt(saved: Invoice) {
    setInvoice(saved);
    setDraft(editable(saved));
    if ((saved.bill_to.name ?? "") !== (draft.bill_to.name ?? "")) {
      const suggested = suggestBillingName(saved.bill_to.name);
      setBillingName(suggested);
      setReviewName(Boolean(suggested.last_name));
    }
    setNeedsRefresh(false);
  }

  async function reload(signal: AbortSignal, preserveEdits: boolean) {
    const saved = await invoiceApi(request, organizationId, signal).detail(invoice.id);
    if (signal.aborted) return;
    if (preserveEdits && saved.status === "draft" && dirty) setConflict({ changes, billingName, reviewName });
    adopt(saved);
  }

  function fail(error: unknown) {
    if (!onAccessError(error)) {
      setMessage({ text: errorMessage(error), errors: fieldMessages(error), tone: "error" });
    }
  }

  async function reviewLatest(reason: string, signal: AbortSignal) {
    setConfirm(undefined);
    setNeedsRefresh(true);
    try {
      await reload(signal, true);
      if (!signal.aborted) setMessage({ text: reason, tone: "warning" });
    } catch (error) {
      if (signal.aborted || onAccessError(error)) return;
      if (error instanceof ApiError && error.status === 404) {
        back("This invoice is no longer available.", false, "error");
        return;
      }
      setMessage({ text: "Could not refresh the saved invoice. Retry before making changes.", tone: "error" });
    }
  }

  function refresh() {
    return operation.run(async (signal) => {
      await reload(signal, needsRefresh);
      if (!signal.aborted) setMessage({ text: "Invoice refreshed.", tone: "success" });
    }, (error) => {
      if (error instanceof ApiError && error.status === 404) back("This invoice is no longer available.", false, "error");
      else fail(error);
    });
  }

  function write(action: "save" | "duplicate" | Action) {
    setMessage(undefined);
    let send: EmailOperation | undefined;
    if (action === "email") {
      send = replay && recovery ? recovery : { operation_id: crypto.randomUUID(), recipient: recipient.trim() };
    }
    void operation.run(async (signal) => {
      const api = invoiceApi(request, organizationId, signal);
      if (action === "delete") {
        await api.remove(invoice);
        if (!signal.aborted) back("Draft deleted.");
        return;
      }
      if (action === "duplicate") {
        const duplicated = await api.duplicate(invoice);
        if (!signal.aborted) open(duplicated);
        return;
      }
      if (send) {
        const result = await api.email(invoice, send);
        if (signal.aborted) return;
        setInvoice({ ...invoice, last_email_attempt: result });
        setRecovery(undefined);
      } else {
        const saved = action === "issue" ? await api.issue(invoice) : action === "void" ? await api.void(invoice)
          : await api.save(invoice, changes);
        if (signal.aborted) return;
        adopt(saved);
        setMessage({ text: action === "issue" ? "Invoice issued." : action === "void" ? "Invoice voided." : "Draft saved.", tone: "success" });
      }
      setConfirm(undefined);
    }, async (error, signal) => {
      if (onAccessError(error)) return;
      if (action === "duplicate" && uncertain(error)) {
        back("Duplication could not be confirmed. Check the refreshed list before creating another copy.", true);
      } else if (send && uncertain(error)) {
        setRecovery(send);
        await reviewLatest("The email request could not be confirmed. Review its status before resubmitting.", signal);
      } else if (error instanceof ApiError && error.status === 409 && error.body.code !== "operation_id_conflict") {
        await reviewLatest(error.message, signal);
      } else if (action !== "email" && uncertain(error)) {
        await reviewLatest("That change could not be confirmed. Review the saved invoice before trying again.", signal);
      } else {
        setConfirm(undefined);
        fail(error);
      }
    });
  }

  function beginEmail(retrySame: boolean) {
    setReplay(retrySame);
    if (retrySame && recovery) setRecipient(recovery.recipient);
    else setRecipient(invoice.bill_to.email ?? "");
    setConfirm("email");
  }

  const contactProps = { request, organizationId, onAccessError };
  const canConfigure = permissions.includes("invoices.configure");
  if (showSettings && canConfigure) {
    return <InvoiceSettingsPanel {...contactProps} backLabel="Back to draft" back={() => setShowSettings(false)} />;
  }
  return (
    <div className="space-y-4">
      <button className={button} type="button" disabled={operation.pending} onClick={() => back()}>Back to invoices</button>
      <h3 className="text-lg font-semibold" tabIndex={-1} ref={heading}>
        {invoice.status === "draft" ? `Draft invoice · revision ${invoice.revision}` : `Invoice ${invoice.number === null ? "" : invoiceNumber(invoice.number)} · ${invoiceStatuses[invoice.status]}`}
      </h3>
      <div className="flex flex-wrap gap-2">
        {canEdit && <button className={button} type="button" disabled={busy || dirty} onClick={() => write("duplicate")}>Duplicate</button>}
        {editing && <button className={button} type="button" disabled={busy} onClick={() => setConfirm("delete")}>Delete draft</button>}
        {invoice.status === "draft" && permissions.includes("invoices.issue") &&
          <button className={button} type="button" disabled={busy || dirty} onClick={() => setConfirm("issue")}>Issue invoice</button>}
        {invoice.status === "issued" && permissions.includes("invoices.void") &&
          <button className={button} type="button" disabled={busy || pendingEmail} onClick={() => setConfirm("void")}>Void invoice</button>}
        {invoice.status === "issued" && permissions.includes("invoices.send") && !recovery &&
          <button className={button} type="button" disabled={busy || pendingEmail} onClick={() => beginEmail(false)}>
            {attempt?.status === "submitted" ? "Resend email" : attempt?.status === "failed" ? "Retry email" : "Email invoice"}
          </button>}
        {recovery && permissions.includes("invoices.send") && <>
          <button className={button} type="button" disabled={busy} onClick={() => beginEmail(true)}>Check or retry same email request</button>
          <button className={button} type="button" disabled={busy} onClick={() => setRecovery(undefined)}>Dismiss recovered request</button>
        </>}
        {(pendingEmail || needsRefresh) && <button className={button} type="button" disabled={operation.pending}
          onClick={() => void refresh()}>Refresh invoice</button>}
      </div>
      {attempt?.status === "pending" && <p role="status">Last email attempt: {attemptText.pending}</p>}
      {attempt && attempt.status !== "pending" &&
        <Feedback tone={attemptTone[attempt.status]}>Last email attempt: {attemptText[attempt.status]}</Feedback>}
      {confirm && <Confirmation action={confirm} recipient={recipient} setRecipient={setRecipient} pending={operation.pending}
        mayDuplicate={attempt?.status === "unknown" && !replay} replay={confirm === "email" && replay}
        confirm={() => write(confirm)} close={() => setConfirm(undefined)} />}
      {operation.pending && <p role="status">Processing invoice…</p>}
      {message && <Feedback tone={message.tone}>
        <p>{message.text}</p>
        {message.errors && message.errors.length > 0 &&
          <ul className="list-disc pl-5">{message.errors.map((error, index) => <li key={index}>{error}</li>)}</ul>}
      </Feedback>}
      {conflict && editing && <div className="space-y-2 rounded border p-3">
        <p>The form shows the latest saved revision. Review it before restoring your unsaved fields.</p>
        <button className={button} type="button" disabled={busy} onClick={() => {
          setDraft({ ...draft, ...conflict.changes });
          if (conflict.changes.bill_to) {
            setBillingName(conflict.billingName);
            setReviewName(conflict.reviewName);
          }
          setConflict(undefined);
        }}>Restore my unsaved fields</button>{" "}
        <button className={button} type="button" disabled={busy} onClick={() => setConflict(undefined)}>Discard unsaved fields</button>
      </div>}
      {editing && dirty && <p>Save your changes to preview the updated PDF or issue the invoice.</p>}
      <InvoicePDF key={`${invoice.id}:${invoice.revision}:${invoice.status}:${dirty}`} invoice={invoice}
        organizationId={organizationId} request={request} disabled={busy || dirty}
        onAccessError={onAccessError} onConflict={() => operation.run(
          (signal) => reviewLatest("The saved invoice changed. Review it and request the PDF again.", signal), fail,
        )} />
      {editing ? <>
        <div className="flex flex-wrap gap-2">
          {permissions.includes("contacts.view") && <button className={button} type="button" disabled={busy}
            onClick={() => setContact("pick")}>Choose contact</button>}
          {permissions.includes("contacts.edit") && manual && <button className={button} type="button" disabled={busy}
            onClick={() => setContact("save")}>Save to Contacts</button>}
          {!manual && <button className={button} type="button" disabled={busy} onClick={() => setManual(true)}>Use manual billing entry</button>}
        </div>
        {contact === "pick" && <InvoiceContactPicker {...contactProps} close={() => setContact(undefined)} apply={(bill_to, names) => {
          setDraft({ ...draft, bill_to });
          setBillingName(names);
          setReviewName(false);
          setManual(false);
          setContact(undefined);
        }} />}
        {contact === "save" && <SaveBillingContact {...contactProps} billing={draft.bill_to} names={billingName} close={(saved) => {
          setContact(undefined);
          if (saved) setMessage({ text: "Contact saved.", tone: "success" });
        }} />}
        <form autoComplete="off" onSubmit={(event) => {
          event.preventDefault();
          if (dirty && !busy) write("save");
        }}>
          <InvoiceComposition invoice={invoice} draft={draft} change={setDraft} dirty={dirty} busy={busy}
            billingName={billingName} reviewName={reviewName}
            changeBillingName={(names) => {
              setBillingName(names);
              setReviewName(false);
              setDraft({ ...draft, bill_to: { ...draft.bill_to, name: combineBillingName(names) } });
            }}
            openGraphicSettings={canConfigure ? () => setShowSettings(true) : undefined} />
        </form>
      </> : <CompositionDetail invoice={invoice} />}
    </div>
  );
}
