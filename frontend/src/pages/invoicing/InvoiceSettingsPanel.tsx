import { useEffect, useEffectEvent, useRef, useState } from "react";
import type { AuthenticatedRequester } from "../../api/client";
import { ValidationForm } from "../../components/ValidationForm";
import type { FormMessage } from "../../components/ValidationForm";
import { requestFieldErrors } from "../../components/validationMessages";
import type { ValidationErrors } from "../../components/validationMessages";
import { Feedback } from "../../components/Feedback";
import { invoiceApi } from "../../api/invoices";
import type { InvoiceSettings, Letterhead } from "../../api/invoices";
import { contactButton as button, contactInput as input } from "../ContactForm";
import { Field, LetterheadFields } from "./InvoiceFields";
import { InvoiceTaxSettings } from "./InvoiceTaxSettings";
import { errorMessage, useInvoiceOperation } from "./useInvoiceOperation";

export function InvoiceSettingsPanel({ organizationId, request, onAccessError, back, backLabel = "Back to invoices" }: {
  organizationId: number; request: AuthenticatedRequester; onAccessError: (error: unknown) => boolean; back: () => void; backLabel?: string;
}) {
  const [generation, setGeneration] = useState(0);
  const [loaded, setLoaded] = useState<{ generation: number; settings: InvoiceSettings | null }>();
  const accessError = useEffectEvent(onAccessError);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  useEffect(() => {
    const controller = new AbortController();
    invoiceApi(request, organizationId, controller.signal).settings().then(
      (settings) => { if (!controller.signal.aborted) setLoaded({ generation, settings }); },
      (error: unknown) => {
        if (!controller.signal.aborted && !accessError(error)) setLoaded({ generation, settings: null });
      },
    );
    return () => controller.abort();
  }, [generation, organizationId, request]);
  const current = loaded?.generation === generation ? loaded.settings : undefined;
  return (
    <div className="space-y-4">
      <button className={button} type="button" onClick={() => back()}>{backLabel}</button>
      <h3 className="text-lg font-semibold" tabIndex={-1} ref={heading}>Invoicing settings</h3>
      {current === undefined && <p role="status">Loading settings…</p>}
      {current === null && <div className="space-y-2">
        <button className={button} type="button" onClick={() => setGeneration(generation + 1)}>Retry settings</button>
        <Feedback tone="error">Could not load invoicing settings.</Feedback>
      </div>}
      {current && <>
        <SettingsForm initial={current} organizationId={organizationId} request={request} onAccessError={onAccessError} />
        <InvoiceTaxSettings initial={current} organizationId={organizationId} request={request} onAccessError={onAccessError} />
      </>}
    </div>
  );
}

function SettingsForm({ initial, organizationId, request, onAccessError }: {
  initial: InvoiceSettings; organizationId: number; request: AuthenticatedRequester; onAccessError: (error: unknown) => boolean;
}) {
  const [settings, setSettings] = useState(initial);
  const [letterhead, setLetterhead] = useState<Letterhead>(initial.letterhead);
  const [starting, setStarting] = useState(String(initial.starting_number));
  const fileInput = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File>();
  const [message, setMessage] = useState<(FormMessage & { errors?: ValidationErrors })>();
  const operation = useInvoiceOperation();

  function submit(action: "settings" | "upload" | "remove") {
    void operation.run(async (signal) => {
      setMessage(undefined);
      const api = invoiceApi(request, organizationId, signal);
      let next: InvoiceSettings;
      if (action === "upload" && file) {
        next = await api.uploadGraphic(file);
      } else if (action === "remove") {
        await api.removeGraphic();
        next = { ...settings, has_graphic: false };
      } else {
        next = await api.saveSettings({
          letterhead, ...(!settings.starting_number_locked && { starting_number: Number(starting) }),
        });
      }
      if (signal.aborted) return;
      setSettings(next);
      if (action === "settings") {
        setLetterhead(next.letterhead);
        setStarting(String(next.starting_number));
      } else {
        setFile(undefined);
        if (fileInput.current) fileInput.current.value = "";
      }
      setMessage({ tone: "success", text: action === "settings" ? "Settings saved." : action === "upload" ? "Graphic saved." : "Graphic removed." });
    }, (error) => {
      if (onAccessError(error)) return;
      setMessage({ tone: "error", text: errorMessage(error), errors: requestFieldErrors(error) });
    });
  }

  return (
    <ValidationForm className="space-y-3" autoComplete="off"
      actions={<div className="flex flex-wrap gap-2">
        <button className={button} type="submit" name="settings-action" value="settings" disabled={operation.pending}>
          Save settings
        </button>
        <button className={button} type="submit" name="settings-action" value="upload" formNoValidate
          disabled={!file || operation.pending}>Upload graphic</button>
        {settings.has_graphic && <button className={button} type="button" disabled={operation.pending}
          onClick={() => submit("remove")}>Remove graphic</button>}
      </div>}
      feedback={message} fieldErrors={message?.errors}
      onSubmit={(event) => {
        event.preventDefault();
        const trigger = (event.nativeEvent as SubmitEvent).submitter;
        if (trigger instanceof HTMLButtonElement && trigger.value === "upload") {
          if (file) submit("upload");
        } else {
          submit("settings");
        }
      }}>
      {operation.pending && <p role="status">Saving settings…</p>}
      <fieldset disabled={operation.pending} className="min-w-0 space-y-3">
        <LetterheadFields party={letterhead} change={setLetterhead} />
        <Field label="Starting invoice number" field="starting_number"><input className={input} type="number" min={1} max={999999999} step={1}
          required disabled={settings.starting_number_locked} value={starting}
          onChange={(event) => setStarting(event.target.value)} /></Field>
        {settings.starting_number_locked && <p>The starting number is locked after the first invoice is issued.</p>}
      </fieldset>
      <fieldset disabled={operation.pending} className="min-w-0 space-y-2 rounded border p-3">
        <legend>Company graphic</legend>
        <p>{settings.has_graphic ? "A graphic is configured." : "No graphic configured."} PNG or JPEG, up to 2 MiB and 2,000 pixels per side.</p>
        <Field label="Choose graphic" field="graphic"><input ref={fileInput} className={input} type="file" accept="image/png,image/jpeg"
          onChange={(event) => setFile(event.target.files?.[0])} /></Field>
      </fieldset>
    </ValidationForm>
  );
}
