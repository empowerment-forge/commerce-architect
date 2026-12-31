export type BillingName = { first_name: string; last_name: string };

export function suggestBillingName(name = ""): BillingName {
  const [, first_name = "", last_name = ""] = /^(\S+)(?:\s+([\s\S]+))?$/.exec(name.trim()) ?? [];
  return { first_name, last_name };
}

export function combineBillingName({ first_name, last_name }: BillingName) {
  return [first_name.trim(), last_name.trim()].filter(Boolean).join(" ");
}
