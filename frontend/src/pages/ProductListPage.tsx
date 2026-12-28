import { useLayoutEffect, useState } from "react";

import { ApiError } from "../api/client";
import { getProducts } from "../api/products";
import { ProductCard } from "../components/ProductCard";
import type { Product } from "../types/product";

export function ProductListPage({ onUnavailable }: { onUnavailable: () => void }) {
  const [products, setProducts] = useState<Product[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useLayoutEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;

    async function loadProducts() {
      try {
        const data = await getProducts(signal);
        if (!signal.aborted) setProducts(data);
      } catch (error) {
        if (signal.aborted) return;
        setProducts([]);
        if (error instanceof ApiError && (
          (error.status === 404 && error.body.code === "storefront_section_unavailable")
          || (error.status === 503 && ["catalog_not_configured", "installation_uninitialized"].includes(error.body.code ?? ""))
        )) {
          onUnavailable();
          return;
        }
        setError("Unable to load products right now. Please try again later.");
      } finally {
        if (!signal.aborted) setIsLoading(false);
      }
    }

    void loadProducts();
    const cancel = () => controller.abort();
    window.addEventListener("pagehide", cancel);
    return () => {
      window.removeEventListener("pagehide", cancel);
      cancel();
    };
  }, [onUnavailable]);

  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6 lg:px-8">
      <header className="mb-8">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
          Products
        </h1>
        <p className="mt-2 text-sm text-slate-600">
          Explore our currently available catalog.
        </p>
      </header>

      {isLoading && (
        <div className="rounded-lg border border-slate-200 bg-white p-8 text-center text-slate-600 shadow-sm">
          Loading products...
        </div>
      )}

      {!isLoading && error && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-8 text-center text-red-700">
          {error}
        </div>
      )}

      {!isLoading && !error && products.length === 0 && (
        <div className="rounded-lg border border-slate-200 bg-white p-8 text-center text-slate-600 shadow-sm">
          No products available.
        </div>
      )}

      {!isLoading && !error && products.length > 0 && (
        <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {products.map((product) => (
            <ProductCard key={product.id} product={product} />
          ))}
        </section>
      )}
    </main>
  );
}
