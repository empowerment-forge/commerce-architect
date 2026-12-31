import { useEffect, useEffectEvent, useRef, useState } from "react";
import type { AuthenticatedRequester } from "../../api/client";
import { invoiceApi } from "../../api/invoices";
import type { InvoiceSettings, Letterhead } from "../../api/invoices";
import { contactButton as button, contactInput as input } from "../ContactForm";
import { Field, LetterheadFields } from "./InvoiceFields";
import { errorMessage, fieldMessages, useInvoiceOperation } from "./useInvoiceOperation";

export function InvoiceSettingsPanel({ organizationId, request, onAccessError, back }: {
  organizationId: number; request: AuthenticatedRequester; onAccessError: (error: unknown) => boolean; back: () => void;
}) {
  const [generation, setGeneration] = useState(0);
  const [loaded, setLoaded] = useState<{ generation: number; settings: InvoiceSettings | null }>();
  const accessError = useEffectEvent(onAccessError);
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
      <button className={button} type="button" onClick={back}>Back to invoices</button>
      <h3 className="text-lg font-semibold">Invoicing settings</h3>
      {current === undefined && <p role="status">Loading settings…</p>}
      {current === null && <div><p role="alert">Could not load invoicing settings.</p>
        <button className={button} type="button" onClick={() => setGeneration(generation + 1)}>Retry settings</button></div>}
      {current && <SettingsForm initial={current} organizationId={organizationId} request={request} onAccessError={onAccessError} />}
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
  const [message, setMessage] = useState("");
  const [errors, setErrors] = useState<string[]>([]);
  const operation = useInvoiceOperation();

  function submit(action: "settings" | "upload" | "remove") {
    void operation.run(async (signal) => {
      setMessage("");
      setErrors([]);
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
      setMessage(action === "settings" ? "Settings saved." : action === "upload" ? "Graphic saved." : "Graphic removed.");
    }, (error) => {
      if (onAccessError(error)) return;
      setMessage(errorMessage(error));
      setErrors(fieldMessages(error));
    });
  }

  return (
    <div className="space-y-4">
      <form autoComplete="off" onSubmit={(event) => { event.preventDefault(); submit("settings"); }}>
        <fieldset disabled={operation.pending} className="min-w-0 space-y-3">
          <LetterheadFields party={letterhead} change={setLetterhead} />
          <Field label="Starting invoice number"><input className={input} type="number" min={1} max={999999999} step={1}
            required disabled={settings.starting_number_locked} value={starting}
            onChange={(event) => setStarting(event.target.value)} /></Field>
          {settings.starting_number_locked && <p>The starting number is locked after the first invoice is issued.</p>}
          <button className={button} type="submit">Save settings</button>
        </fieldset>
      </form>
      <form onSubmit={(event) => { event.preventDefault(); submit("upload"); }}>
        <fieldset disabled={operation.pending} className="min-w-0 space-y-2 rounded border p-3">
          <legend>Company graphic</legend>
          <p>{settings.has_graphic ? "A graphic is configured." : "No graphic configured."} PNG or JPEG, up to 2 MiB and 2,000 pixels per side.</p>
          <Field label="Choose graphic"><input ref={fileInput} className={input} type="file" accept="image/png,image/jpeg"
            onChange={(event) => setFile(event.target.files?.[0])} /></Field>
          <div className="flex flex-wrap gap-2">
            <button className={button} type="submit" disabled={!file}>Upload graphic</button>
            {settings.has_graphic && <button className={button} type="button" onClick={() => submit("remove")}>Remove graphic</button>}
          </div>
        </fieldset>
      </form>
      {operation.pending && <p role="status">Saving settings…</p>}
      {message && <p role={errors.length ? "alert" : "status"}>{message}</p>}
      {errors.length > 0 && <ul className="list-disc pl-5">{errors.map((error, index) => <li key={index}>{error}</li>)}</ul>}
    </div>
  );
}
