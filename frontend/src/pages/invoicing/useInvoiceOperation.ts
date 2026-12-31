import { useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/client";

export function useInvoiceOperation() {
  const active = useRef<AbortController | null>(null);
  const [pending, setPending] = useState(false);
  useEffect(() => () => active.current?.abort(), []);

  async function run(operation: (signal: AbortSignal) => Promise<void>, fail: (error: unknown, signal: AbortSignal) => void | Promise<void>) {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setPending(true);
    try {
      await operation(controller.signal);
    } catch (error) {
      if (!controller.signal.aborted) await fail(error, controller.signal);
    } finally {
      if (!controller.signal.aborted) {
        active.current = null;
        setPending(false);
      }
    }
  }
  function cancel() {
    active.current?.abort();
    active.current = null;
    setPending(false);
  }
  return { pending, run, cancel };
}

export function errorMessage(error: unknown) {
  return error instanceof ApiError ? error.message : "The request could not be completed.";
}

export function uncertain(error: unknown) {
  return !(error instanceof ApiError) || (error.status >= 500 && error.body.code !== "invoice_email_unavailable");
}

export function fieldMessages(error: unknown): string[] {
  if (!(error instanceof ApiError)) return [];
  function messages(value: unknown, path: string[]): string[] {
    if (typeof value === "string") return [`${path.join(" · ")} ${value}`.trim()];
    if (Array.isArray(value)) return value.flatMap((item, index) => messages(item,
      typeof item === "object" ? [...path, String(index + 1)] : path));
    if (value && typeof value === "object") return Object.entries(value).flatMap(([key, item]) =>
      messages(item, key === "non_field_errors" ? path : [...path, key.replaceAll("_", " ")]));
    return [];
  }
  return messages(error.body.errors, []);
}
