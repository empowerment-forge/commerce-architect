import type { AuthenticatedRequester } from "./client";

export const productTypes = { physical: "Physical", digital: "Digital", service: "Service" } as const;
export type ProductType = keyof typeof productTypes;

export type ProductInput = {
  name: string;
  description: string;
  sku: string;
  price: string;
  product_type: ProductType;
  stock_quantity: number;
  is_active: boolean;
};

export type ProductSummary = Omit<ProductInput, "description"> & {
  portable_id: string;
};
export type OperatorProduct = ProductSummary & Pick<ProductInput, "description"> & {
  created_at: string;
  updated_at: string;
};
export type ProductPage = { results: ProductSummary[]; page: number; has_more: boolean };

export function operatorProductsApi(request: AuthenticatedRequester, organizationId: number, signal: AbortSignal) {
  const base = `/api/operator/organizations/${organizationId}/products/`;
  const options = { signal, acceptJson: true, cache: "no-store" } as const;
  return {
    list: (query: string, page: number) => query.trim()
      ? request<ProductPage>(`${base}search/`, { ...options, method: "POST", body: { query, page } })
      : request<ProductPage>(`${base}?page=${page}`, options),
    detail: (id: string) => request<OperatorProduct>(`${base}${id}/`, options),
    create: (body: ProductInput) => request<OperatorProduct>(base, { ...options, method: "POST", body }),
    update: (id: string, body: Partial<ProductInput>) => request<OperatorProduct>(
      `${base}${id}/`, { ...options, method: "PATCH", body },
    ),
  };
}
