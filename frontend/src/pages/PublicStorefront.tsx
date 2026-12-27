import { useCallback, useLayoutEffect, useState } from "react";

import { getStorefrontDescription } from "../api/storefront";
import { ProductListPage } from "./ProductListPage";

type StorefrontView = "loading" | "empty" | "products" | "error";

function StorefrontLoad({
  recheck, onUnavailable, onRetry,
}: {
  recheck: boolean;
  onUnavailable: () => void;
  onRetry: () => void;
}) {
  const [view, setView] = useState<StorefrontView>("loading");

  useLayoutEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    getStorefrontDescription(signal).then(({ showProducts }) => {
      if (signal.aborted) return;
      setView(showProducts ? (recheck ? "error" : "products") : "empty");
    }).catch(() => {
      if (!signal.aborted) setView("error");
    });

    const cancel = () => controller.abort();
    window.addEventListener("pagehide", cancel);
    return () => {
      window.removeEventListener("pagehide", cancel);
      cancel();
    };
  }, [recheck]);

  if (view === "empty") return null;
  if (view === "products") return <ProductListPage onUnavailable={onUnavailable} />;
  return (
    <main className="mx-auto max-w-6xl space-y-3 px-4 py-8 sm:px-6">
      {view === "loading" ? (
        <p role="status">Loading storefront…</p>
      ) : (
        <>
          <p role="alert">Unable to load the storefront right now.</p>
          <button
            className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium"
            onClick={onRetry}
            type="button"
          >
            Try again
          </button>
        </>
      )}
    </main>
  );
}

export function PublicStorefront() {
  const [load, setLoad] = useState({ attempt: 0, recheck: false });
  const recheck = useCallback(() => {
    setLoad(({ attempt }) => ({ attempt: attempt + 1, recheck: true }));
  }, []);
  const retry = useCallback(() => {
    setLoad(({ attempt }) => ({ attempt: attempt + 1, recheck: false }));
  }, []);

  return <StorefrontLoad key={load.attempt} recheck={load.recheck} onUnavailable={recheck} onRetry={retry} />;
}
