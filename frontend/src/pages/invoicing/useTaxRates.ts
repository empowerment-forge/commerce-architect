import { useEffect, useEffectEvent, useState } from "react";
import type { AuthenticatedRequester } from "../../api/client";
import { invoiceApi } from "../../api/invoices";
import type { TaxRatePage } from "../../api/invoices";

export type TaxRateAccess = {
  organizationId: number;
  request: AuthenticatedRequester;
  onAccessError: (error: unknown) => boolean;
};

export function useTaxRates({ organizationId, request, onAccessError }: TaxRateAccess, scope: "all" | "active") {
  const [page, setPage] = useState(1);
  const [generation, setGeneration] = useState(0);
  const [data, setData] = useState<{ page: number; generation: number; result: TaxRatePage | null }>();
  const accessError = useEffectEvent(onAccessError);
  useEffect(() => {
    const controller = new AbortController();
    invoiceApi(request, organizationId, controller.signal).taxRates(page, scope).then(
      (result) => {
        if (!controller.signal.aborted) setData({ page, generation, result });
      },
      (error: unknown) => {
        if (!controller.signal.aborted && !accessError(error)) setData({ page, generation, result: null });
      },
    );
    return () => controller.abort();
  }, [generation, organizationId, page, request, scope]);
  const current = data?.page === page && data.generation === generation ? data.result : undefined;
  return {
    page, setPage, current,
    defaultLineTaxable: data?.result?.default_line_taxable,
    refresh: () => setGeneration((value) => value + 1),
  };
}
