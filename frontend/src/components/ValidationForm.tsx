import { cloneElement, createContext, useContext, useEffect, useId, useRef, useState } from "react";
import type { ComponentPropsWithoutRef, ReactElement, ReactNode } from "react";
import { Feedback } from "./Feedback";
import type { FeedbackTone } from "./Feedback";
import { noFieldErrors } from "./validationMessages";
import type { ValidationErrors } from "./validationMessages";

export type FormMessage = { text: string; tone: FeedbackTone };
const ValidationContext = createContext<ValidationErrors>(noFieldErrors);
type Control = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;

function isControl(target: EventTarget): target is Control {
  return target instanceof HTMLInputElement || target instanceof HTMLSelectElement || target instanceof HTMLTextAreaElement;
}

function controlKey(control: Control) {
  return control.dataset.validationField ?? (control.name || control.id);
}

export function ValidationForm({
  actions, feedback: submittedFeedback, fieldErrors = noFieldErrors, noValidate, summarizeFields = false, children, onSubmit, onChange, ...props
}: ComponentPropsWithoutRef<"form"> & {
  actions?: ReactNode;
  feedback?: FormMessage | null;
  fieldErrors?: ValidationErrors;
  summarizeFields?: boolean;
}) {
  const form = useRef<HTMLFormElement>(null);
  const [attempt, setAttempt] = useState(0);
  const [nativeErrors, setNativeErrors] = useState<ValidationErrors | null>(null);
  const feedback = nativeErrors === null ? submittedFeedback : undefined;
  const [edited, setEdited] = useState<{ source: ValidationErrors; fields: Set<string> }>();
  const errors = Object.fromEntries(Object.entries(fieldErrors).filter(([key]) =>
    edited?.source !== fieldErrors || !edited.fields.has(key)));
  Object.assign(errors, nativeErrors);
  const hasErrors = Object.keys(errors).length > 0;
  const [boundFields, setBoundFields] = useState<string[]>([]);
  const summary = Object.entries(errors).filter(([field]) => summarizeFields || !boundFields.includes(field));
  const failure = feedback?.tone === "error" ? feedback.text : undefined;

  useEffect(() => {
    if (!hasErrors && !failure) return;
    const panel = form.current;
    if (!panel) return;
    const fields = Array.from(panel.elements).filter(isControl);
    const first = fields.find((field) => !field.matches(":disabled") && field.getAttribute("aria-invalid") === "true");
    if (first) {
      first.scrollIntoView?.({ block: "center" });
      first.focus({ preventScroll: true });
    } else {
      panel.querySelector("[data-feedback=error]")?.scrollIntoView?.({ block: "nearest" });
    }
  // Only a new submission or server response moves focus. Editing a field leaves it with the operator.
  }, [attempt, fieldErrors, failure, hasErrors]);

  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      const fields = Array.from(form.current?.elements ?? []).filter(isControl).map(controlKey);
      setBoundFields(fields);
    });
    return () => cancelAnimationFrame(frame);
  }, [attempt, fieldErrors]);

  return (
    <form {...props} ref={form} noValidate onChange={(event) => {
      if (isControl(event.target)) {
        const key = controlKey(event.target);
        if (nativeErrors?.[key] && event.target.validity.valid) {
          setNativeErrors((before) => Object.fromEntries(Object.entries(before ?? noFieldErrors).filter(([field]) => field !== key)));
        }
        if (fieldErrors[key]) {
          setEdited((before) => ({
            source: fieldErrors,
            fields: new Set([...(before?.source === fieldErrors ? before.fields : []), key]),
          }));
        }
      }
      onChange?.(event);
    }} onSubmit={(event) => {
      const values = Array.from(event.currentTarget.elements).filter(isControl);
      const trigger = (event.nativeEvent as SubmitEvent).submitter;
      const skip = noValidate || (trigger instanceof HTMLButtonElement && trigger.formNoValidate);
      const invalid = skip ? [] : values.filter((control) => control.willValidate && !control.validity.valid);
      setAttempt((value) => value + 1);
      if (invalid.length > 0) {
        event.preventDefault();
        setNativeErrors(Object.fromEntries(invalid.map((control) => [controlKey(control), [control.validationMessage]])));
        return;
      }
      setNativeErrors(null);
      onSubmit?.(event);
    }}>
      {actions}
      {(feedback || hasErrors) && (
        <Feedback key={`${attempt}:${feedback?.tone}:${feedback?.text}`}
          tone={feedback?.tone ?? "error"} reveal={feedback?.tone === "success"}>
          <p>{feedback?.text ?? "Check the form and try again."}</p>
          {summary.length > 0 && <ul className="list-disc pl-5">
            {summary.flatMap(([field, messages]) => messages.map((message, index) =>
              <li key={`${field}:${index}`}>{field && `${field.replaceAll("_", " ").replaceAll(".", " · ")} · `}{message}</li>))}
          </ul>}
        </Feedback>
      )}
      <ValidationContext.Provider value={errors}>{children}</ValidationContext.Provider>
    </form>
  );
}

type FieldControl = ReactElement<{
  id?: string;
  name?: string;
  "data-validation-field"?: string;
  "aria-describedby"?: string;
  "aria-invalid"?: boolean | "true" | "false" | "grammar" | "spelling";
}>;

export function ValidationField({ children, field, label }: {
  children: FieldControl; field?: string; label?: ReactNode;
}) {
  const id = useId();
  const controlId = children.props.id ?? id;
  const key = field ?? children.props.name ?? controlId;
  const errors = useContext(ValidationContext)[key];
  const description = `${controlId}-errors`;
  return <>
    {label && <label className="block text-sm font-medium" htmlFor={controlId}>{label}</label>}
    {cloneElement(children, {
      id: controlId,
      "data-validation-field": key,
      ...(errors?.length ? {
        "aria-invalid": true,
        "aria-describedby": [children.props["aria-describedby"], description].filter(Boolean).join(" "),
      } : {}),
    })}
    {errors && errors.length > 0 && <div className="mt-1 text-sm text-red-800" id={description}>
      {errors.length === 1 ? errors[0] : <ul className="list-disc pl-5">
        {errors.map((error, index) => <li key={index}>{error}</li>)}
      </ul>}
    </div>}
  </>;
}
