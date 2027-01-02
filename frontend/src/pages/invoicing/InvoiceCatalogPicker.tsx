import { useEffect, useEffectEvent, useId, useRef, useState } from "react";

import { invoiceApi } from "../../api/invoices";
import type { InvoiceCatalogItem, InvoiceCatalogPage } from "../../api/invoices";
import { productTypes } from "../../api/operatorProducts";
import { Feedback } from "../../components/Feedback";
import { contactButton as button, contactInput as input } from "../ContactForm";
import type { TaxRateAccess } from "./useTaxRates";

export function InvoiceCatalogPicker({ organizationId, request, onAccessError, apply, close }: TaxRateAccess & {
  apply: (item: InvoiceCatalogItem) => void;
  close: () => void;
}) {
  const id = useId();
  const searchField = useRef<HTMLInputElement>(null);
  const [text, setText] = useState("");
  const [filters, setFilters] = useState({ query: "", page: 1 });
  const [loaded, setLoaded] = useState<{ filters: typeof filters; result: InvoiceCatalogPage | null }>();
  const handleError = useEffectEvent(onAccessError);

  useEffect(() => searchField.current?.focus(), []);
  useEffect(() => {
    const controller = new AbortController();
    invoiceApi(request, organizationId, controller.signal).searchCatalog(filters.query, filters.page).then(
      (result) => {
        if (!controller.signal.aborted) setLoaded({ filters, result });
      },
      (error: unknown) => {
        if (!controller.signal.aborted && !handleError(error)) setLoaded({ filters, result: null });
      },
    );
    return () => controller.abort();
  }, [filters, organizationId, request]);

  const result = loaded?.filters === filters ? loaded.result : undefined;
  const search = () => setFilters({ query: text, page: 1 });

  return (
    <section className="space-y-3 rounded border p-3" aria-label="Choose a catalog item">
      <div className="flex flex-wrap items-end gap-2">
        <div className="min-w-0 flex-1">
          <label className="block text-sm font-medium" htmlFor={id}>Find an item by name or SKU</label>
          <input className={input} id={id} ref={searchField} type="search" value={text}
            onChange={(event) => setText([...event.target.value].slice(0, 255).join(""))}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                search();
              }
            }} />
        </div>
        <button className={button} type="button" onClick={search}>Search catalog</button>
      </div>
      {result === undefined && <p role="status">Loading catalog items…</p>}
      {result === null && <>
        <Feedback tone="error">Could not load catalog items.</Feedback>
        <button className={button} type="button" onClick={() => setFilters({ ...filters })}>Retry catalog</button>
      </>}
      {result && <>
        {result.results.length === 0 && <p role="status">{filters.query.trim() ? "No matching catalog items." :
          filters.page > 1 ? "No items on this page." : "No active catalog items. You can add a line manually."}</p>}
        <ul className="space-y-1">
          {result.results.map((item) => <li key={item.sku}>
            <button className={button} type="button" onClick={() => apply(item)}>
              {item.name} · {item.sku} · {productTypes[item.product_type]} · {"$"}{item.price}
            </button>
          </li>)}
        </ul>
        <div className="flex flex-wrap gap-2">
          {filters.page > 1 && <button className={button} type="button"
            onClick={() => setFilters({ ...filters, page: filters.page - 1 })}>Previous items</button>}
          {result.has_more && <button className={button} type="button"
            onClick={() => setFilters({ ...filters, page: filters.page + 1 })}>More items</button>}
        </div>
      </>}
      <button className={button} type="button" onClick={close}>Close catalog picker</button>
    </section>
  );
}
