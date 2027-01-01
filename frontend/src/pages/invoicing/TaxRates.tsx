import type { TaxRate } from "../../api/invoices";
import { Feedback } from "../../components/Feedback";
import { contactButton as button } from "../ContactForm";
import { taxRateLabel } from "./invoicePresentation";
import type { useTaxRates } from "./useTaxRates";

export function TaxRatePaging({ listing }: { listing: ReturnType<typeof useTaxRates> }) {
  const { current, page, refresh, setPage } = listing;
  if (current === null) return <div className="space-y-2">
    <button type="button" className={button} onClick={refresh}>Retry tax rates</button>
    <Feedback tone="error" reveal={false}>Could not load tax rates.</Feedback>
  </div>;
  if (!current) return <p role="status">Loading tax rates…</p>;
  if (page === 1 && !current.has_more) return null;
  return <div className="flex flex-wrap items-center gap-2">
    <button type="button" className={button} disabled={page === 1} onClick={() => setPage(page - 1)}>Previous rate page</button>
    <span>Rate page {page}</span>
    <button type="button" className={button} disabled={!current.has_more} onClick={() => setPage(page + 1)}>Next rate page</button>
  </div>;
}

export function TaxRateOptions({ rates }: { rates: TaxRate[] }) {
  return rates.map((rate) => <option key={rate.id} value={rate.id}>{taxRateLabel(rate)}</option>);
}
