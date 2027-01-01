import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { ApiError } from "../../api/client";
import type { AuthenticatedRequester } from "../../api/client";
import { Feedback } from "../../components/Feedback";
import { invoiceApi } from "../../api/invoices";
import type { Invoice } from "../../api/invoices";
import { contactButton as button } from "../ContactForm";
import { InvoiceActionGroup } from "./InvoiceActionGroup";
import { invoiceNumber } from "./invoicePresentation";
import { errorMessage, useInvoiceOperation } from "./useInvoiceOperation";

export function InvoicePDF({ invoice, organizationId, request, disabled, onAccessError, onConflict, children }: {
  invoice: Invoice; organizationId: number; request: AuthenticatedRequester; disabled: boolean;
  onAccessError: (error: unknown) => boolean; onConflict: () => Promise<void>; children?: ReactNode;
}) {
  const operation = useInvoiceOperation();
  const [preview, setPreview] = useState<{ url: string; print: boolean }>();
  const [message, setMessage] = useState<{ text: string; warning?: boolean }>();
  const urls = useRef(new Set<string>());
  const iframe = useRef<HTMLIFrameElement>(null);

  useEffect(() => {
    const active = urls.current;
    return () => {
      for (const url of active) URL.revokeObjectURL(url);
      active.clear();
    };
  }, []);
  useEffect(() => () => {
    if (preview && urls.current.delete(preview.url)) URL.revokeObjectURL(preview.url);
  }, [preview]);

  const number = invoice.number === null ? null : invoiceNumber(invoice.number);
  const previewTitle = number === null ? "Draft invoice PDF preview"
    : `Invoice ${number} ${invoice.status === "void" ? "void" : "official"} PDF preview`;

  function fetchPDF(action: "preview" | "download" | "print" | "original") {
    void operation.run(async (signal) => {
      setMessage(undefined);
      const mode = action === "print" ? "preview" : action;
      const pdf = await invoiceApi(request, organizationId, signal).pdf(invoice, mode);
      if (signal.aborted) return;
      const url = URL.createObjectURL(pdf);
      urls.current.add(url);
      if (action === "download" || action === "original") {
        const suffix = action === "original" ? "-original" : invoice.status === "void" ? "-void" : "";
        const name = number === null ? `invoice-draft-${invoice.id.slice(0, 8)}` : `invoice-${number}${suffix}`;
        const link = document.createElement("a");
        link.href = url;
        link.download = `${name}.pdf`;
        document.body.append(link);
        link.click();
        link.remove();
        window.setTimeout(() => { if (urls.current.delete(url)) URL.revokeObjectURL(url); }, 1000);
      } else {
        setPreview({ url, print: action === "print" });
      }
    }, async (error) => {
      if (onAccessError(error)) return;
      if (error instanceof ApiError && error.status === 409) {
        setPreview(undefined);
        await onConflict();
        return;
      }
      setMessage({ text: errorMessage(error) });
    });
  }
  return (
    <section aria-label="Invoice PDF" className="space-y-2">
      <InvoiceActionGroup label={invoice.status === "draft" ? "PDF actions" : undefined}>
        {(["preview", "download", "print"] as const).map((action) =>
          <button key={action} className={button} type="button" disabled={disabled || operation.pending}
            onClick={() => fetchPDF(action)}>{action[0].toUpperCase() + action.slice(1)} PDF</button>)}
        {invoice.status === "void" && <button className={button} type="button" disabled={disabled || operation.pending}
          onClick={() => fetchPDF("original")}>Download original historical PDF</button>}
      </InvoiceActionGroup>
      {children}
      {operation.pending && <p role="status">Retrieving PDF…</p>}
      {message && <Feedback tone={message.warning ? "warning" : "error"} dismissible>{message.text}</Feedback>}
      {preview && <>
        <div className="flex flex-wrap items-center gap-2">
          <p>{invoice.status === "draft" ? `Draft PDF · saved revision ${invoice.revision}` : `${invoice.status === "void" ? "Void" : "Official"} PDF`}</p>
          <button className={button} type="button" onClick={() => { operation.cancel(); setPreview(undefined); }}>Close PDF</button>
        </div>
        <iframe key={preview.url} ref={iframe} src={preview.url} title={previewTitle}
          className="h-[65vh] min-h-64 w-full rounded border" onLoad={() => {
            if (!preview.print) return;
            try {
              iframe.current?.contentWindow?.focus();
              iframe.current?.contentWindow?.print();
            } catch {
              setMessage({ text: "Use Print in the PDF viewer.", warning: true });
            }
          }} />
        {preview.print && <p>Use the PDF viewer’s print control if the print dialog does not open.</p>}
      </>}
    </section>
  );
}
