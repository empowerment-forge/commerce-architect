import { apiRequest } from "./client";
import type { Product, ProductImage } from "../types/product";

export const PRODUCT_LIST_PATH = "/api/products/";

function isProductImage(value: unknown): value is ProductImage {
  const image = value as Partial<ProductImage> | null;
  return !!image && typeof image.portable_id === "string" && typeof image.url === "string"
    && typeof image.alt_text === "string" && Number.isInteger(image.sort_order)
    && typeof image.is_primary === "boolean";
}

function isProduct(value: unknown): value is Product {
  const product = value as Partial<Product> | null;
  return !!product && Number.isInteger(product.id) && typeof product.name === "string"
    && typeof product.description === "string" && typeof product.product_type === "string"
    && typeof product.price === "string" && typeof product.is_active === "boolean"
    && typeof product.created_at === "string" && Array.isArray(product.images)
    && product.images.every(isProductImage);
}

export async function getProducts(signal: AbortSignal): Promise<Product[]> {
  const products = await apiRequest<unknown>(PRODUCT_LIST_PATH, {
    acceptJson: true,
    cache: "no-store",
    credentials: "omit",
    expectedStatus: 200,
    signal,
  });
  if (!Array.isArray(products) || !products.every(isProduct)) {
    throw new Error("Invalid Product collection");
  }
  return products;
}
