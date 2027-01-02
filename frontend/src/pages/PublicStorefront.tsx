import { useCallback, useLayoutEffect, useState } from "react";
import { Feedback } from "../components/Feedback";
import type { ReactNode } from "react";

import type { WebsiteHeader } from "../api/storefront";
import { defaultWebsiteHeader, getInstallationDescription, getPublicCustomerIdentity } from "../api/storefront";
import { ProductListPage } from "./ProductListPage";

type StorefrontView = "loading" | "setup" | "empty" | "products" | "error";

export function PublicStorefront({ renderShell }: {
  renderShell?: (showControls: boolean, customerIdentityEnabled: boolean, header: WebsiteHeader) => ReactNode;
}) {
  const [customerIdentityEnabled, setCustomerIdentityEnabled] = useState(false);
  const hasShell = Boolean(renderShell);
  const [header, setHeader] = useState(defaultWebsiteHeader);
  const [view, setView] = useState<StorefrontView>("loading");
  const [load, setLoad] = useState({ attempt: 0, recheck: false });

  useLayoutEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    getInstallationDescription(signal).then((description) => {
      if (signal.aborted) return;
      if (description.setupPending) setView("setup");
      else {
        setHeader(description.header);
        setView(description.showProducts ? (load.recheck ? "error" : "products") : "empty");
      }
    }).catch(() => {
      if (!signal.aborted) setView("error");
    });

    if (hasShell) {
      getPublicCustomerIdentity(signal).then((enabled) => {
        if (!signal.aborted) setCustomerIdentityEnabled(enabled);
      }).catch(() => {
        if (!signal.aborted) setCustomerIdentityEnabled(false);
      });
    }

    const cancel = () => controller.abort();
    window.addEventListener("pagehide", cancel);
    return () => {
      window.removeEventListener("pagehide", cancel);
      cancel();
    };
  }, [hasShell, load]);

  const reload = useCallback((recheck: boolean) => {
    setView("loading");
    setCustomerIdentityEnabled(false);
    setLoad(({ attempt }) => ({ attempt: attempt + 1, recheck }));
  }, []);
  const recheckProducts = useCallback(() => reload(true), [reload]);

  return (
    <>
      {renderShell?.(view !== "setup" && (view !== "loading" || load.attempt > 0), customerIdentityEnabled, header)}
      {view === "setup" && (
        <main className="mx-auto max-w-6xl space-y-3 px-4 py-12 sm:px-6">
          <h2 className="text-2xl font-semibold">Coming soon</h2>
          <p className="text-slate-600">This site is currently being prepared.</p>
        </main>
      )}
      {view === "products" && <ProductListPage onUnavailable={recheckProducts} />}
      {(view === "loading" || view === "error") && (
        <main className="mx-auto max-w-6xl space-y-3 px-4 py-8 sm:px-6">
          {view === "loading" ? (
            <p role="status">Loading storefront…</p>
          ) : (
            <>
              <button
                className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium"
                onClick={() => reload(false)}
                type="button"
              >
                Try again
              </button>
              <Feedback tone="error">Unable to load the storefront right now.</Feedback>
            </>
          )}
        </main>
      )}
    </>
  );
}
