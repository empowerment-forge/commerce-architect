import { useEffectEvent, useLayoutEffect, useRef, useState } from "react";

import { ApiError, SessionExpiredError } from "../api/client";
import type { AuthenticatedRequester } from "../api/client";
import { operatorProductsApi } from "../api/operatorProducts";
import type { OperatorProduct, ProductInput, ProductPage, ProductSummary } from "../api/operatorProducts";
import { Feedback } from "../components/Feedback";
import type { FormMessage } from "../components/ValidationForm";
import { flattenValidationErrors, noFieldErrors } from "../components/validationMessages";
import { ProductForm, productButton, productInput } from "./ProductForm";

type Location = { kind: "list" } | { kind: "open"; id: string } | { kind: "detail"; product: OperatorProduct }
  | { kind: "form"; product?: OperatorProduct };
type ReadResult = { target: Location; query: string; page: number; data: ProductPage | null };
type Props = {
  organizationId: number;
  permissions: string[];
  request: AuthenticatedRequester;
  onAuthorizationLost: () => void;
  onSignInAgain: () => void;
};

function productValues(product: ProductSummary) {
  return [
    product.sku, product.product_type === "service" ? "Service" : "Physical",
    `$${product.price}`, product.stock_quantity, product.is_active ? "Active" : "Inactive",
  ];
}

const columns = ["SKU", "Product type", "Price (USD)", "Stock quantity", "Status"];

export function ProductsArea({ organizationId, permissions, request, onAuthorizationLost, onSignInAgain }: Props) {
  const canEdit = permissions.includes("product_commerce.products.edit");
  const [location, setLocation] = useState<Location>({ kind: "list" });
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [result, setResult] = useState<ReadResult | null>(null);
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState<FormMessage | null>(null);
  const [errors, setErrors] = useState(noFieldErrors);
  const mutation = useRef<AbortController | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);

  function go(target: Location, feedback: FormMessage | null = null) {
    setLocation(target);
    setNotice(feedback);
    setErrors(noFieldErrors);
  }

  function productMissing() {
    go({ kind: "list" }, { tone: "error", text: "This product is unavailable." });
  }

  function handleAccessError(error: unknown) {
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

  const handleReadError = useEffectEvent((error: unknown, target: Location, search: string, number: number) => {
    if (handleAccessError(error)) return;
    if (target.kind === "open" && error instanceof ApiError && error.status === 404) {
      productMissing();
    } else {
      setResult({ target, query: search, page: number, data: null });
    }
  });

  useLayoutEffect(() => () => mutation.current?.abort(), []);
  useLayoutEffect(() => { heading.current?.focus(); }, [location]);

  useLayoutEffect(() => {
    if (location.kind !== "list" && location.kind !== "open") return;
    const controller = new AbortController();
    const api = operatorProductsApi(request, organizationId, controller.signal);
    const load = () => {
      const operation = location.kind === "open" ? api.detail(location.id) : api.list(query, page);
      operation.then(
        (data) => {
          if (controller.signal.aborted) return;
          if ("portable_id" in data) go({ kind: "detail", product: data });
          else setResult({ target: location, query, page, data });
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

  async function save(input: ProductInput, changes: Partial<ProductInput>) {
    if (mutation.current || !canEdit || location.kind !== "form") return;
    const product = location.product;
    const controller = new AbortController();
    mutation.current = controller;
    const api = operatorProductsApi(request, organizationId, controller.signal);
    setPending(true);
    setNotice(null);
    setErrors(noFieldErrors);
    try {
      const saved = product
        ? await (Object.keys(changes).length ? api.update(product.portable_id, changes) : api.detail(product.portable_id))
        : await api.create(input);
      if (controller.signal.aborted) return;
      go({ kind: "detail", product: saved }, { tone: "success", text: "Product saved." });
    } catch (error) {
      if (controller.signal.aborted || handleAccessError(error)) return;
      if (error instanceof ApiError && error.status === 404) productMissing();
      else if (error instanceof ApiError && error.status === 400) {
        setErrors(flattenValidationErrors(error.body.errors));
        setNotice({ tone: "error", text: "Check the product fields and try again." });
      } else {
        let text = product ? "Product could not be saved. Try again."
          : "Product could not be saved. Search by SKU to verify the outcome before trying again.";
        if (error instanceof ApiError && error.body.code === "catalog_busy") {
          text = "The catalog is busy. Refresh the product data and try again.";
        } else if (error instanceof ApiError && error.body.code === "product_type_read_only") {
          text = "Service products are read-only. Return to the list and reopen the product.";
        }
        setNotice({ tone: "error", text });
      }
    } finally {
      if (!controller.signal.aborted) {
        mutation.current = null;
        setPending(false);
      }
    }
  }

  const current = result?.target === location && result.query === query && result.page === page ? result : null;
  const list = current?.data;
  const headingText = {
    list: "Products", open: "Product details",
    detail: location.kind === "detail" ? location.product.name : "",
    form: location.kind === "form" && location.product ? "Edit product" : "New product",
  }[location.kind];
  const back = () => go({ kind: "list" });
  function search(value: string) {
    setQuery([...value].slice(0, 255).join(""));
    setPage(1);
    setResult(null);
    setNotice(null);
  }

  return (
    <div className="min-w-0 space-y-3">
      <h3 className="break-words text-lg font-semibold" ref={heading} tabIndex={-1}>{headingText}</h3>
      {location.kind !== "form" && notice && <Feedback tone={notice.tone}>{notice.text}</Feedback>}
      {location.kind === "list" && <>
        <div className="flex flex-wrap items-end gap-2">
          <div className="min-w-0 flex-1 basis-48">
            <label className="block text-sm font-medium" htmlFor="product-search">Search products</label>
            <input autoComplete="off" className={productInput} id="product-search"
              onChange={(event) => search(event.target.value)}
              type="search" value={query} />
          </div>
          {query && <button className={productButton} type="button" onClick={() => search("")}>Clear search</button>}
          {canEdit && <button className={productButton} type="button" onClick={() => go({ kind: "form" })}>New product</button>}
        </div>
        {list && <>
          {list.results.length ? <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead><tr>{["Name", ...columns].map((label) =>
                <th className="px-2 py-2" key={label} scope="col">{label}</th>)}</tr></thead>
              <tbody className="divide-y divide-slate-200">
                {list.results.map((product) => <tr key={product.portable_id}>
                  <th className="px-2 py-2 font-medium" scope="row">
                    <button className="break-words text-left underline" type="button"
                      onClick={() => go({ kind: "open", id: product.portable_id })}>{product.name}</button>
                  </th>
                  {productValues(product).map((value, index) =>
                    <td className="break-words px-2 py-2" key={columns[index]}>{value}</td>)}
                </tr>)}
              </tbody>
            </table>
          </div> : <p role="status">{page > 1 ? "No products on this page." : query.trim() ? "No matching products." : "No products yet."}</p>}
          {(page > 1 || list.has_more) && <nav aria-label="Product pages" className="flex flex-wrap items-center gap-2">
            <button className={productButton} disabled={page === 1} type="button"
              onClick={() => { setResult(null); setPage(page - 1); }}>Previous page</button>
            <span>Page {page}</span>
            <button className={productButton} disabled={!list.has_more} type="button"
              onClick={() => { setResult(null); setPage(page + 1); }}>Next page</button>
          </nav>}
        </>}
      </>}
      {(location.kind === "open" || location.kind === "detail") &&
        <button className={productButton} type="button" onClick={back}>Back to products</button>}
      {(location.kind === "list" || location.kind === "open") && !current &&
        <p role="status">{location.kind === "list" ? "Loading products…" : "Loading product…"}</p>}
      {current && !current.data && <>
        <button className={productButton} type="button" onClick={() => go({ ...location })}>Try again</button>
        <Feedback tone="error">Products could not be loaded.</Feedback>
      </>}
      {location.kind === "detail" && <>
        {canEdit && location.product.product_type === "physical" &&
          <button className={productButton} type="button" onClick={() => go({ kind: "form", product: location.product })}>Edit</button>}
        <dl className="space-y-3">
          {[...productValues(location.product), location.product.description].map((value, index) =>
            <div key={index}>
              <dt className="text-sm font-medium">{[...columns, "Description"][index]}</dt>
              <dd className="whitespace-pre-wrap break-words">{value === "" ? "—" : value}</dd>
            </div>)}
        </dl>
      </>}
      {canEdit && location.kind === "form" &&
        <ProductForm product={location.product} pending={pending} message={notice} serverErrors={errors}
          cancel={() => location.product ? go({ kind: "detail", product: location.product }) : back()}
          save={(input, changes) => void save(input, changes)} />}
    </div>
  );
}
