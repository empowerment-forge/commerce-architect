import { useState } from "react";
import { invoiceApi } from "../../api/invoices";
import type { InvoiceSettings, TaxRate, TaxRateInput } from "../../api/invoices";
import { ValidationForm } from "../../components/ValidationForm";
import type { FormMessage } from "../../components/ValidationForm";
import { requestFieldErrors } from "../../components/validationMessages";
import type { ValidationErrors } from "../../components/validationMessages";
import { contactButton as button, contactInput as input } from "../ContactForm";
import { Field } from "./InvoiceFields";
import { ratePattern, taxRateLabel, displayDecimal } from "./invoicePresentation";
import { TaxRateOptions, TaxRatePaging } from "./TaxRates";
import { useTaxRates } from "./useTaxRates";
import type { TaxRateAccess } from "./useTaxRates";
import { errorMessage, useInvoiceOperation } from "./useInvoiceOperation";

const emptyRate: TaxRateInput = { name: "", rate: "", country: "", region: "", locality: "", note: "" };
type TaxFeedback = FormMessage & { errors?: ValidationErrors };

export function InvoiceTaxSettings({ initial, ...access }: TaxRateAccess & { initial: InvoiceSettings }) {
  const { organizationId, request, onAccessError } = access;
  const [defaultTaxable, setDefaultTaxable] = useState(initial.default_line_taxable);
  const [defaultRate, setDefaultRate] = useState(initial.default_tax_profile_id);
  const [defaultLabel, setDefaultLabel] = useState("");
  const [defaultsMessage, setDefaultsMessage] = useState<TaxFeedback>();
  const [ratesMessage, setRatesMessage] = useState<TaxFeedback>();
  const [editing, setEditing] = useState<TaxRate | "new">();
  const [confirmArchive, setConfirmArchive] = useState<TaxRate>();
  const listing = useTaxRates(access, "all");
  const operation = useInvoiceOperation();
  const activeRates = listing.current?.results.filter((rate) => !rate.archived) ?? [];

  function saveDefaults() {
    setDefaultsMessage(undefined);
    void operation.run(async (signal) => {
      const saved = await invoiceApi(request, organizationId, signal).saveSettings({
        default_line_taxable: defaultTaxable, default_tax_profile_id: defaultRate,
      });
      if (signal.aborted) return;
      setDefaultTaxable(saved.default_line_taxable);
      setDefaultRate(saved.default_tax_profile_id);
      setDefaultsMessage({ tone: "success", text: "Tax defaults saved." });
    }, (error) => {
      if (!onAccessError(error)) setDefaultsMessage({
        tone: "error", text: errorMessage(error), errors: requestFieldErrors(error),
      });
    });
  }

  function saveRate(data: TaxRateInput) {
    setRatesMessage(undefined);
    void operation.run(async (signal) => {
      const api = invoiceApi(request, organizationId, signal);
      const rate = editing && editing !== "new" ? await api.updateTaxRate(editing.id, data) : await api.createTaxRate(data);
      if (signal.aborted) return;
      if (rate.id === defaultRate) setDefaultLabel(taxRateLabel(rate));
      setEditing(undefined);
      listing.refresh();
      setRatesMessage({ tone: "success", text: "Tax rate saved." });
    }, (error) => {
      if (!onAccessError(error)) setRatesMessage({
        tone: "error", text: errorMessage(error), errors: requestFieldErrors(error),
      });
    });
  }

  function archiveRate(profile: TaxRate) {
    setRatesMessage(undefined);
    void operation.run(async (signal) => {
      await invoiceApi(request, organizationId, signal).archiveTaxRate(profile.id);
      if (signal.aborted) return;
      if (profile.id === defaultRate) setDefaultRate(null);
      setConfirmArchive(undefined);
      listing.refresh();
      setRatesMessage({ tone: "success", text: "Tax rate archived." });
    }, (error) => {
      if (!onAccessError(error)) setRatesMessage({ tone: "error", text: errorMessage(error) });
    });
  }

  const manageBusy = operation.pending || Boolean(editing || confirmArchive);
  return <section aria-label="Sales tax settings" className="space-y-4 rounded-md border p-3">
    <h4 className="font-semibold">Sales tax</h4>
    <ValidationForm className="space-y-3" autoComplete="off" feedback={defaultsMessage} fieldErrors={defaultsMessage?.errors}
      actions={<button type="submit" className={button} disabled={manageBusy}>Save tax defaults</button>}
      onSubmit={(event) => { event.preventDefault(); if (!manageBusy) saveDefaults(); }}>
      <fieldset className="min-w-0 space-y-2" disabled={manageBusy}>
        <legend className="font-medium">Draft defaults</legend>
        <Field label="New lines are taxable by default" field="default_line_taxable">
          <input type="checkbox" className="h-4 w-4 accent-blue-700" checked={defaultTaxable}
            onChange={(event) => setDefaultTaxable(event.target.checked)} />
        </Field>
        <Field label="Default saved tax rate" field="default_tax_profile_id">
          <select className={input} value={defaultRate ?? ""} onChange={(event) => {
            const next = activeRates.find((rate) => rate.id === event.target.value);
            setDefaultRate(next?.id ?? null);
            setDefaultLabel(next ? taxRateLabel(next) : "");
          }}>
            <option value="">No saved rate (0.00%)</option>
            {defaultRate && !activeRates.some((rate) => rate.id === defaultRate) &&
              <option value={defaultRate}>{defaultLabel || "Current default rate"}</option>}
            <TaxRateOptions rates={activeRates} />
          </select>
        </Field>
      </fieldset>
    </ValidationForm>
    <ValidationForm className="space-y-3" autoComplete="off" feedback={ratesMessage} fieldErrors={ratesMessage?.errors}
      actions={<div className="flex flex-wrap gap-2">
        {!editing && !confirmArchive && <button type="button" className={button} disabled={operation.pending}
          onClick={() => { setRatesMessage(undefined); setEditing("new"); }}>New tax rate</button>}
        {editing && <>
          <button type="submit" className={button} disabled={operation.pending}>Save tax rate</button>
          <button type="button" className={button} disabled={operation.pending}
            onClick={() => { setEditing(undefined); setRatesMessage(undefined); }}>Cancel rate changes</button>
        </>}
        {confirmArchive && <>
          <button type="button" className={button} disabled={operation.pending}
            onClick={() => archiveRate(confirmArchive)}>Confirm archive</button>
          <button type="button" className={button} disabled={operation.pending}
            onClick={() => { setConfirmArchive(undefined); setRatesMessage(undefined); }}>Cancel archive</button>
        </>}
      </div>}
      onSubmit={(event) => {
        event.preventDefault();
        if (editing && !operation.pending) {
          const data = new FormData(event.currentTarget);
          saveRate({
            name: String(data.get("name")), rate: String(data.get("rate")),
            country: String(data.get("country")), region: String(data.get("region")),
            locality: String(data.get("locality")), note: String(data.get("note")),
          });
        }
      }}>
      <fieldset disabled={operation.pending} className="min-w-0 space-y-2">
        <legend className="font-medium">Saved tax rates</legend>
        {editing ? <TaxRateFormFields key={editing === "new" ? "new" : editing.id}
          rate={editing === "new" ? emptyRate : editing} />
          : confirmArchive ? <p className="break-words">
            Archive {confirmArchive.name}? It will be unavailable for new selections. Saved invoices keep their rate.
          </p> : <>
            <p className="text-sm">Choose rates for your invoices manually. Jurisdiction labels are descriptive.</p>
            <TaxRatePaging listing={listing} />
            {listing.current?.results.length === 0 && <p>No saved tax rates.</p>}
            <ul className="space-y-2">
              {listing.current?.results.map((rate) => <li key={rate.id} className="space-y-2 rounded border p-2">
                <p className="break-words font-medium">{taxRateLabel(rate)}</p>
                {rate.note && <p className="break-words text-sm">{rate.note}</p>}
                {rate.archived ? <p className="text-sm">Archived</p> : <div className="flex flex-wrap gap-2">
                  <button type="button" className={button} aria-label={`Edit tax rate ${rate.name}`}
                    onClick={() => { setRatesMessage(undefined); setEditing(rate); }}>Edit</button>
                  <button type="button" className={button} aria-label={`Archive tax rate ${rate.name}`}
                    onClick={() => { setRatesMessage(undefined); setConfirmArchive(rate); }}>Archive</button>
                </div>}
              </li>)}
            </ul>
          </>}
      </fieldset>
    </ValidationForm>
  </section>;
}

function TaxRateFormFields({ rate }: { rate: TaxRateInput }) {
  return <div className="grid gap-2 sm:grid-cols-2">
    <Field label="Tax rate name" field="name">
      <input className={input} name="name" maxLength={100} required defaultValue={rate.name} />
    </Field>
    <Field label="Rate (%)" field="rate">
      <input className={input} name="rate" inputMode="decimal" maxLength={7} required pattern={ratePattern}
        title="Enter a percentage with up to two decimal places." defaultValue={rate.rate}
        onBlur={(event) => { event.currentTarget.value = displayDecimal(event.currentTarget.value, 2, 2); }} />
    </Field>
    <Field label="Jurisdiction country" field="country">
      <input className={input} name="country" maxLength={100} defaultValue={rate.country} />
    </Field>
    <Field label="Jurisdiction state or region" field="region">
      <input className={input} name="region" maxLength={100} defaultValue={rate.region} />
    </Field>
    <Field label="Jurisdiction locality" field="locality">
      <input className={input} name="locality" maxLength={100} defaultValue={rate.locality} />
    </Field>
    <Field label="Rate note" field="note">
      <textarea className={input} name="note" maxLength={500} defaultValue={rate.note} />
    </Field>
  </div>;
}
