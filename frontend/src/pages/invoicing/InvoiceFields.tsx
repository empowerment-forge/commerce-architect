import { useRef, useState } from "react";
import type { ReactNode } from "react";
import { addressFields } from "../../api/contacts";
import type { Adjustment, BillTo, Invoice, InvoiceFields, Letterhead, TaxRate, Terms } from "../../api/invoices";
import { InvoiceCatalogPicker } from "./InvoiceCatalogPicker";
import { ValidationField } from "../../components/ValidationForm";
import { ratePattern, taxRateLabel, displayDecimal, fixedAdjustmentValue, invoiceMoney } from "./invoicePresentation";
import { contactButton as button, contactInput as input } from "../ContactForm";
import type { BillingName } from "./billingName";
import { TaxRateOptions, TaxRatePaging } from "./TaxRates";
import { useTaxRates } from "./useTaxRates";
import type { TaxRateAccess } from "./useTaxRates";

export type InvoiceDraft = InvoiceFields & { selectedRate?: TaxRate };

export function Field({ label, children, field }: {
  label: string; children: Parameters<typeof ValidationField>[0]["children"]; field?: string;
}) {
  return <div className="min-w-0"><ValidationField label={label} field={field}>{children}</ValidationField></div>;
}

export function TextField({ label, value, change, maxLength, type = "text", field }: {
  label: string; value?: string | null; change: (value: string) => void; maxLength?: number; type?: string; field?: string;
}) {
  return <Field label={label} field={field}><input className={input} type={type} value={value ?? ""}
    maxLength={maxLength} onChange={(event) => change(event.target.value)} /></Field>;
}

export function PartyFields<T extends BillTo | Letterhead>({ title, party, change, children, field }: {
  title: string; field: string; party: T; change: (value: T) => void; children?: ReactNode;
}) {
  return (
    <fieldset className="min-w-0 space-y-2 rounded border p-3">
      <legend className="font-semibold">{title}</legend>
      {children}
      <div className="grid gap-2 sm:grid-cols-2">
        {Object.entries(addressFields).map(([raw, [label, maxLength]]) => {
          const key = raw as keyof typeof addressFields;
          return <TextField key={key} label={`${title} ${label.toLowerCase()}`} maxLength={maxLength} field={`${field}.address.${key}`}
            value={party.address?.[key]} change={(value) => change({ ...party, address: { ...party.address, [key]: value } })} />;
        })}
        <TextField label={`${title} phone`} field={`${field}.phone`} type="tel" maxLength={50} value={party.phone}
          change={(phone) => change({ ...party, phone })} />
        <TextField label={`${title} email`} field={`${field}.email`} type="email" maxLength={254} value={party.email}
          change={(email) => change({ ...party, email })} />
      </div>
    </fieldset>
  );
}

export function LetterheadFields({ party, change }: { party: Letterhead; change: (party: Letterhead) => void }) {
  return <PartyFields title="Letterhead" field="letterhead" party={party} change={change}>
    <TextField label="Business name" field="letterhead.business_name" maxLength={255} value={party.business_name}
      change={(business_name) => change({ ...party, business_name })} />
  </PartyFields>;
}

const termsNames = { due_on_receipt: "Due on receipt", net_days: "Net days", fixed_date: "Fixed date" };

function TermsFields({ terms, change }: { terms: Terms; change: (terms: Terms) => void }) {
  return (
    <div className="grid gap-2 sm:grid-cols-2">
      <Field label="Payment terms" field="terms.kind"><select className={input} value={terms.kind}
        onChange={(event) => change({ kind: event.target.value as Terms["kind"] })}>
        {Object.entries(termsNames).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></Field>
      {terms.kind === "net_days" && <Field label="Days" field="terms.days"><input className={input} type="number" min={1} max={3650}
        step={1} value={terms.days ?? ""} onChange={(event) =>
          change({ kind: "net_days", days: event.target.value ? Number(event.target.value) : undefined })} /></Field>}
      {terms.kind === "fixed_date" && <TextField label="Fixed due date" field="terms.date" type="date" value={terms.date}
        change={(date) => change({ kind: "fixed_date", date: date || null })} />}
    </div>
  );
}

function AdjustmentFields({ name, field, legend, lineNumber, adjustment, change, profile, legacyValue }: {
  name: string; field: string; legend?: string; lineNumber?: number; adjustment: Adjustment;
  change: (adjustment: Adjustment) => void; profile?: boolean; legacyValue?: string;
}) {
  const allowLegacyPrecision = adjustment.mode === "percentage" && adjustment.value === legacyValue;
  const suffix = lineNumber === undefined ? "" : ` ${lineNumber}`;
  const controls = (
    <div className={`grid gap-2 ${lineNumber === undefined ? "sm:grid-cols-2" : "grid-cols-2"}`}>
      <Field label={`${name} mode${suffix}`} field={`${field}.mode`}><select className={input} value={adjustment.mode}
        onChange={(event) => {
          const mode = event.target.value as Adjustment["mode"];
          const value = mode === "fixed" && adjustment.mode === "percentage"
            ? fixedAdjustmentValue(adjustment.value)
            : adjustment.value;
          change({ mode, value });
        }}>
        <option value="fixed">{name === "Tax" ? "Manual fixed-tax override (USD)" : "Fixed (USD)"}</option>
        <option value="percentage">Percentage</option>
      </select></Field>
      <Field label={`${name} value${suffix}`} field={`${field}.value`}><input className={input} inputMode="decimal" maxLength={18}
        value={adjustment.value} readOnly={profile} pattern={allowLegacyPrecision ? undefined : ratePattern}
        title={allowLegacyPrecision ? undefined : adjustment.mode === "percentage"
          ? "Enter a percentage with up to two decimal places." : "Enter a fixed amount with up to two decimal places."}
        onChange={(event) => change({ ...adjustment, value: event.target.value })}
        onBlur={() => change({ ...adjustment, value: displayDecimal(adjustment.value, 2, allowLegacyPrecision ? 4 : 2) })} /></Field>
    </div>
  );
  return lineNumber === undefined
    ? <fieldset className="min-w-0 rounded border p-3"><legend>{legend ?? name}</legend>{controls}</fieldset>
    : controls;
}

function TaxFields({ invoice, draft, change, listing }: {
  invoice: Invoice; draft: InvoiceDraft; change: (draft: InvoiceDraft) => void;
  listing: ReturnType<typeof useTaxRates>;
}) {
  const profile = draft.selectedRate ?? (draft.tax_profile_id ? invoice.tax_profile : null);
  const rates = listing.current?.results ?? [];
  return <div className="space-y-2">
    {draft.tax.mode === "percentage" && <>
      <p className="break-words">Tax rate: {profile ? taxRateLabel(profile) : "Custom rate"}</p>
      <div className="flex flex-wrap items-end gap-2">
        <div className="min-w-0 flex-1">
          <Field label="Select a saved tax rate" field="tax_profile_id"><select className={input} value=""
            disabled={rates.length === 0} onChange={(event) => {
              const rate = rates.find(({ id }) => id === event.target.value);
              if (rate) change({
                ...draft, selectedRate: rate, tax_profile_id: rate.id, tax: { mode: "percentage", value: rate.rate },
              });
            }}>
            <option value="">{rates.length ? "Choose an active rate" : "No rates on this page"}</option>
            <TaxRateOptions rates={rates} />
          </select></Field>
        </div>
        {profile && <button type="button" className={button} onClick={() =>
          change({ ...draft, tax_profile_id: null, selectedRate: undefined })}>Use custom rate</button>}
      </div>
    </>}
    <TaxRatePaging listing={listing} />
    <AdjustmentFields name="Tax" field="tax" adjustment={draft.tax} profile={Boolean(profile)}
      legacyValue={invoice.tax.mode === "percentage" ? displayDecimal(invoice.tax.value, 2) : undefined}
      change={(tax) => {
        if (tax.mode !== draft.tax.mode || tax.value !== draft.tax.value) {
          change({ ...draft, tax, tax_profile_id: null, selectedRate: undefined });
        }
      }} />
    {draft.tax.mode === "fixed" && <p className="text-sm">Manual override. The fixed amount replaces calculated percentage tax.</p>}
  </div>;
}

const monetaryValue = "whitespace-nowrap text-right tabular-nums";

function deduction(value: string) {
  return `${value === "0.00" ? "" : "-"}${invoiceMoney(value)}`;
}

export function Totals({ invoice }: { invoice: Invoice }) {
  const hasLineDiscounts = invoice.lines.some((line) => line.discount.value !== "0.00");
  const hasInvoiceDiscount = invoice.discount.amount !== "0.00";
  const subtotal = [[hasLineDiscounts ? "Gross subtotal" : "Subtotal", invoiceMoney(invoice.subtotal)]];
  if (hasLineDiscounts) {
    subtotal.push(
      ["Total line discounts", deduction(invoice.line_discount_total)],
      ["Net subtotal", invoiceMoney(invoice.net_subtotal)],
    );
  }
  if (hasInvoiceDiscount) {
    const rate = invoice.discount.mode === "percentage" ? ` (${displayDecimal(invoice.discount.value, 2)}%)` : "";
    subtotal.push(
      [`Invoice-wide discount${rate}`, deduction(invoice.discount.amount)],
      ["Discounted subtotal", invoiceMoney(invoice.discounted_subtotal)],
    );
  }

  const tax = [];
  if (invoice.tax.mode === "fixed") {
    tax.push([`Tax (manual fixed override, ${invoiceMoney(invoice.tax.value)})`, invoiceMoney(invoice.tax.amount)]);
  } else {
    if (invoice.taxable_net_subtotal != null) {
      tax.push(["Taxable net subtotal", invoiceMoney(invoice.taxable_net_subtotal)]);
      if (hasInvoiceDiscount) {
        tax.push(
          ["Taxable portion of invoice-wide discount", deduction(invoice.taxable_discount!)],
          ["Taxable amount after discounts", invoiceMoney(invoice.discounted_taxable_subtotal!)],
        );
      }
    }
    const rateName = invoice.tax_profile?.name ?? "Custom rate";
    tax.push([`Tax (${rateName}, ${displayDecimal(invoice.tax.value, 2)}%)`, invoiceMoney(invoice.tax.amount)]);
  }

  const sections = [
    { title: "Invoice subtotal", rows: subtotal },
    { title: "Tax calculation", rows: tax },
    { title: "Amount due", rows: [[`Total due (${invoice.currency})`, invoiceMoney(invoice.total_due)]], emphasized: true },
  ];
  return <div className="space-y-2 rounded bg-slate-50 p-3 text-sm">
    {sections.map(({ title, rows, emphasized }, index) =>
      <section key={title} className={index ? "border-t border-slate-300 pt-2" : undefined}>
        <h4 className="mb-1 font-semibold">{title}</h4>
        <dl className={`grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-1 ${emphasized ? "font-bold" : ""}`}>
          {rows.map(([label, value]) => <div key={label} className="contents">
            <dt className="break-words">{label}</dt>
            <dd className={monetaryValue}>{value}</dd>
          </div>)}
        </dl>
      </section>)}
  </div>;
}

function LineAmounts({ line }: { line: Invoice["lines"][number] }) {
  const applied = line.discount.value !== "0.00";
  return <p className="text-sm">
    {applied && <>Line discount: {line.discount.mode === "percentage" && `${displayDecimal(line.discount.value, 2)}% · `}{deduction(line.discount.amount)} · </>}
    Net amount: {invoiceMoney(line.net_extended_amount)}
  </p>;
}

export function InvoiceComposition({
  invoice, draft, change, busy, dirty, billingName, changeBillingName, taxAccess,
}: {
  invoice: Invoice; draft: InvoiceDraft; change: (draft: InvoiceDraft) => void; busy: boolean; dirty: boolean;
  billingName: BillingName; changeBillingName: (name: BillingName) => void;
  taxAccess: TaxRateAccess;
}) {
  const listing = useTaxRates(taxAccess, "active");
  const set = <K extends keyof InvoiceDraft>(key: K, value: InvoiceDraft[K]) => change({ ...draft, [key]: value });
  const [catalogOpen, setCatalogOpen] = useState(false);
  const catalogButton = useRef<HTMLButtonElement>(null);
  const canAddLine = draft.lines.length < 100 && listing.defaultLineTaxable !== undefined;

  function closeCatalog() {
    setCatalogOpen(false);
    catalogButton.current?.focus();
  }

  function addLine(description = "", unit_price = "0.00") {
    if (!canAddLine) return;
    set("lines", [...draft.lines, {
      description, quantity: "1", unit_price, taxable: listing.defaultLineTaxable,
      discount: { mode: "percentage", value: "0.00" },
    }]);
  }
  return (
    <fieldset className="min-w-0 space-y-4" disabled={busy}>
      <PartyFields title="Bill to" field="bill_to" party={draft.bill_to} change={(value) => set("bill_to", value)}>
        <div className="grid gap-2 sm:grid-cols-2">
          <TextField label="First name" field="bill_to.name" maxLength={255} value={billingName.first_name}
            change={(first_name) => changeBillingName({ ...billingName, first_name })} />
          <TextField label="Last name" maxLength={255} value={billingName.last_name}
            change={(last_name) => changeBillingName({ ...billingName, last_name })} />
          <TextField label="Company name" field="bill_to.company_name" maxLength={255} value={draft.bill_to.company_name}
            change={(company_name) => set("bill_to", { ...draft.bill_to, company_name })} />
        </div>
      </PartyFields>
      <LetterheadFields party={draft.letterhead} change={(value) => set("letterhead", value)} />
      <Field label="Draft graphic" field="graphic_action"><select className={input} value={draft.graphic_action ?? ""}
        onChange={(event) => set("graphic_action", (event.target.value || undefined) as InvoiceDraft["graphic_action"])}>
        <option value="">{invoice.has_graphic ? "Retain the draft’s saved graphic" : "Keep this draft without a graphic"}</option>
        <option value="use_current">Use the current Invoicing settings graphic</option>
        <option value="remove">Remove the draft graphic</option>
      </select></Field>
      <p className="text-sm">Owners and Administrators can upload or replace the default graphic in Invoicing settings. Select the current settings graphic and save to copy it to this draft.</p>
      <div className="grid gap-2 sm:grid-cols-2">
        <TextField label="Invoice date" field="invoice_date" type="date" value={draft.invoice_date} change={(value) => set("invoice_date", value || null)} />
        <TextField label="Reference number" field="reference_number" value={draft.reference_number} maxLength={100}
          change={(value) => set("reference_number", value)} />
      </div>
      <TermsFields terms={draft.terms} change={(value) => set("terms", value)} />
      <p>Saved due date: {invoice.due_date ?? "—"}</p>
      <fieldset className="min-w-0 space-y-2 rounded border p-3">
        <legend className="font-semibold">Line items</legend>
        {draft.lines.map((line, index) => {
          const number = index + 1;
          const saved = invoice.lines[index];
          const update = <K extends keyof InvoiceDraft["lines"][number]>(key: K, value: InvoiceDraft["lines"][number][K]) =>
            set("lines", draft.lines.map((item, position) => position === index ? { ...item, [key]: value } : item));
          return <fieldset key={index} className="min-w-0 space-y-2 rounded border p-2">
            <legend>Line {number}</legend>
            <TextField label={`Description ${number}`} field={`lines.${index}.description`} value={line.description} maxLength={500}
              change={(value) => update("description", value)} />
            <div className="grid gap-2 sm:grid-cols-2">
              <Field label={`Quantity ${number}`} field={`lines.${index}.quantity`}><input className={input} inputMode="decimal" value={line.quantity}
                maxLength={10} onChange={(event) => update("quantity", event.target.value)}
                onBlur={() => update("quantity", displayDecimal(line.quantity, 0, 3))} /></Field>
              <Field label={`Unit price ${number} (USD)`} field={`lines.${index}.unit_price`}><input className={input} inputMode="decimal" value={line.unit_price}
                maxLength={15} onChange={(event) => update("unit_price", event.target.value)}
                onBlur={() => update("unit_price", displayDecimal(line.unit_price, 2, 2))} /></Field>
            </div>
            {line.taxable === undefined
              ? <Field label={`Taxability ${number}`} field={`lines.${index}.taxable`}>
                <select className={input} value="" onChange={(event) => update("taxable", event.target.value === "taxable")}>
                  <option value="" disabled>Not recorded</option>
                  <option value="taxable">Taxable</option>
                  <option value="nontaxable">Non-taxable</option>
                </select>
              </Field>
              : <Field label={`Taxable ${number}`} field={`lines.${index}.taxable`}>
                <input type="checkbox" className="h-4 w-4 accent-blue-700" checked={line.taxable}
                  onChange={(event) => update("taxable", event.target.checked)} />
              </Field>}
            <AdjustmentFields name="Line discount" field={`lines.${index}.discount`} lineNumber={number}
              adjustment={line.discount} change={(value) => update("discount", value)} />
            {saved?.description === line.description &&
              displayDecimal(saved.quantity, 0) === line.quantity &&
              displayDecimal(saved.unit_price, 2) === line.unit_price &&
              saved.discount.mode === line.discount.mode && displayDecimal(saved.discount.value, 2) === line.discount.value &&
              <LineAmounts line={saved} />}
            <button className={button} type="button" onClick={() =>
              set("lines", draft.lines.filter((_, position) => position !== index))}>Remove line {number}</button>
          </fieldset>;
        })}
        <div className="flex flex-wrap gap-2">
          <button className={button} type="button" disabled={!canAddLine} onClick={() => addLine()}>Add line</button>
          <button className={button} ref={catalogButton} type="button" disabled={!canAddLine}
            aria-expanded={catalogOpen} onClick={() => setCatalogOpen(!catalogOpen)}>Add from catalog</button>
        </div>
        {catalogOpen && canAddLine && <InvoiceCatalogPicker {...taxAccess} close={closeCatalog} apply={(item) => {
          addLine(item.name, item.price);
          closeCatalog();
        }} />}
      </fieldset>
      <AdjustmentFields name="Discount" field="discount" legend="Invoice-wide discount"
        adjustment={draft.discount} legacyValue={invoice.discount.mode === "percentage" ? displayDecimal(invoice.discount.value, 2) : undefined}
        change={(value) => set("discount", value)} />
      <TaxFields invoice={invoice} draft={draft} change={change} listing={listing} />
      {invoice.taxability_review_required && <Field label="I reviewed the taxability of every line" field="confirm_taxability_review">
        <input type="checkbox" className="h-4 w-4 accent-blue-700" checked={draft.confirm_taxability_review ?? false}
          onChange={(event) => set("confirm_taxability_review", event.target.checked)} />
      </Field>}
      {dirty && <p className="text-sm">Totals reflect the saved revision.</p>}
      <Totals invoice={invoice} />
      <Field label="Notes" field="notes"><textarea className={input} maxLength={2000} value={draft.notes}
        onChange={(event) => set("notes", event.target.value)} /></Field>
      <Field label="Payment instructions" field="payment_instructions"><textarea className={input} maxLength={2000} value={draft.payment_instructions}
        onChange={(event) => set("payment_instructions", event.target.value)} /></Field>
    </fieldset>
  );
}

function InvoiceLineTable({ lines }: { lines: Invoice["lines"] }) {
  const hasLineDiscounts = lines.some((line) => line.discount.value !== "0.00");
  const headings = ["Description", "Taxability", "Quantity", "Unit price",
    ...(hasLineDiscounts ? ["Gross total", "Line discount", "Net amount"] : ["Amount"])];
  return <div className="overflow-x-auto rounded border" tabIndex={0} role="region" aria-label="Line items">
    <table className="w-full text-sm">
      <thead className="bg-slate-50">
        <tr>{headings.map((heading, index) =>
          <th key={heading} scope="col" className={`p-2 ${index < 2 ? "text-left" : monetaryValue}`}>{heading}</th>)}</tr>
      </thead>
      <tbody>
        {lines.map((line, index) => <tr key={index} className="border-t align-top">
          <th scope="row" className="min-w-28 p-2 text-left font-normal [overflow-wrap:anywhere]">{line.description}</th>
          <td className="p-2">{line.taxable == null ? "—" : line.taxable ? "Taxable" : "Non-taxable"}</td>
          <td className={`p-2 ${monetaryValue}`}>{displayDecimal(line.quantity, 0)}</td>
          <td className={`p-2 ${monetaryValue}`}>{invoiceMoney(line.unit_price)}</td>
          {hasLineDiscounts && <>
            <td className={`p-2 ${monetaryValue}`}>{invoiceMoney(line.extended_amount)}</td>
            <td className={`p-2 ${monetaryValue}`}>
              {line.discount.value === "0.00" ? "—" : <>
                {line.discount.mode === "percentage" && <div>{displayDecimal(line.discount.value, 2)}%</div>}
                {deduction(line.discount.amount)}
              </>}
            </td>
          </>}
          <td className={`p-2 ${monetaryValue}`}>{invoiceMoney(line.net_extended_amount)}</td>
        </tr>)}
      </tbody>
    </table>
  </div>;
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
      {invoice.lines.length > 0 && <InvoiceLineTable lines={invoice.lines} />}
      <Totals invoice={invoice} />
      {invoice.notes && <div><h4 className="font-medium">Notes</h4><p className="whitespace-pre-wrap break-words">{invoice.notes}</p></div>}
      {invoice.payment_instructions && <div><h4 className="font-medium">Payment instructions</h4>
        <p className="whitespace-pre-wrap break-words">{invoice.payment_instructions}</p></div>}
    </div>
  );
}
