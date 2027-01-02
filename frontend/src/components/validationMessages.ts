import { ApiError } from "../api/client";

export type ValidationErrors = Record<string, string[]>;
export const noFieldErrors: ValidationErrors = {};

export function flattenValidationErrors(value: unknown, path = ""): ValidationErrors {
  if (typeof value === "string") return { [path]: [value] };
  if (value === null || typeof value !== "object") return {};
  if (Array.isArray(value) && value.every((item) => typeof item === "string")) {
    return value.length > 0 ? { [path]: value } : {};
  }
  return Object.entries(value).reduce<ValidationErrors>((fields, [key, item]) => {
    const field = key === "non_field_errors" ? path : [path, key].filter(Boolean).join(".");
    for (const [name, messages] of Object.entries(flattenValidationErrors(item, field))) {
      fields[name] = [...(fields[name] ?? []), ...messages];
    }
    return fields;
  }, {});
}

export function requestFieldErrors(error: unknown, fields?: readonly string[]): ValidationErrors {
  if (!(error instanceof ApiError) || error.status !== 400 && error.status !== 422) return {};
  if (fields) return flattenValidationErrors(Object.fromEntries(fields.map((key) => [key, error.body[key]])));
  return flattenValidationErrors(error.body.errors);
}
