import { useEffect, useId, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import type { AuthenticatedRequester } from "../../api/client";
import { invoiceApi, invoiceStatuses } from "../../api/invoices";
import type { EmailAttempt, EmailOperation, Invoice } from "../../api/invoices";
import { ValidationForm } from "../../components/ValidationForm";
import type { FormMessage } from "../../components/ValidationForm";
import { requestFieldErrors } from "../../components/validationMessages";
import type { ValidationErrors } from "../../components/validationMessages";
import { Feedback } from "../../components/Feedback";
import type { FeedbackTone } from "../../components/Feedback";
import { contactButton as button, contactInput as input } from "../ContactForm";
import { InvoiceContactPicker, SaveBillingContact } from "./InvoiceContacts";
import { CompositionDetail, Field, InvoiceComposition } from "./InvoiceFields";
import type { InvoiceDraft } from "./InvoiceFields";
import { InvoiceActionGroup } from "./InvoiceActionGroup";
import { InvoicePDF } from "./InvoicePDF";
import { InvoiceSettingsPanel } from "./InvoiceSettingsPanel";
import { combineBillingName, suggestBillingName } from "./billingName";
import type { BillingName } from "./billingName";
import { displayDecimal, invoiceNumber } from "./invoicePresentation";
import { errorMessage, uncertain, useInvoiceOperation } from "./useInvoiceOperation";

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

function editable(invoice: Invoice): InvoiceDraft {
  return {
    invoice_date: invoice.invoice_date,
    reference_number: invoice.reference_number,
    bill_to: invoice.bill_to,
    letterhead: invoice.letterhead,
    terms: invoice.terms,
    lines: invoice.lines.map(({ description, quantity, unit_price, taxable, discount }) => ({
      description, quantity: displayDecimal(quantity, 0), unit_price: displayDecimal(unit_price, 2), taxable: taxable ?? undefined,
      discount: { mode: discount.mode, value: displayDecimal(discount.value, 2) },
    })),
    discount: { mode: invoice.discount.mode, value: displayDecimal(invoice.discount.value, 2) },
    tax: { mode: invoice.tax.mode, value: displayDecimal(invoice.tax.value, 2) },
    tax_profile_id: invoice.tax_profile_id,
    confirm_taxability_review: false,
    notes: invoice.notes,
    payment_instructions: invoice.payment_instructions,
  };
}

function changesBetween(previous: InvoiceDraft, draft: InvoiceDraft): Partial<InvoiceDraft> {
  return Object.fromEntries((Object.keys(draft) as (keyof InvoiceDraft)[])
    .filter((key) => draft[key] !== undefined && JSON.stringify(draft[key]) !== JSON.stringify(previous[key]))
    .map((key) => [key, draft[key]]));
}

function Confirmation({ action, recipient, setRecipient, pending, mayDuplicate, replay, confirm, close, feedback, errors }: {
  action: Action; recipient: string; setRecipient: (value: string) => void; pending: boolean;
  mayDuplicate: boolean; replay: boolean; confirm: () => void; close: () => void; feedback?: FormMessage; errors?: ValidationErrors;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  const [title, description, label] = confirmText[action];
  return <ValidationForm className="space-y-3 rounded border border-slate-400 p-3" aria-labelledby="invoice-confirmation"
    autoComplete="off" onSubmit={(event) => { event.preventDefault(); confirm(); }} feedback={feedback} fieldErrors={errors}
    actions={<>
      <h4 id="invoice-confirmation" tabIndex={-1} ref={heading} className="font-semibold">{title}</h4>
      <div className="flex flex-wrap gap-2">
        <button className={button} type="submit" disabled={pending}>{replay ? "Confirm same request" : label}</button>
        <button className={button} type="button" disabled={pending} onClick={close}>Cancel confirmation</button>
      </div>
    </>}>
    <p>{description}</p>
    {action === "email" && <>
      {mayDuplicate && <Feedback tone="warning" reveal={false}>The previous handoff is uncertain. A new submission may send a duplicate email.</Feedback>}
      {replay && <p>This checks or resumes the same request.</p>}
      <Field label="Recipient" field="recipient"><input className={input} type="email" required maxLength={254} value={recipient}
        disabled={pending || replay} onChange={(event) => setRecipient(event.target.value)} /></Field>
    </>}
  </ValidationForm>;
}

export function InvoiceEditor({ initial, request, organizationId, permissions, onAccessError, back, open }: {
  initial: Invoice; request: AuthenticatedRequester; organizationId: number; permissions: string[];
  onAccessError: (error: unknown) => boolean; back: (notice?: string, showRecentDrafts?: boolean, tone?: FeedbackTone) => void; open: (invoice: Invoice) => void;
}) {
  const [invoice, setInvoice] = useState(initial);
  const [draft, setDraft] = useState(() => editable(initial));
  const [billingName, setBillingName] = useState(() => suggestBillingName(initial.bill_to.name));
  const [showSettings, setShowSettings] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const draftFormId = useId();
  useEffect(() => {
    if (!showSettings) heading.current?.focus();
  }, [showSettings]);
  const [manual, setManual] = useState(true);
  const [contact, setContact] = useState<"pick" | "save">();
  const [message, setMessage] = useState<(FormMessage & {
    area?: "draft" | "confirmation"; errors?: ValidationErrors;
  })>();
  const [confirm, setConfirm] = useState<Action>();
  const [recipient, setRecipient] = useState(initial.bill_to.email ?? "");
  const [recovery, setRecovery] = useState<EmailOperation>();
  const [replay, setReplay] = useState(false);
  const [needsRefresh, setNeedsRefresh] = useState(false);
  const [conflict, setConflict] = useState<{ changes: Partial<InvoiceDraft>; billingName: BillingName }>();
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
      setBillingName(suggestBillingName(saved.bill_to.name));
    }
    setNeedsRefresh(false);
  }

  async function reload(signal: AbortSignal, preserveEdits: boolean) {
    const saved = await invoiceApi(request, organizationId, signal).detail(invoice.id);
    if (signal.aborted) return;
    if (preserveEdits && saved.status === "draft" && dirty) setConflict({ changes, billingName });
    adopt(saved);
  }

  function fail(error: unknown, area?: "draft" | "confirmation") {
    if (!onAccessError(error)) {
      const errors = requestFieldErrors(error);
      if (area === "draft") {
        const termsField = draft.terms.kind === "net_days" ? "terms.days"
          : draft.terms.kind === "fixed_date" ? "terms.date" : "terms.kind";
        const fields = { bill_to: "bill_to.name", discount: "discount.value", tax: "tax.value", terms: termsField };
        for (const [group, field] of Object.entries(fields)) {
          if (!errors[group]) continue;
          errors[field] = [...(errors[field] ?? []), ...errors[group]];
          delete errors[group];
        }
      }
      setMessage({ text: errorMessage(error), errors, tone: "error", area });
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
    const { selectedRate, ...submittedChanges }: Partial<InvoiceDraft> = changes;
    if (selectedRate) {
      submittedChanges.tax_profile_id = selectedRate.id;
      delete submittedChanges.tax;
    } else if (submittedChanges.tax) {
      delete submittedChanges.tax_profile_id;
    }
    if (action === "save" && draft.lines.some((line) => line.taxable === undefined)) {
      const errors = Object.fromEntries(draft.lines.flatMap((line, index) =>
        line.taxable === undefined ? [[`lines.${index}.taxable`, ["Choose taxable or non-taxable for this legacy line."]]] : []));
      setMessage({ text: "Set taxability for each legacy line before saving.", area: "draft", tone: "error", errors });
      return;
    }
    for (const key of ["discount", "tax"] as const) {
      const adjustment = submittedChanges[key];
      if (adjustment && !adjustment.value.trim()) submittedChanges[key] = { ...adjustment, value: "0.00" };
    }
    if (submittedChanges.lines) {
      submittedChanges.lines = submittedChanges.lines.map((line) => ({
        ...line, discount: { ...line.discount, value: line.discount.value.trim() ? line.discount.value : "0.00" },
      }));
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
        if (result.status !== "pending") setMessage({ text: attemptText[result.status], tone: attemptTone[result.status] });
      } else {
        const saved = action === "issue" ? await api.issue(invoice) : action === "void" ? await api.void(invoice)
          : await api.save(invoice, submittedChanges);
        if (signal.aborted) return;
        adopt(saved);
        setMessage({ text: action === "issue" ? "Invoice issued." : action === "void" ? "Invoice voided." : "Draft saved.", tone: "success", area: action === "save" ? "draft" : undefined });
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
        const area = action === "save" || action === "issue" ? "draft"
          : action === "email" && requestFieldErrors(error).recipient ? "confirmation" : undefined;
        if (area !== "confirmation") setConfirm(undefined);
        fail(error, area);
      }
    });
  }

  function beginEmail(retrySame: boolean) {
    setReplay(retrySame);
    if (retrySame && recovery) setRecipient(recovery.recipient);
    else setRecipient(invoice.bill_to.email ?? "");
    setMessage(undefined);
    setConfirm("email");
  }

  const contactProps = { request, organizationId, onAccessError };
  const canConfigure = permissions.includes("invoices.configure");
  const canIssue = permissions.includes("invoices.issue");
  const canChooseContact = permissions.includes("contacts.view");
  const canSaveContact = permissions.includes("contacts.edit") && manual;
  const duplicate = canEdit && <button className={button} type="button" disabled={busy || dirty}
    onClick={() => write("duplicate")}>Duplicate</button>;
  const refreshButton = (pendingEmail || needsRefresh) && <button className={button} type="button" disabled={operation.pending}
    onClick={() => void refresh()}>Refresh invoice</button>;
  if (showSettings && canConfigure) {
    return <InvoiceSettingsPanel {...contactProps} backLabel="Back to draft" back={() => setShowSettings(false)} />;
  }
  return (
    <div className="space-y-4">
      <button className={button} type="button" disabled={operation.pending} onClick={() => back()}>Back to invoices</button>
      <h3 className="text-lg font-semibold" tabIndex={-1} ref={heading}>
        {invoice.number === null ? `Draft invoice · revision ${invoice.revision}`
          : `Invoice ${invoiceNumber(invoice.number)} · ${invoiceStatuses[invoice.status]}`}
      </h3>
      {invoice.status === "draft" ? <>
        {(editing || canIssue || refreshButton) && <InvoiceActionGroup label="Invoice actions">
          {editing && <button className="rounded-md border border-blue-700 bg-blue-700 px-3 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50"
            type="submit" form={draftFormId} disabled={busy || !dirty}>Save draft</button>}
          {canIssue && <button className={button} type="button" disabled={busy || dirty || invoice.taxability_review_required}
            onClick={() => setConfirm("issue")}>Issue invoice</button>}
          {duplicate}
          {editing && <button className="rounded-md border border-red-700 bg-white px-3 py-2 text-sm font-medium text-red-800 hover:bg-red-50 disabled:opacity-50"
            type="button" disabled={busy} onClick={() => setConfirm("delete")}>Delete draft</button>}
          {refreshButton}
        </InvoiceActionGroup>}
        {editing && (canChooseContact || canSaveContact || canConfigure || !manual) &&
          <InvoiceActionGroup label="Contacts and settings">
            {canChooseContact && <button className={button} type="button" disabled={busy}
              onClick={() => setContact("pick")}>Choose contact</button>}
            {canSaveContact && <button className={button} type="button" disabled={busy}
              onClick={() => setContact("save")}>Save to Contacts</button>}
            {canConfigure && <button className={button} type="button" disabled={busy}
              onClick={() => setShowSettings(true)}>Invoicing settings</button>}
            {!manual && <button className={button} type="button" disabled={busy}
              onClick={() => setManual(true)}>Use manual billing entry</button>}
          </InvoiceActionGroup>}
      </> : <>
        {(duplicate || (invoice.status === "issued" && permissions.includes("invoices.void"))
          || (invoice.status === "issued" && permissions.includes("invoices.send") && !recovery) || recovery || refreshButton) &&
          <InvoiceActionGroup label="Invoice actions">
            {duplicate}
            {invoice.status === "issued" && permissions.includes("invoices.void") &&
              <button className="rounded-md border border-red-700 bg-white px-3 py-2 text-sm font-medium text-red-800 hover:bg-red-50 disabled:opacity-50"
                type="button" disabled={busy || pendingEmail} onClick={() => setConfirm("void")}>Void invoice</button>}
            {invoice.status === "issued" && permissions.includes("invoices.send") && !recovery &&
              <button className={button} type="button" disabled={busy || pendingEmail} onClick={() => beginEmail(false)}>
                {attempt?.status === "submitted" ? "Resend email" : attempt?.status === "failed" ? "Retry email" : "Email invoice"}
              </button>}
            {recovery && permissions.includes("invoices.send") && <>
              <button className={button} type="button" disabled={busy} onClick={() => beginEmail(true)}>Check or retry same email request</button>
              <button className={button} type="button" disabled={busy} onClick={() => setRecovery(undefined)}>Dismiss recovered request</button>
            </>}
            {refreshButton}
          </InvoiceActionGroup>}
      </>}
      <InvoicePDF key={`${invoice.id}:${invoice.revision}:${invoice.status}:${dirty}`} invoice={invoice}
        organizationId={organizationId} request={request} disabled={busy || dirty}
        onAccessError={onAccessError} onConflict={() => operation.run(
          (signal) => reviewLatest("The saved invoice changed. Review it and request the PDF again.", signal), (error) => fail(error),
        )}>
        {conflict && editing && <div className="flex flex-wrap gap-2">
          <button className={button} type="button" disabled={busy} onClick={() => {
            setDraft({
              ...draft, ...conflict.changes,
              ...(conflict.changes.tax && !conflict.changes.selectedRate && { tax_profile_id: null }),
            });
            if (conflict.changes.bill_to) setBillingName(conflict.billingName);
            setConflict(undefined);
          }}>Restore my unsaved fields</button>
          <button className={button} type="button" disabled={busy}
            onClick={() => setConflict(undefined)}>Discard unsaved fields</button>
        </div>}
        {operation.pending && <p role="status">Processing invoice…</p>}
        {message && !message.area &&
          <Feedback key={message.text} tone={message.tone} dismissible>{message.text}</Feedback>}
        {invoice.taxability_review_required && <Feedback tone="warning" reveal={false}>
          This draft used percentage tax before line taxability was recorded. Review each line and save your confirmation before issuing.
        </Feedback>}
        {conflict && editing && <p>The form shows the latest saved revision. Review it before restoring your unsaved fields.</p>}
        {attempt && <p className="text-sm">Last email attempt: {attemptText[attempt.status]}</p>}
        {confirm && <Confirmation action={confirm} recipient={recipient} setRecipient={setRecipient} pending={operation.pending}
          mayDuplicate={attempt?.status === "unknown" && !replay} replay={confirm === "email" && replay}
          feedback={message?.area === "confirmation" ? message : undefined}
          errors={message?.area === "confirmation" ? message.errors : undefined}
          confirm={() => write(confirm)} close={() => { setMessage(undefined); setConfirm(undefined); }} />}
        {editing && dirty && <p>Save your changes to preview the updated PDF or issue the invoice.</p>}
      </InvoicePDF>
      {editing ? <>
        {contact === "pick" && <InvoiceContactPicker {...contactProps} close={() => setContact(undefined)} apply={(bill_to, names) => {
          setDraft({ ...draft, bill_to });
          setBillingName(names);
          setManual(false);
          setContact(undefined);
        }} />}
        {contact === "save" && <SaveBillingContact {...contactProps} billing={draft.bill_to} names={billingName} close={(saved) => {
          setContact(undefined);
          if (saved) setMessage({ text: "Contact saved.", tone: "success" });
        }} />}
        <ValidationForm className="space-y-3" id={draftFormId} autoComplete="off"
          fieldErrors={message?.area === "draft" ? message.errors : undefined}
          feedback={message?.area === "draft" ? message : undefined}
          onSubmit={(event) => {
            event.preventDefault();
            if (dirty && !busy) write("save");
          }}>
          <InvoiceComposition invoice={invoice} draft={draft} change={setDraft} dirty={dirty} busy={busy}
            billingName={billingName} taxAccess={contactProps}
            changeBillingName={(names) => {
              setBillingName(names);
              setDraft({ ...draft, bill_to: { ...draft.bill_to, name: combineBillingName(names) } });
            }} />
        </ValidationForm>
      </> : <CompositionDetail invoice={invoice} />}
    </div>
  );
}
