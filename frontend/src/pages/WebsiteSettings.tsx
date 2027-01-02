import { useEffect, useRef, useState } from "react";

import type { AuthenticatedRequester } from "../api/client";
import type { WebsiteHeader } from "../api/storefront";
import { Feedback } from "../components/Feedback";
import { ValidationField, ValidationForm } from "../components/ValidationForm";
import type { FormMessage } from "../components/ValidationForm";
import { requestFieldErrors } from "../components/validationMessages";
import type { ValidationErrors } from "../components/validationMessages";
import { contactButton as button, contactInput as input } from "./ContactForm";

const fields = ["website_title", "website_description"] as const;

export function WebsiteSettings({ organizationId, request }: {
  organizationId: number;
  request: AuthenticatedRequester;
}) {
  const path = `/api/operator/organizations/${organizationId}/website-settings/`;
  const [values, setValues] = useState<WebsiteHeader>();
  const [loadFailed, setLoadFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [message, setMessage] = useState<FormMessage & { errors?: ValidationErrors }>();
  const [saving, setSaving] = useState(false);
  const write = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    request<WebsiteHeader>(path, { signal }).then((stored) => {
      if (!signal.aborted) setValues(stored);
    }).catch(() => {
      if (!signal.aborted) setLoadFailed(true);
    });
    return () => controller.abort();
  }, [attempt, path, request]);

  useEffect(() => () => write.current?.abort(), []);

  async function save() {
    if (!values || write.current) return;
    const controller = new AbortController();
    write.current = controller;
    setSaving(true);
    setMessage(undefined);
    try {
      const saved = await request<WebsiteHeader>(path, {
        method: "PUT", body: values, signal: controller.signal,
      });
      if (!controller.signal.aborted) {
        setValues(saved);
        setMessage({ tone: "success", text: "Website settings saved." });
      }
    } catch (error) {
      if (!controller.signal.aborted) setMessage({
        tone: "error", text: "Website settings could not be saved.", errors: requestFieldErrors(error, fields),
      });
    } finally {
      write.current = null;
      if (!controller.signal.aborted) setSaving(false);
    }
  }

  return <section aria-label="Website settings" className="mt-5 space-y-3 rounded-md border border-slate-200 p-3">
    <h4 className="font-semibold">Website settings</h4>
    {loadFailed ? <>
      <Feedback tone="error">Website settings could not be loaded.</Feedback>
      <button type="button" className={button} onClick={() => {
        setLoadFailed(false);
        setAttempt((count) => count + 1);
      }}>Try again</button>
    </> : !values ? <p role="status">Loading website settings…</p> :
      <ValidationForm className="space-y-3" feedback={message} fieldErrors={message?.errors}
        onSubmit={(event) => { event.preventDefault(); void save(); }}>
        <fieldset className="min-w-0 space-y-3" disabled={saving}>
          <div>
            <ValidationField label="Website title">
              <input className={input} name="website_title" required value={values.website_title}
                onChange={(event) => setValues({ ...values, website_title: event.target.value })} />
            </ValidationField>
          </div>
          <div>
            <ValidationField label="Website description">
              <textarea className={input} name="website_description" value={values.website_description}
                onChange={(event) => setValues({ ...values, website_description: event.target.value })} />
            </ValidationField>
          </div>
          <button className={button} type="submit">Save website settings</button>
        </fieldset>
      </ValidationForm>}
  </section>;
}
