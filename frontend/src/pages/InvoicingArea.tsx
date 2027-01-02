import { useEffect, useEffectEvent, useRef, useState } from "react";
import { ApiError, SessionExpiredError } from "../api/client";
import type { AuthenticatedRequester } from "../api/client";
import { invoiceApi, invoiceStatuses } from "../api/invoices";
import type { Invoice, InvoicePage, InvoiceStatus } from "../api/invoices";
import { Feedback } from "../components/Feedback";
import type { FeedbackTone } from "../components/Feedback";
import { contactButton as button, contactInput as input } from "./ContactForm";
import { InvoiceEditor } from "./invoicing/InvoiceEditor";
import { Field } from "./invoicing/InvoiceFields";
import { displayDecimal, invoiceNumber, invoiceSearch } from "./invoicing/invoicePresentation";
import { InvoiceSettingsPanel } from "./invoicing/InvoiceSettingsPanel";
import { errorMessage, uncertain, useInvoiceOperation } from "./invoicing/useInvoiceOperation";

type Location = { kind: "list" } | { kind: "open"; id: string } | { kind: "invoice"; invoice: Invoice } | { kind: "settings" };
type Filters = { query: string; page: number; status: InvoiceStatus | "" };
type Result = { location: Location; filters: Filters; value: Invoice | InvoicePage | null };

export function InvoicingArea({ organizationId, request, permissions, onAuthorizationLost, onSignInAgain }: {
  organizationId: number; request: AuthenticatedRequester; permissions: string[];
  onAuthorizationLost: () => void; onSignInAgain: () => void;
}) {
  const [location, setLocation] = useState<Location>({ kind: "list" });
  const [filters, setFilters] = useState<Filters>({ query: "", page: 1, status: "" });
  const [search, setSearch] = useState("");
  const [result, setResult] = useState<Result>();
  const [notice, setNotice] = useState<{ text: string; tone: FeedbackTone }>();
  const heading = useRef<HTMLHeadingElement>(null);
  const operation = useInvoiceOperation();

  function onAccessError(error: unknown) {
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
  }

  const handleReadError = useEffectEvent((error: unknown, target: Location, applied: Filters) => {
    if (onAccessError(error)) return;
    if (target.kind === "open" && error instanceof ApiError && error.status === 404) {
      back("This invoice is unavailable.", false, "error");
    } else {
      setResult({ location: target, filters: applied, value: null });
    }
  });
  useEffect(() => heading.current?.focus(), [location]);
  useEffect(() => {
    if (location.kind !== "list" && location.kind !== "open") return;
    const controller = new AbortController();
    const api = invoiceApi(request, organizationId, controller.signal);
    const load = location.kind === "open" ? api.detail(location.id) : api.list(invoiceSearch(filters.query), filters.page, filters.status);
    load.then(
      (value) => { if (!controller.signal.aborted) setResult({ location, filters, value }); },
      (error: unknown) => { if (!controller.signal.aborted) handleReadError(error, location, filters); },
    );
    return () => controller.abort();
  }, [location, filters, request, organizationId]);

  function back(text = "", showRecentDrafts = false, tone: FeedbackTone = showRecentDrafts ? "warning" : "success") {
    if (showRecentDrafts) {
      setSearch("");
      setFilters({ query: "", page: 1, status: "draft" });
    }
    setNotice(text ? { text, tone } : undefined);
    setLocation({ kind: "list" });
  }

  function open(invoice: Invoice) {
    setNotice(undefined);
    setLocation({ kind: "invoice", invoice });
  }

  function create() {
    void operation.run(async (signal) => {
      const invoice = await invoiceApi(request, organizationId, signal).create();
      if (!signal.aborted) open(invoice);
    }, (error) => {
      if (onAccessError(error)) return;
      if (uncertain(error)) back("Creation could not be confirmed. Check the refreshed list before starting another draft.", true);
      else setNotice({ text: errorMessage(error), tone: "error" });
    });
  }

  const current = result?.location === location && result.filters === filters ? result.value : undefined;
  const props = { organizationId, request, onAccessError, back };
  if (location.kind === "settings") return <InvoiceSettingsPanel {...props} />;
  const invoice = location.kind === "invoice" ? location.invoice : current && "id" in current ? current : undefined;
  if (invoice) return <InvoiceEditor key={invoice.id} {...props} initial={invoice} permissions={permissions} open={open} />;
  if (location.kind === "open") return (
    <div className="space-y-3">
      <button className={button} type="button" onClick={() => back()}>Back to invoices</button>
      {current === null ? <>
        <button className={button} type="button" onClick={() => setLocation({ ...location })}>Retry invoice</button>
        <Feedback tone="error">Could not load the invoice.</Feedback>
      </> : <p role="status">Loading invoice…</p>}
    </div>
  );
  const page = current && "results" in current ? current : undefined;
  return (
    <div className="space-y-4">
      <h3 className="text-lg font-semibold" tabIndex={-1} ref={heading}>Invoicing</h3>
      <div className="flex flex-wrap gap-2">
        {permissions.includes("invoices.edit") &&
          <button className={button} type="button" disabled={operation.pending || !page} onClick={create}>New draft</button>}
        {permissions.includes("invoices.configure") &&
          <button className={button} type="button" disabled={operation.pending}
            onClick={() => setLocation({ kind: "settings" })}>Invoicing settings</button>}
      </div>
      <form className="flex flex-wrap items-end gap-2" autoComplete="off" onSubmit={(event) => {
        event.preventDefault();
        setFilters({ ...filters, query: search.trim(), page: 1 });
      }}>
        <Field label="Search invoices"><input className={input} type="search" value={search} maxLength={255}
          onChange={(event) => setSearch(event.target.value)} /></Field>
        <button className={button} type="submit">Search</button>
        <Field label="Invoice status"><select className={input} value={filters.status} onChange={(event) =>
          setFilters({ ...filters, page: 1, status: event.target.value as Filters["status"] })}>
          <option value="">All statuses</option>
          {Object.entries(invoiceStatuses).map(([value, label]) => <option value={value} key={value}>{label}</option>)}
        </select></Field>
      </form>
      {notice && <Feedback key={notice.text} tone={notice.tone} dismissible>{notice.text}</Feedback>}
      {operation.pending && <p role="status">Creating draft…</p>}
      {current === undefined && <p role="status">Loading invoices…</p>}
      {current === null && <div className="space-y-2">
        <button className={button} type="button" onClick={() => setLocation({ kind: "list" })}>Retry invoices</button>
        <Feedback tone="error">Could not load invoices.</Feedback>
      </div>}
      {page && <>
        {!page.results.length && <p>{filters.query || filters.status || filters.page > 1
          ? "No invoices match this page or filter." : "No invoices yet."}</p>}
        <ul className="space-y-2">
          {page.results.map((row) => <li className="rounded border border-slate-200 p-3" key={row.id}>
            <button type="button" className="max-w-full break-words text-left font-semibold text-blue-900 underline"
              disabled={operation.pending} onClick={() => setLocation({ kind: "open", id: row.id })}>
              {row.number === null ? "Draft" : `Invoice ${invoiceNumber(row.number)}`}{row.bill_to_display_name ? ` · ${row.bill_to_display_name}` : ""}
            </button>
            <p className="break-words text-sm text-slate-700">{row.number !== null && `${invoiceStatuses[row.status]} · `}
              {row.invoice_date && `${row.invoice_date} · `}{row.reference_number && `${row.reference_number} · `}
              {row.currency} {displayDecimal(row.total_due, 2)}</p>
          </li>)}
        </ul>
        {(page.has_more || filters.page > 1) && <nav className="flex flex-wrap items-center gap-2" aria-label="Invoice pages">
          <button className={button} type="button" disabled={filters.page === 1}
            onClick={() => setFilters({ ...filters, page: filters.page - 1 })}>Previous page</button>
          <span>Page {filters.page}</span>
          <button className={button} type="button" disabled={!page.has_more}
            onClick={() => setFilters({ ...filters, page: filters.page + 1 })}>Next page</button>
        </nav>}
      </>}
    </div>
  );
}
