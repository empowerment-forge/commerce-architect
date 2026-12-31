import type { ReactNode } from "react";
import { addressFields } from "../../api/contacts";
import type { Adjustment, BillTo, Invoice, InvoiceFields as Draft, Letterhead, Terms } from "../../api/invoices";
import { Feedback } from "../../components/Feedback";
import { contactButton as button, contactInput as input } from "../ContactForm";
import type { BillingName } from "./billingName";
import { fixedAdjustmentValue } from "./invoicePresentation";

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="block text-sm font-medium">{label}{children}</label>;
}

export function TextField({ label, value, change, maxLength, type = "text" }: {
  label: string; value?: string | null; change: (value: string) => void; maxLength?: number; type?: string;
}) {
  return <Field label={label}><input className={input} type={type} value={value ?? ""}
    maxLength={maxLength} onChange={(event) => change(event.target.value)} /></Field>;
}

export function PartyFields<T extends BillTo | Letterhead>({ title, party, change, children }: {
  title: string; party: T; change: (value: T) => void; children?: ReactNode;
}) {
  return (
    <fieldset className="min-w-0 space-y-2 rounded border p-3">
      <legend className="font-semibold">{title}</legend>
      {children}
      <div className="grid gap-2 sm:grid-cols-2">
        {Object.entries(addressFields).map(([raw, [label, maxLength]]) => {
          const key = raw as keyof typeof addressFields;
          return <TextField key={key} label={`${title} ${label.toLowerCase()}`} maxLength={maxLength}
            value={party.address?.[key]} change={(value) => change({ ...party, address: { ...party.address, [key]: value } })} />;
        })}
        <TextField label={`${title} phone`} type="tel" maxLength={50} value={party.phone}
          change={(phone) => change({ ...party, phone })} />
        <TextField label={`${title} email`} type="email" maxLength={254} value={party.email}
          change={(email) => change({ ...party, email })} />
      </div>
    </fieldset>
  );
}

export function LetterheadFields({ party, change }: { party: Letterhead; change: (party: Letterhead) => void }) {
  return <PartyFields title="Letterhead" party={party} change={change}>
    <TextField label="Business name" maxLength={255} value={party.business_name}
      change={(business_name) => change({ ...party, business_name })} />
  </PartyFields>;
}

const termsNames = { due_on_receipt: "Due on receipt", net_days: "Net days", fixed_date: "Fixed date" };

function TermsFields({ terms, change }: { terms: Terms; change: (terms: Terms) => void }) {
  return (
    <div className="grid gap-2 sm:grid-cols-2">
      <Field label="Payment terms"><select className={input} value={terms.kind}
        onChange={(event) => change({ kind: event.target.value as Terms["kind"] })}>
        {Object.entries(termsNames).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></Field>
      {terms.kind === "net_days" && <Field label="Days"><input className={input} type="number" min={1} max={3650}
        step={1} value={terms.days ?? ""} onChange={(event) =>
          change({ kind: "net_days", days: event.target.value ? Number(event.target.value) : undefined })} /></Field>}
      {terms.kind === "fixed_date" && <TextField label="Fixed due date" type="date" value={terms.date}
        change={(date) => change({ kind: "fixed_date", date: date || null })} />}
    </div>
  );
}

function AdjustmentFields({ name, adjustment, change }: {
  name: string; adjustment: Adjustment; change: (adjustment: Adjustment) => void;
}) {
  return (
    <fieldset className="min-w-0 rounded border p-3">
      <legend>{name}</legend>
      <div className="grid gap-2 sm:grid-cols-2">
        <Field label={`${name} mode`}><select className={input} value={adjustment.mode}
          onChange={(event) => {
            const mode = event.target.value as Adjustment["mode"];
            const value = mode === "fixed" && adjustment.mode === "percentage"
              ? fixedAdjustmentValue(adjustment.value)
              : adjustment.value;
            change({ mode, value });
          }}>
          <option value="fixed">Fixed amount (USD)</option><option value="percentage">Percentage</option>
        </select></Field>
        <Field label={`${name} value`}><input className={input} inputMode="decimal" maxLength={18}
          value={adjustment.value} onChange={(event) => change({ ...adjustment, value: event.target.value })} /></Field>
      </div>
    </fieldset>
  );
}

const usd = (value: string) => `$${value.replace(/\B(?=(\d{3})+\.)/g, ",")}`;

export function Totals({ invoice }: { invoice: Invoice }) {
  return <dl className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-1 rounded bg-slate-50 p-3 text-sm">
    <dt>Subtotal</dt><dd>{usd(invoice.subtotal)}</dd>
    <dt>Applied discount ({invoice.discount.mode === "fixed" ? usd(invoice.discount.value) : `${invoice.discount.value}%`})</dt>
    <dd>{usd(invoice.discount.amount)}</dd>
    <dt>Discounted subtotal</dt><dd>{usd(invoice.discounted_subtotal)}</dd>
    <dt>Applied tax ({invoice.tax.mode === "fixed" ? usd(invoice.tax.value) : `${invoice.tax.value}%`})</dt>
    <dd>{usd(invoice.tax.amount)}</dd>
    <dt className="font-semibold">Total due (USD)</dt><dd className="font-semibold">{usd(invoice.total_due)}</dd>
  </dl>;
}

export function InvoiceComposition({
  invoice, draft, change, busy, dirty, billingName, changeBillingName, reviewName, openGraphicSettings,
}: {
  invoice: Invoice; draft: Draft; change: (draft: Draft) => void; busy: boolean; dirty: boolean;
  billingName: BillingName; changeBillingName: (name: BillingName) => void; reviewName: boolean;
  openGraphicSettings?: () => void;
}) {
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => change({ ...draft, [key]: value });
  return (
    <fieldset className="min-w-0 space-y-4" disabled={busy}>
      <PartyFields title="Bill to" party={draft.bill_to} change={(value) => set("bill_to", value)}>
        <div className="grid gap-2 sm:grid-cols-2">
          <TextField label="First name" maxLength={255} value={billingName.first_name}
            change={(first_name) => changeBillingName({ ...billingName, first_name })} />
          <TextField label="Last name" maxLength={255} value={billingName.last_name}
            change={(last_name) => changeBillingName({ ...billingName, last_name })} />
          <TextField label="Company name" maxLength={255} value={draft.bill_to.company_name}
            change={(company_name) => set("bill_to", { ...draft.bill_to, company_name })} />
        </div>
        {reviewName && <Feedback tone="warning" polite>Review the suggested first and last names. The saved billing name is “{invoice.bill_to.name}”.</Feedback>}
      </PartyFields>
      <LetterheadFields party={draft.letterhead} change={(value) => set("letterhead", value)} />
      <Field label="Draft graphic"><select className={input} value={draft.graphic_action ?? ""}
        onChange={(event) => set("graphic_action", (event.target.value || undefined) as Draft["graphic_action"])}>
        <option value="">{invoice.has_graphic ? "Retain the draft’s saved graphic" : "Keep this draft without a graphic"}</option>
        <option value="use_current">Use the current Invoicing settings graphic</option>
        <option value="remove">Remove the draft graphic</option>
      </select></Field>
      <p className="text-sm">Owners and Administrators can upload or replace the default graphic in Invoicing settings. Select the current settings graphic and save to copy it to this draft.</p>
      {openGraphicSettings && <button className={button} type="button" onClick={openGraphicSettings}>Open Invoicing settings</button>}
      <div className="grid gap-2 sm:grid-cols-2">
        <TextField label="Invoice date" type="date" value={draft.invoice_date} change={(value) => set("invoice_date", value || null)} />
        <TextField label="Reference number" value={draft.reference_number} maxLength={100}
          change={(value) => set("reference_number", value)} />
      </div>
      <TermsFields terms={draft.terms} change={(value) => set("terms", value)} />
      <p>Saved due date: {invoice.due_date ?? "—"}</p>
      <fieldset className="min-w-0 space-y-2 rounded border p-3">
        <legend className="font-semibold">Line items</legend>
        {draft.lines.map((line, index) => {
          const number = index + 1;
          const update = (key: keyof Draft["lines"][number], value: string) =>
            set("lines", draft.lines.map((item, position) => position === index ? { ...item, [key]: value } : item));
          return <fieldset key={index} className="min-w-0 space-y-2 rounded border p-2">
            <legend>Line {number}</legend>
            <TextField label={`Description ${number}`} value={line.description} maxLength={500}
              change={(value) => update("description", value)} />
            <div className="grid gap-2 sm:grid-cols-2">
              <Field label={`Quantity ${number}`}><input className={input} inputMode="decimal" value={line.quantity}
                maxLength={10} onChange={(event) => update("quantity", event.target.value)} /></Field>
              <Field label={`Unit price ${number} (USD)`}><input className={input} inputMode="decimal" value={line.unit_price}
                maxLength={15} onChange={(event) => update("unit_price", event.target.value)} /></Field>
            </div>
            {invoice.lines[index]?.description === line.description &&
              invoice.lines[index].quantity === line.quantity && invoice.lines[index].unit_price === line.unit_price &&
              <p className="text-sm">Saved amount: {usd(invoice.lines[index].extended_amount)}</p>}
            <button className={button} type="button" onClick={() =>
              set("lines", draft.lines.filter((_, position) => position !== index))}>Remove line {number}</button>
          </fieldset>;
        })}
        <button className={button} type="button" disabled={draft.lines.length >= 100} onClick={() =>
          set("lines", [...draft.lines, { description: "", quantity: "1", unit_price: "0.00" }])}>Add line</button>
      </fieldset>
      <AdjustmentFields name="Discount" adjustment={draft.discount} change={(value) => set("discount", value)} />
      <AdjustmentFields name="Tax" adjustment={draft.tax} change={(value) => set("tax", value)} />
      {dirty && <p className="text-sm">Totals reflect the saved revision.</p>}
      <Totals invoice={invoice} />
      <Field label="Notes"><textarea className={input} maxLength={2000} value={draft.notes}
        onChange={(event) => set("notes", event.target.value)} /></Field>
      <Field label="Payment instructions"><textarea className={input} maxLength={2000} value={draft.payment_instructions}
        onChange={(event) => set("payment_instructions", event.target.value)} /></Field>
      <button className={button} type="submit" disabled={!dirty}>Save draft</button>
    </fieldset>
  );
}

export function CompositionDetail({ invoice }: { invoice: Invoice }) {
  const party = (title: string, value: BillTo & Letterhead) =>
    <div className="min-w-0 space-y-1 break-words">
      <h4 className="font-medium">{title}</h4>
      {[value.business_name, value.name, value.company_name,
        ...Object.keys(addressFields).map((key) => value.address?.[key as keyof typeof addressFields]),
        value.phone, value.email].map((text, index) => text && <p key={index}>{text}</p>)}
    </div>;
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">{party("Letterhead", invoice.letterhead)}{party("Bill to", invoice.bill_to)}</div>
      <dl className="grid grid-cols-2 gap-2 text-sm">
        <dt>Invoice date</dt><dd>{invoice.invoice_date ?? "—"}</dd>
        <dt>Due date</dt><dd>{invoice.due_date ?? "—"}</dd>
        <dt>Payment terms</dt><dd>{invoice.terms.kind === "net_days" && invoice.terms.days
          ? `Net ${invoice.terms.days} days` : termsNames[invoice.terms.kind]}</dd>
        {invoice.reference_number && <><dt>Reference</dt><dd className="break-words">{invoice.reference_number}</dd></>}
      </dl>
      <ul className="space-y-2">
        {invoice.lines.map((line, index) => <li key={index} className="break-words rounded border p-2">
          <p>{line.description}</p>
          <p className="text-sm">{line.quantity} × {usd(line.unit_price)} = {usd(line.extended_amount)}</p>
        </li>)}
      </ul>
      <Totals invoice={invoice} />
      {invoice.notes && <div><h4 className="font-medium">Notes</h4><p className="whitespace-pre-wrap break-words">{invoice.notes}</p></div>}
      {invoice.payment_instructions && <div><h4 className="font-medium">Payment instructions</h4>
        <p className="whitespace-pre-wrap break-words">{invoice.payment_instructions}</p></div>}
    </div>
  );
}
