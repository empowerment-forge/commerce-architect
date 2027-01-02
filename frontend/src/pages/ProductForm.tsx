import { useId, useState } from "react";

import { productTypes } from "../api/operatorProducts";
import type { OperatorProduct, ProductInput, ProductType } from "../api/operatorProducts";
import { ValidationField, ValidationForm } from "../components/ValidationForm";
import type { FormMessage } from "../components/ValidationForm";
import type { ValidationErrors } from "../components/validationMessages";

export const productButton = "rounded-md border border-slate-300 bg-white px-4 py-2 text-sm font-medium disabled:opacity-50";
export const productInput = "mt-1 w-full rounded-md border border-slate-300 px-3 py-2";

type Draft = Omit<ProductInput, "stock_quantity"> & { stock_quantity: string };
const fields = ["name", "description", "sku", "price", "product_type", "stock_quantity", "is_active"] as const;

function makeDraft(product?: OperatorProduct): Draft {
  return {
    name: product?.name ?? "",
    description: product?.description ?? "",
    sku: product?.sku ?? "",
    price: product?.price ?? "",
    product_type: product?.product_type ?? "physical",
    stock_quantity: product?.product_type === "physical" ? String(product.stock_quantity) : "",
    is_active: product?.is_active ?? true,
  };
}

function normalizedPrice(value: string) {
  const price = value.trim();
  if (!/^(?:[0-9]+(?:\.[0-9]{0,2})?|\.[0-9]{1,2})$/.test(price)) return null;
  const [whole, fraction = ""] = price.split(".");
  const dollars = whole.replace(/^0+/, "") || "0";
  return dollars.length <= 8 ? `${dollars}.${fraction.padEnd(2, "0")}` : null;
}

export function ProductForm({ product, pending, message, serverErrors, cancel, save }: {
  product?: OperatorProduct;
  pending: boolean;
  message: FormMessage | null;
  serverErrors: ValidationErrors;
  cancel: () => void;
  save: (input: ProductInput, changes: Partial<ProductInput>) => void;
}) {
  const [initial] = useState(() => makeDraft(product));
  const [draft, setDraft] = useState(initial);
  const [clearStock, setClearStock] = useState(false);
  const [localErrors, setLocalErrors] = useState<ValidationErrors | null>(null);
  const help = useId();
  const physical = draft.product_type === "physical";
  const requiresClear = !physical && (product?.stock_quantity ?? 0) > 0;
  const transitioningToPhysical = physical && product && product.product_type !== "physical";

  function change<K extends keyof Draft>(field: K, value: Draft[K]) {
    setDraft((previous) => ({ ...previous, [field]: value }));
  }

  function submit() {
    if (pending) return;
    const edited = (field: keyof Draft) => !product || draft[field] !== initial[field];
    const name = draft.name.trim();
    const price = normalizedPrice(draft.price);
    const stock = physical ? Number(draft.stock_quantity) : 0;
    const errors: ValidationErrors = {};
    if (edited("name") && (!name || [...name].length > 255)) errors.name = ["Enter a name of 1 to 255 characters."];
    if (edited("description") && new TextEncoder().encode(draft.description).length > 1024 * 1024) {
      errors.description = ["Enter a description of at most 1 MiB in UTF-8."];
    }
    if (edited("sku") && !/^[A-Z0-9][A-Z0-9._-]{0,63}$/.test(draft.sku)) {
      errors.sku = ["Enter a SKU using the permitted characters."];
    }
    if (edited("price") && price === null) errors.price = ["Enter a USD price from 0.00 to 99999999.99 with up to two decimal places."];
    if (physical && (transitioningToPhysical || edited("stock_quantity")) &&
      (!/^[0-9]+$/.test(draft.stock_quantity) || stock > 2_147_483_647)) {
      errors.stock_quantity = ["Enter a whole quantity from 0 to 2,147,483,647."];
    }
    if (requiresClear && !clearStock) errors.stock_quantity = ["Confirm that you want to clear the stored stock."];
    if (Object.keys(errors).length) {
      setLocalErrors(errors);
      return;
    }
    setLocalErrors(null);
    const input = { ...draft, name, price: price ?? draft.price, stock_quantity: stock };
    const changes = Object.fromEntries(fields
      .filter((field) => product && (field === "stock_quantity"
        ? transitioningToPhysical || (physical || clearStock) && stock !== product.stock_quantity
        : edited(field) && input[field] !== product[field]))
      .map((field) => [field, input[field]]));
    save(input, changes);
  }

  return (
    <ValidationForm className="space-y-3" noValidate summarizeFields
      feedback={localErrors ? null : message} fieldErrors={localErrors ?? serverErrors}
      onSubmit={(event) => { event.preventDefault(); submit(); }}>
      <fieldset className="space-y-3" disabled={pending}>
        <div>
          <ValidationField label="Name">
            <input className={productInput} name="name" required value={draft.name}
              onChange={(event) => change("name", event.target.value)} />
          </ValidationField>
        </div>
        <div>
          <ValidationField label="Description">
            <textarea className={productInput} name="description" rows={4} value={draft.description}
              onChange={(event) => change("description", event.target.value)} />
          </ValidationField>
        </div>
        <div>
          <ValidationField label="SKU">
            <input aria-describedby={`${help}-sku`} className={productInput} name="sku" required value={draft.sku}
              onChange={(event) => change("sku", event.target.value)} />
          </ValidationField>
          <p className="mt-1 text-sm text-slate-600" id={`${help}-sku`}>
            Use 1 to 64 uppercase letters, digits, dots, underscores or hyphens. Start with a letter or digit.
          </p>
        </div>
        <div>
          <ValidationField label="Price (USD)">
            <input className={productInput} inputMode="decimal" name="price" required value={draft.price}
              onBlur={() => {
                const price = normalizedPrice(draft.price);
                if (price !== null) change("price", price);
              }}
              onChange={(event) => change("price", event.target.value)} />
          </ValidationField>
        </div>
        <div>
          <ValidationField label="Product type">
            <select className={productInput} name="product_type" value={draft.product_type}
              onChange={(event) => {
                change("product_type", event.target.value as ProductType);
                setClearStock(false);
                setLocalErrors(null);
              }}>
              {Object.entries(productTypes).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </ValidationField>
        </div>
        {physical && <div>
          <ValidationField label="Stock quantity">
            <input className={productInput} inputMode="numeric" name="stock_quantity" required value={draft.stock_quantity}
              onChange={(event) => change("stock_quantity", event.target.value)} />
          </ValidationField>
        </div>}
        {requiresClear && <div>
          <ValidationField field="stock_quantity" label="Clear stored stock on save">
            <input type="checkbox" aria-describedby={`${help}-clear`} checked={clearStock}
              onChange={(event) => setClearStock(event.target.checked)} />
          </ValidationField>
          <p className="mt-1 text-sm text-slate-600" id={`${help}-clear`}>
            Digital products and services use no physical inventory. Saving will set stored stock to zero.
          </p>
        </div>}
        <div>
          <div className="flex flex-row-reverse justify-end gap-2">
            <ValidationField label="Active">
              <input aria-describedby={`${help}-active`} checked={draft.is_active} name="is_active" type="checkbox"
                onChange={(event) => change("is_active", event.target.checked)} />
            </ValidationField>
          </div>
          <p className="mt-1 text-sm text-slate-600" id={`${help}-active`}>
            Active products of every type can appear when your public storefront’s Products section is shown.
          </p>
        </div>
        <div className="flex gap-2">
          <button className={productButton} type="submit">Save product</button>
          <button className={productButton} type="button" onClick={cancel}>Cancel</button>
        </div>
      </fieldset>
      {pending && <p role="status">Saving product…</p>}
    </ValidationForm>
  );
}
