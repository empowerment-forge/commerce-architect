import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ApiError } from "../api/client";
import type { AuthenticatedRequester } from "../api/client";
import type { Invoice } from "../api/invoices";
import { InvoicingArea } from "./InvoicingArea";

const root = "/api/operator/organizations/10/invoices/";
const ratesRoute = root + "tax-rates/";
const contactRoot = "/api/operator/organizations/10/contacts/";
const staff = ["invoices.view", "invoices.edit", "invoices.send", "contacts.view", "contacts.edit"];
const admin = [...staff, "invoices.issue", "invoices.void", "invoices.configure"];
const zeroLineDiscount = { mode: "percentage", value: "0.00" } as const;
const draft: Invoice = {
  id: "11111111-2222-4333-aaaa-111111111111", revision: 1, status: "draft", number: null,
  invoice_date: "2026-12-30", due_date: "2026-12-30", bill_to_display_name: "Billing name",
  currency: "USD", total_due: "9.48", subtotal: "10.10", discounted_subtotal: "8.84",
  line_discount_total: "0.00", net_subtotal: "10.10", taxable_net_subtotal: "0.00", nontaxable_net_subtotal: "10.10",
  discount: { mode: "percentage", value: "12.5000", amount: "1.26" },
  tax: { mode: "fixed", value: "0.64", amount: "0.64" },
  tax_profile_id: null, tax_profile: null, taxability_review_required: false,
  taxable_subtotal: "0.00", nontaxable_subtotal: "10.10", taxable_discount: "0.00", discounted_taxable_subtotal: "0.00",
  bill_to: { name: "Billing name", email: "bill@example.com" }, has_graphic: false,
  letterhead: { business_name: "Business", address: { line1: "First Street", locality: "City", country: "US" } },
  reference_number: "PO-12", terms: { kind: "due_on_receipt" }, notes: "", payment_instructions: "",
  lines: [{
    description: "Labor", quantity: "1.000", unit_price: "10.10", extended_amount: "10.10", taxable: false,
    net_extended_amount: "10.10", discount: { ...zeroLineDiscount, amount: "0.00" },
  }],
  created_at: "2026-12-30T12:00:00Z", updated_at: "2026-12-30T12:00:00Z",
  issued_at: null, voided_at: null, last_email_attempt: null,
};
const issued: Invoice = { ...draft, status: "issued", number: 7, issued_at: draft.created_at };
const voided: Invoice = { ...issued, status: "void", voided_at: draft.created_at };
const url = root + draft.id + "/";
const apiError = (status: number, code: string, detail: string, errors?: object) =>
  new ApiError(status, { code, detail, errors });
const pageOf = (invoice: Invoice, page = 1, has_more = false) => ({ results: [invoice], page, has_more });
const pdf = new Blob(["%PDF test"], { type: "application/pdf" });
const contacts = {
  id: "a1111111-2222-4333-aaaa-111111111111", display_name: "Ada Augusta Lovelace",
  first_name: "Ada Augusta", last_name: "Lovelace", company_name: "Analytical Engines",
  phone_numbers: [{ label: "work", value: "123456" }],
  email_addresses: [{ label: "work", value: "work@example.com" }, { label: "home", value: "home@example.com" }],
  postal_addresses: [{ label: "work", line1: "11 Example", locality: "London", country: "UK" }],
};

type Options = Parameters<AuthenticatedRequester>[1];
function setup(invoice: Invoice, routes: (path: string, options: Options) => unknown = () => undefined,
  permissions = staff) {
  const request = vi.fn(async (path: string, options: Options) => {
    const overridden = routes(path, options);
    if (overridden !== undefined) return overridden;
    if (path === root + "?page=1") return pageOf(invoice);
    if (path === url) return invoice;
    if (path.startsWith(ratesRoute + "?")) return { results: [], page: 1, has_more: false, default_line_taxable: false };
    throw new Error("Unexpected route: " + path);
  });
  const lost = vi.fn();
  const props = { organizationId: 10, request: request as AuthenticatedRequester, permissions,
    onSignInAgain: vi.fn(), onAuthorizationLost: lost };
  return { ...render(<InvoicingArea key={10} {...props} />), props, request, user: userEvent.setup(), lost };
}

async function open(user: ReturnType<typeof userEvent.setup>, name = "Draft · Billing name") {
  await user.click(await screen.findByRole("button", { name }));
}

beforeEach(() => {
  vi.restoreAllMocks();
});

it("preserves the list filters and page and puts search text in a POST body", async () => {
  const { user, request } = setup(issued, (path, options) => {
    if (path === root + "?page=1&status=issued") return pageOf(issued);
    if (path === root + "search/") {
      const page = (options?.body as { page: number }).page;
      return pageOf(issued, page, page === 1);
    }
  });
  await screen.findByRole("button", { name: "Invoice 000007 · Billing name" });
  await user.selectOptions(screen.getByLabelText("Invoice status"), "issued");
  await user.type(screen.getByRole("searchbox", { name: "Search invoices" }), "Private search");
  await user.click(screen.getByRole("button", { name: "Search" }));
  await user.click(await screen.findByRole("button", { name: "Next page" }));
  await open(user, "Invoice 000007 · Billing name");
  await user.click(await screen.findByRole("button", { name: "Back to invoices" }));
  expect(screen.getByRole("searchbox")).toHaveValue("Private search");
  expect(screen.getByLabelText("Invoice status")).toHaveValue("issued");
  expect(await screen.findByText("Page 2")).toBeVisible();
  expect(request).toHaveBeenLastCalledWith(root + "search/", expect.objectContaining({
    method: "POST", body: { query: "Private search", page: 2, status: "issued" },
  }));
});

it("groups draft actions in their display and keyboard order", async () => {
  const { user } = setup(draft, undefined, admin);
  await open(user);
  const groups = ["Invoice actions", "Contacts and settings", "PDF actions"].map((name) =>
    screen.getByRole("group", { name }));
  expect(groups[0].compareDocumentPosition(groups[1]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(groups[1].compareDocumentPosition(groups[2]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(groups.map((group) => within(group).getAllByRole("button").map((action) => action.textContent))).toEqual([
    ["Save draft", "Issue invoice", "Duplicate", "Delete draft"],
    ["Choose contact", "Save to Contacts", "Invoicing settings"],
    ["Preview PDF", "Download PDF", "Print PDF"],
  ]);
  expect(within(groups[0]).getByRole("button", { name: "Save draft" })).toHaveClass("bg-blue-700");
  expect(within(groups[0]).getByRole("button", { name: "Delete draft" })).toHaveClass("border-red-700");
});

it("lets Staff create, edit, duplicate and confirm deletion with the current revision", async () => {
  const duplicate = { ...draft, id: "22222222-2222-4333-aaaa-111111111111" };
  const { user, request } = setup(draft, (path, options) => {
    if (path === root) return draft;
    if (path === url && options?.method === "PATCH") return { ...draft, revision: 2, notes: "Edited",
      tax: { mode: "percentage", value: "7.2500", amount: "0.64" } };
    if (path === url + "duplicate/") return duplicate;
    if (options?.method === "DELETE") return Promise.resolve(null);
  });
  await user.click(await screen.findByRole("button", { name: "New draft" }));
  expect(await screen.findByRole("heading", { name: /Draft invoice/ })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Issue invoice" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Invoicing settings" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Void invoice" })).toBeNull();
  expect(screen.getByRole("button", { name: "Preview PDF" })).toBeEnabled();
  await user.type(screen.getByLabelText("Notes"), "Edited");
  await user.selectOptions(screen.getByLabelText("Tax mode"), "percentage");
  await user.clear(screen.getByLabelText("Tax value"));
  await user.type(screen.getByLabelText("Tax value"), "7.25");
  expect(screen.getByLabelText("Discount mode")).toHaveValue("percentage");
  expect(screen.getByRole("button", { name: "Preview PDF" })).toBeDisabled();
  expect(screen.getByText("Invoice-wide discount (12.50%)")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByRole("heading", { name: /revision 2/ })).toBeVisible();
  expect(request).toHaveBeenCalledWith(url, expect.objectContaining({ method: "PATCH",
    body: { revision: 1, notes: "Edited", tax: { mode: "percentage", value: "7.25" } },
  }));
  await user.click(screen.getByRole("button", { name: "Duplicate" }));
  expect(await screen.findByRole("heading", { name: /revision 1/ })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Delete draft" }));
  expect(request.mock.calls.some(([, options]) => options?.method === "DELETE")).toBe(false);
  await user.click(screen.getByRole("button", { name: "Confirm deletion" }));
  expect(await screen.findByText("Draft deleted.")).toBeVisible();
  expect(request).toHaveBeenCalledWith(root + duplicate.id + "/?revision=1", expect.objectContaining({ method: "DELETE" }));
});

it("saves compatible percentage adjustments as exact two-place fixed amounts", async () => {
  const invoice: Invoice = {
    ...draft, subtotal: "100.00",
    tax: { mode: "percentage", value: "0.0000", amount: "0.00" },
  };
  const { user, request } = setup(invoice, (path, options) => {
    if (path === url && options?.method === "PATCH") return {
      ...invoice, revision: 2,
      discount: { mode: "fixed", value: "12.50", amount: "12.50" },
      tax: { mode: "fixed", value: "0.00", amount: "0.00" },
    };
  });
  await open(user);
  await user.selectOptions(await screen.findByLabelText("Discount mode"), "fixed");
  await user.selectOptions(screen.getByLabelText("Tax mode"), "fixed");
  expect(screen.getByLabelText("Discount value")).toHaveValue("12.50");
  expect(screen.getByLabelText("Tax value")).toHaveValue("0.00");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByRole("heading", { name: /revision 2/ })).toBeVisible();
  expect(request).toHaveBeenCalledWith(url, expect.objectContaining({
    method: "PATCH",
    body: { revision: 1, discount: { mode: "fixed", value: "12.50" }, tax: { mode: "fixed", value: "0.00" } },
  }));
});

it.each([
  ["7.2501", "7.25"], ["7.2549", "7.25"], ["7.2550", "7.26"], ["99.9950", "100.00"],
])("rounds %s half up to %s when switching to fixed mode", async (rate, amount) => {
  const invoice: Invoice = { ...draft, tax: { mode: "percentage", value: rate, amount: "0.64" } };
  const { user, request } = setup(invoice, (path, options) => {
    if (path === url && options?.method === "PATCH") return {
      ...invoice, revision: 2, tax: { mode: "fixed", value: amount, amount },
    };
  });
  await open(user);
  await user.selectOptions(await screen.findByLabelText("Tax mode"), "fixed");
  expect(screen.getByLabelText("Tax value")).toHaveValue(amount);
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByText("Draft saved.")).toBeVisible();
  expect(request).toHaveBeenCalledWith(url, expect.objectContaining({
    method: "PATCH", body: { revision: 1, tax: { mode: "fixed", value: amount } },
  }));
});

it("copies selected contact entries and preserves draft edits when independent contact save fails", async () => {
  const { user, request } = setup(draft, (path, options) => {
    if (path === contactRoot + "?page=1") return { results: [contacts], page: 1, has_more: false };
    if (path === contactRoot + contacts.id + "/") return contacts;
    if (path === contactRoot && options?.method === "POST") {
      throw apiError(400, "invalid_request", "Invalid contact", { first_name: ["Check the name."] });
    }
  });
  await open(user);
  await user.click(await screen.findByRole("button", { name: "Choose contact" }));
  await user.click(await screen.findByRole("button", { name: "Ada Augusta Lovelace" }));
  expect(await screen.findByLabelText("Contact phone")).toHaveValue("0");
  expect(screen.getByLabelText("Contact email")).toHaveValue("");
  await user.selectOptions(screen.getByLabelText("Contact email"), "1");
  await user.click(screen.getByRole("button", { name: "Use billing details" }));
  expect(screen.getByLabelText("First name")).toHaveValue("Ada Augusta");
  expect(screen.getByLabelText("Last name")).toHaveValue("Lovelace");
  expect(screen.getByLabelText("Bill to address line 1")).toHaveValue("11 Example");
  expect(screen.getByLabelText("Bill to email")).toHaveValue("home@example.com");
  await user.click(screen.getByRole("button", { name: "Use manual billing entry" }));
  await user.click(screen.getByRole("button", { name: "Save to Contacts" }));
  const contactForm = screen.getByRole("region", { name: "Save to Contacts" });
  expect(within(contactForm).getByLabelText("First name")).toHaveValue("Ada Augusta");
  expect(within(contactForm).getByLabelText("Last name")).toHaveValue("Lovelace");
  expect(within(contactForm).getByLabelText("Company name")).toHaveValue("Analytical Engines");
  await user.click(within(contactForm).getByRole("button", { name: "Save contact" }));
  expect(await within(contactForm).findByText("Check the name.")).toBeVisible();
  await user.click(within(contactForm).getByRole("button", { name: "Cancel" }));
  expect(screen.getByLabelText("First name")).toHaveValue("Ada Augusta");
  expect(screen.getByLabelText("Last name")).toHaveValue("Lovelace");
  expect(request.mock.calls.some(([path, options]) => path === url && options?.method === "PATCH")).toBe(false);
});

it("shows the latest revision before letting an operator restore unsaved fields after a conflict", async () => {
  let reads = 0;
  const { user } = setup(draft, (path, options) => {
    if (path === url && options?.method === "PATCH") {
      throw apiError(409, "invoice_revision_conflict", "Review the latest revision.");
    }
    if (path === url && ++reads > 1) return { ...draft, revision: 2, notes: "New saved notes" };
  });
  await open(user);
  await user.type(await screen.findByLabelText("Notes"), "Unsaved notes");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByRole("heading", { name: /revision 2/ })).toBeVisible();
  const warning = screen.getByRole("alert");
  expect(warning).toHaveTextContent("Review the latest revision.");
  expect(warning).toHaveClass("bg-amber-50");
  const pdfActions = screen.getByRole("group", { name: "PDF actions" });
  const notes = screen.getByLabelText("Notes");
  expect(pdfActions.compareDocumentPosition(warning) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(warning.compareDocumentPosition(notes) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByLabelText("Notes")).toHaveValue("New saved notes");
  await user.click(within(warning).getByRole("button", { name: "Dismiss warning message" }));
  expect(warning).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Restore my unsaved fields" }));
  expect(screen.getByLabelText("Notes")).toHaveValue("Unsaved notes");
});

it.each([
  [draft, "draft/?revision=1", "Draft PDF · saved revision 1", "Draft invoice PDF preview", "invoice-draft-11111111.pdf"],
  [issued, "", "Official PDF", "Invoice 000007 official PDF preview", "invoice-000007.pdf"],
  [voided, "", "Void PDF", "Invoice 000007 void PDF preview", "invoice-000007-void.pdf"],
] as const)("fetches and revokes the %s preview", async (invoice, path, heading, title, filename) => {
  const createURL = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:private-invoice");
  const revoke = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
  const downloads: string[] = [];
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    downloads.push(this.download);
  });
  const { user, request, unmount } = setup(invoice, (route) => route.startsWith(url + "pdf/") ? pdf : undefined);
  await open(user, invoice.number ? "Invoice 000007 · Billing name" : undefined);
  await user.click(await screen.findByRole("button", { name: "Preview PDF" }));
  expect(await screen.findByText(heading)).toBeVisible();
  expect(screen.getByTitle(title)).toHaveAttribute("src", "blob:private-invoice");
  expect(request).toHaveBeenCalledWith(url + "pdf/" + path, expect.objectContaining({ binary: true }));
  await user.click(screen.getByRole("button", { name: "Close PDF" }));
  expect(revoke).toHaveBeenCalledWith("blob:private-invoice");
  await user.click(screen.getByRole("button", { name: "Download PDF" }));
  await waitFor(() => expect(downloads).toEqual([filename]));
  if (invoice.status === "void") {
    await user.click(screen.getByRole("button", { name: "Download original historical PDF" }));
    expect(request).toHaveBeenLastCalledWith(url + "pdf/original/", expect.objectContaining({ binary: true }));
    await waitFor(() => expect(downloads).toEqual([filename, "invoice-000007-original.pdf"]));
  }
  await user.click(screen.getByRole("button", { name: "Preview PDF" }));
  await screen.findByTitle(title);
  unmount();
  expect(createURL).toHaveBeenCalledWith(pdf);
  expect(revoke.mock.calls.length).toBeGreaterThanOrEqual(2);
});

it("refreshes a stale draft PDF without creating a preview", async () => {
  const createURL = vi.spyOn(URL, "createObjectURL");
  let reads = 0;
  const { user } = setup(draft, (path) => {
    if (path.startsWith(url + "pdf/")) throw apiError(409, "invoice_revision_conflict", "Stale draft");
    if (path === url && ++reads > 1) return { ...draft, revision: 2 };
  });
  await open(user);
  await user.click(await screen.findByRole("button", { name: "Preview PDF" }));
  expect(await screen.findByRole("heading", { name: /revision 2/ })).toBeVisible();
  expect(createURL).not.toHaveBeenCalled();
});

it("requires confirmation for issue and void and exposes Staff email without those grants", async () => {
  const { user, request } = setup(draft, (path) =>
    path === url + "issue/" ? issued : path === url + "void/" ? voided : undefined, admin);
  expect(await screen.findByRole("button", { name: "Invoicing settings" })).toBeEnabled();
  await open(user);
  await user.click(await screen.findByRole("button", { name: "Issue invoice" }));
  expect(request.mock.calls.some(([path]) => path.endsWith("/issue/"))).toBe(false);
  await user.click(screen.getByRole("button", { name: "Confirm issue" }));
  expect(await screen.findByRole("heading", { name: "Invoice 000007 · Issued" })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Void invoice" }));
  await user.click(screen.getByRole("button", { name: "Confirm void" }));
  expect(await screen.findByRole("heading", { name: "Invoice 000007 · Void" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Email invoice" })).toBeNull();
});

it("refreshes after uncertain email and reuses the operation ID only for replay", async () => {
  const operations: NonNullable<Options>["body"][] = [];
  const { user, request } = setup(issued, (path, options) => {
    if (path === url + "email/") {
      operations.push(options?.body);
      if (operations.length === 1) throw new TypeError("Network lost");
      return { ...options?.body as object, status: "submitted", requested_at: draft.created_at, resolved_at: draft.created_at };
    }
  });
  await open(user, "Invoice 000007 · Billing name");
  expect(screen.queryByRole("button", { name: "Void invoice" })).toBeNull();
  await user.click(await screen.findByRole("button", { name: "Email invoice" }));
  expect(screen.getByLabelText("Recipient")).toHaveValue("bill@example.com");
  await user.clear(screen.getByLabelText("Recipient"));
  await user.type(screen.getByLabelText("Recipient"), "manual@example.com");
  await user.click(screen.getByRole("button", { name: "Confirm send" }));
  const recovery = await screen.findByRole("button", { name: "Check or retry same email request" });
  expect(request.mock.calls.filter(([path]) => path === url)).toHaveLength(2);
  await user.click(recovery);
  await user.click(screen.getByRole("button", { name: "Confirm same request" }));
  expect(await screen.findByText("Last email attempt: Accepted for delivery")).toBeVisible();
  expect(screen.getByText("Accepted for delivery").closest("[role=status]")).toHaveClass("bg-emerald-50");
  expect(operations[1]).toEqual(operations[0]);
  await user.click(screen.getByRole("button", { name: "Resend email" }));
  await user.click(screen.getByRole("button", { name: "Confirm send" }));
  await waitFor(() => expect(operations).toHaveLength(3));
  expect(operations[2]).not.toMatchObject({ operation_id: (operations[1] as { operation_id: string }).operation_id });
});

it("discards an old search and ignores a PDF that arrives after an Organization switch", async () => {
  let resolveSearch!: (value: unknown) => void;
  let resolvePDF!: (value: Blob) => void;
  const createURL = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:unexpected");
  const { user, props, rerender } = setup(draft, (path, options) => {
    if (path === root + "search/") {
      if ((options?.body as { query: string }).query === "old") return new Promise((resolve) => { resolveSearch = resolve; });
      return pageOf(draft);
    }
    if (path.startsWith(url + "pdf/")) return new Promise((resolve) => { resolvePDF = resolve; });
    if (path.includes("/11/")) return { results: [], page: 1, has_more: false };
  });
  const search = await screen.findByRole("searchbox");
  fireEvent.change(search, { target: { value: "old" } });
  await user.click(screen.getByRole("button", { name: "Search" }));
  fireEvent.change(search, { target: { value: "new" } });
  await user.click(screen.getByRole("button", { name: "Search" }));
  await act(async () => resolveSearch(pageOf(issued)));
  expect(screen.queryByRole("button", { name: "Invoice 000007 · Billing name" })).toBeNull();
  await open(user);
  await user.click(await screen.findByRole("button", { name: "Preview PDF" }));
  rerender(<InvoicingArea key={11} {...props} organizationId={11} />);
  await act(async () => resolvePDF(pdf));
  expect(await screen.findByText("No invoices yet.")).toBeVisible();
  expect(createURL).not.toHaveBeenCalled();
});

it("updates letterhead defaults and uploads the graphic as multipart", async () => {
  const settingsPath = root + "settings/";
  const settings = { letterhead: draft.letterhead, starting_number: 5, starting_number_locked: false, has_graphic: false };
  const { user, request } = setup(draft, (path, options) => {
    if (path === settingsPath) {
      return options?.method === "PATCH" ? { ...settings, ...options.body as object } : settings;
    }
    if (path === settingsPath + "graphic/") return { ...settings, has_graphic: true };
  }, admin);
  await user.click(await screen.findByRole("button", { name: "Invoicing settings" }));
  const starting = await screen.findByLabelText("Starting invoice number");
  await user.clear(starting);
  await user.type(starting, "27");
  await user.click(screen.getByRole("button", { name: "Save settings" }));
  expect(await screen.findByText("Settings saved.")).toBeVisible();
  expect(request).toHaveBeenLastCalledWith(settingsPath, expect.objectContaining({
    method: "PATCH", body: { letterhead: draft.letterhead, starting_number: 27 },
  }));
  const file = new File(["PNG"], "sample.png", { type: "image/png" });
  await user.upload(screen.getByLabelText("Choose graphic"), file);
  await user.click(screen.getByRole("button", { name: "Upload graphic" }));
  expect(await screen.findByText("Graphic saved.")).toBeVisible();
  const [path, options] = request.mock.calls.at(-1)!;
  expect(path).toBe(settingsPath + "graphic/");
  expect((options?.body as FormData).get("graphic")).toBe(file);
});

it("warns before intentionally resending after unknown handoff", async () => {
  const invoice: Invoice = { ...issued, last_email_attempt: {
    operation_id: "11111111-1111-4111-8111-111111111111", status: "unknown",
    requested_at: draft.created_at, resolved_at: draft.updated_at,
  } };
  const { user, request } = setup(invoice, (path) => path === url + "email/" ? invoice.last_email_attempt : undefined);
  await open(user, "Invoice 000007 · Billing name");
  await user.click(await screen.findByRole("button", { name: "Email invoice" }));
  expect(screen.getByText(/may send a duplicate email/).closest("[role=alert]")).toHaveClass("bg-amber-50");
  expect(request.mock.calls.some(([path]) => path.endsWith("/email/"))).toBe(false);
  await user.click(screen.getByRole("button", { name: "Confirm send" }));
  await waitFor(() => expect(request).toHaveBeenLastCalledWith(url + "email/", expect.objectContaining({
    body: { recipient: "bill@example.com", operation_id: expect.not.stringMatching(/^11111111-1111-4111-8111-111111111111$/) },
  })));
});


it.each([false, true])("returns from settings to the invoice list (saved=%s)", async (save) => {
  let settings = { letterhead: draft.letterhead, starting_number: 5, starting_number_locked: false, has_graphic: false };
  const { user, props, unmount } = setup(draft, (path, options) => {
    if (path !== root + "settings/") return;
    if (options?.method === "PATCH") settings = { ...settings, ...options.body as object };
    return settings;
  }, admin);
  await user.click(await screen.findByRole("button", { name: "Invoicing settings" }));
  const business = await screen.findByLabelText("Business name");
  if (save) {
    await user.clear(business);
    await user.type(business, "Saved Business");
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    expect((await screen.findByText("Settings saved.")).closest("[role=status]")).toHaveClass("bg-emerald-50");
  }
  await user.click(screen.getByRole("button", { name: "Back to invoices" }));
  expect(await screen.findByRole("button", { name: "Draft · Billing name" })).toBeVisible();
  unmount();
  render(<InvoicingArea {...props} />);
  await user.click(await screen.findByRole("button", { name: "Invoicing settings" }));
  expect(await screen.findByLabelText("Business name")).toHaveValue(save ? "Saved Business" : "Business");
  await user.click(screen.getByRole("button", { name: "Back to invoices" }));
  expect(await screen.findByRole("heading", { name: "Invoicing" })).toBeVisible();
});

it.each([[7, "000007", "7"], [1234567, "1234567", "1234567"]])(
  "shows invoice %s as %s and uses the existing numeric search",
  async (number, display, query) => {
    const invoice = { ...issued, number };
    const { user, request } = setup(invoice, (path) => path === root + "search/" ? pageOf(invoice) : undefined);
    await screen.findByRole("button", { name: `Invoice ${display} · Billing name` });
    await user.type(screen.getByRole("searchbox"), display);
    await user.click(screen.getByRole("button", { name: "Search" }));
    expect(request).toHaveBeenCalledWith(root + "search/", expect.objectContaining({
      method: "POST", body: { query, page: 1 },
    }));
    expect(screen.getByRole("searchbox")).toHaveValue(display);
  },
);

it("opens graphic settings only with the grant and preserves draft edits across the settings visit", async () => {
  const settingsPath = root + "settings/";
  const settings = { letterhead: draft.letterhead, starting_number: 5, starting_number_locked: false, has_graphic: true };
  const { user, request } = setup(draft, (path, options) => {
    if (path === settingsPath) return settings;
    if (path === url && options?.method === "PATCH") return { ...draft, revision: 2, notes: "Unsaved", has_graphic: true };
  }, admin);
  await open(user);
  await user.type(await screen.findByLabelText("Notes"), "Unsaved");
  const graphic = screen.getByLabelText("Draft graphic");
  expect(within(graphic).getByRole("option", { name: "Keep this draft without a graphic" })).toBeVisible();
  expect(within(graphic).getByRole("option", { name: "Remove the draft graphic" })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Invoicing settings" }));
  expect(await screen.findByLabelText("Choose graphic")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Back to draft" }));
  expect(screen.getByLabelText("Notes")).toHaveValue("Unsaved");
  await user.selectOptions(screen.getByLabelText("Draft graphic"), "use_current");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByRole("heading", { name: /revision 2/ })).toBeVisible();
  expect(request).toHaveBeenLastCalledWith(url, expect.objectContaining({
    method: "PATCH", body: { revision: 1, notes: "Unsaved", graphic_action: "use_current" },
  }));
  expect(screen.getByRole("option", { name: "Retain the draft’s saved graphic" })).toBeVisible();
});

it("maps manual billing names to the existing invoice and Contacts fields without requiring a last name", async () => {
  const invoice: Invoice = { ...draft, bill_to: { company_name: "Acme" } };
  const { user, request } = setup(invoice, (path, options) => {
    if (path === url && options?.method === "PATCH") {
      return { ...invoice, revision: 2, bill_to: { name: "Cher", company_name: "Acme" } };
    }
    if (path === contactRoot && options?.method === "POST") return { ...contacts, first_name: "Cher", last_name: "" };
  });
  await open(user);
  expect(await screen.findByLabelText("Company name")).toHaveValue("Acme");
  expect(screen.queryByRole("button", { name: "Invoicing settings" })).toBeNull();
  await user.type(screen.getByLabelText("First name"), "Cher");
  await user.click(screen.getByRole("button", { name: "Save to Contacts" }));
  const contact = screen.getByRole("region", { name: "Save to Contacts" });
  expect(within(contact).getByLabelText("First name")).toHaveValue("Cher");
  expect(within(contact).getByLabelText("Last name")).toHaveValue("");
  await user.click(within(contact).getByRole("button", { name: "Save contact" }));
  expect(await screen.findByText("Contact saved.")).toBeVisible();
  expect(request).toHaveBeenLastCalledWith(contactRoot, expect.objectContaining({
    method: "POST", body: expect.objectContaining({ first_name: "Cher", last_name: "", company_name: "Acme" }),
  }));
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByRole("heading", { name: /revision 2/ })).toBeVisible();
  expect(request).toHaveBeenLastCalledWith(url, expect.objectContaining({
    method: "PATCH", body: { revision: 1, bill_to: { name: "Cher", company_name: "Acme" } },
  }));
});

it("offers a review of a reopened name without changing it on an unrelated save", async () => {
  const invoice: Invoice = { ...draft, bill_to: { name: "María  de la Cruz" } };
  const { user, request } = setup(invoice, (path, options) => {
    if (path === url && options?.method === "PATCH") return { ...invoice, revision: 2, notes: "Note" };
  });
  await open(user);
  expect(await screen.findByLabelText("First name")).toHaveValue("María");
  expect(screen.getByLabelText("Last name")).toHaveValue("de la Cruz");
  expect(screen.queryByText(/Review the suggested first and last names/)).toBeNull();
  await user.type(screen.getByLabelText("Notes"), "Note");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByRole("heading", { name: /revision 2/ })).toBeVisible();
  expect(request).toHaveBeenLastCalledWith(url, expect.objectContaining({
    method: "PATCH", body: { revision: 1, notes: "Note" },
  }));
});

it("shows a settings failure without field errors as an error", async () => {
  const settings = { letterhead: draft.letterhead, starting_number: 5, starting_number_locked: false, has_graphic: false };
  const { user } = setup(draft, (path, options) => {
    if (path !== root + "settings/") return;
    if (options?.method === "PATCH") throw apiError(409, "invoice_numbering_locked", "The starting number is locked.");
    return settings;
  }, admin);
  await user.click(await screen.findByRole("button", { name: "Invoicing settings" }));
  await user.click(await screen.findByRole("button", { name: "Save settings" }));
  expect((await screen.findByText("The starting number is locked.")).closest("[role=alert]")).toHaveClass("bg-red-50");
});

it("submits both blank optional adjustments as zero in their selected modes", async () => {
  const { user, request } = setup(draft, (path, options) => {
    if (path === url && options?.method === "PATCH") return {
      ...draft, revision: 2, discount: { mode: "percentage", value: "0.0000", amount: "0.00" },
      tax: { mode: "fixed", value: "0.00", amount: "0.00" },
    };
  });
  await open(user);
  await user.clear(await screen.findByLabelText("Discount value"));
  await user.clear(screen.getByLabelText("Tax value"));
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByText("Draft saved.")).toBeVisible();
  expect(request).toHaveBeenCalledWith(url, expect.objectContaining({
    method: "PATCH",
    body: { revision: 1, discount: { mode: "percentage", value: "0.00" }, tax: { mode: "fixed", value: "0.00" } },
  }));
  expect(screen.getByLabelText("Discount value")).toHaveValue("0.00");
  expect(screen.getByLabelText("Tax value")).toHaveValue("0.00");
});

it("formats editable and read-only amounts while preserving a more precise percentage on an unrelated save", async () => {
  const invoice: Invoice = {
    ...draft, discount: { mode: "percentage", value: "7.2501", amount: "0.73" },
    tax: { mode: "percentage", value: "1.0000", amount: "0.09" },
    lines: [{ ...draft.lines[0], quantity: "1.250", unit_price: "8.00", extended_amount: "10.00", net_extended_amount: "10.00" }],
  };
  const { user, request, unmount } = setup(invoice, (path, options) => {
    if (path === url && options?.method === "PATCH") return { ...invoice, revision: 2, notes: "Memo" };
  });
  await open(user);
  expect(await screen.findByLabelText("Discount value")).toHaveValue("7.2501");
  expect(screen.getByLabelText("Tax value")).toHaveValue("1.00");
  expect(screen.getByLabelText("Quantity 1")).toHaveValue("1.25");
  expect(screen.getByLabelText("Unit price 1 (USD)")).toHaveValue("8.00");
  await user.type(screen.getByLabelText("Notes"), "Memo");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await screen.findByText("Draft saved.");
  expect(request).toHaveBeenLastCalledWith(url, expect.objectContaining({
    method: "PATCH", body: { revision: 1, notes: "Memo" },
  }));
  unmount();
  const read = setup({ ...invoice, status: "issued", number: 7 });
  await open(read.user, "Invoice 000007 · Billing name");
  const table = within(await screen.findByRole("table"));
  expect(table.getAllByRole("columnheader").map((header) => header.textContent)).toEqual([
    "Description", "Taxability", "Quantity", "Unit price", "Amount",
  ]);
  expect(within(table.getByRole("row", { name: /Labor/ })).getAllByRole("cell").slice(1).map((cell) => cell.textContent))
    .toEqual(["1.25", "$8.00", "$10.00"]);
  expect(screen.getByText("Invoice-wide discount (7.2501%)")).toBeVisible();
  expect(screen.getByText("Tax (Custom rate, 1.00%)")).toBeVisible();
});

it("focuses the first server-identified draft field and keeps contextual feedback adjacent", async () => {
  const { user } = setup(draft, (path, options) => {
    if (path === url && options?.method === "PATCH") {
      throw apiError(400, "invalid_request", "The request is invalid.", {
        tax: { value: ["A fixed amount allows up to two decimal places."] },
        lines: [{ quantity: ["Enter a positive quantity."] }],
      });
    }
  });
  await open(user);
  const quantity = await screen.findByLabelText("Quantity 1");
  await user.clear(quantity);
  await user.type(quantity, "0");
  const save = screen.getByRole("button", { name: "Save draft" });
  await user.click(save);
  expect((await screen.findByText("The request is invalid.")).closest("[role=alert]")).toHaveClass("bg-red-50");
  expect(quantity).toHaveFocus();
  expect(quantity).toHaveAttribute("aria-invalid", "true");
  expect(quantity).toHaveAccessibleDescription("Enter a positive quantity.");
  expect(screen.getByLabelText("Tax value")).toHaveAccessibleDescription(/up to two decimal places/);
  await user.clear(quantity);
  await user.type(quantity, "1");
  expect(quantity).not.toHaveAttribute("aria-invalid");
});

it("sends explicit discounts for every replacement line and shows the saved mixed-tax example", async () => {
  const noDiscount = { ...zeroLineDiscount, amount: "0.00" };
  const invoice: Invoice = {
    ...draft,
    lines: [
      { ...draft.lines[0], description: "CAT6 connectors", quantity: "10.000", unit_price: "10.00",
        extended_amount: "100.00", net_extended_amount: "100.00", taxable: true, discount: noDiscount },
      { ...draft.lines[0], unit_price: "600.00", extended_amount: "600.00", net_extended_amount: "600.00", discount: noDiscount },
    ],
    subtotal: "700.00", net_subtotal: "700.00", taxable_subtotal: "100.00", taxable_net_subtotal: "100.00",
    nontaxable_subtotal: "600.00", nontaxable_net_subtotal: "600.00",
    discount: { mode: "percentage", value: "10.0000", amount: "70.00" },
    tax: { mode: "percentage", value: "7.0000", amount: "6.30" },
    taxable_discount: "10.00", discounted_taxable_subtotal: "90.00", discounted_subtotal: "630.00", total_due: "636.30",
  };
  const saved: Invoice = {
    ...invoice, revision: 2,
    lines: [
      { ...invoice.lines[0], discount: { mode: "percentage", value: "5.00", amount: "5.00" }, net_extended_amount: "95.00" },
      invoice.lines[1],
    ],
    line_discount_total: "5.00", net_subtotal: "695.00", taxable_net_subtotal: "95.00",
    discount: { ...invoice.discount, amount: "69.50" },
    taxable_discount: "9.50", discounted_taxable_subtotal: "85.50",
    discounted_subtotal: "625.50", tax: { ...invoice.tax, amount: "5.99" }, total_due: "631.49",
  };
  const { user, request } = setup(invoice, (path, options) => {
    if (path !== url || options?.method !== "PATCH") return;
    if ((options.body as { lines: Invoice["lines"] }).lines[0].discount.value === "101.00") {
      throw apiError(400, "invalid_request", "The request is invalid.", {
        lines: [{ discount: { value: ["A percentage must be between 0 and 100."] } }, {}],
      });
    }
    return saved;
  });
  await open(user);
  expect(await screen.findByRole("group", { name: "Invoice-wide discount" })).toBeVisible();
  const firstMode = screen.getByLabelText("Line discount mode 1");
  const firstValue = screen.getByLabelText("Line discount value 1");
  expect(firstMode).toHaveValue("percentage");
  expect(firstValue).toHaveValue("0.00");
  await user.click(firstMode);
  await user.tab();
  expect(firstValue).toHaveFocus();
  await user.clear(firstValue);
  await user.type(firstValue, "101");
  const save = screen.getByRole("button", { name: "Save draft" });
  await user.click(save);
  expect(await screen.findByText("A percentage must be between 0 and 100.")).toBeVisible();
  expect(firstValue).toHaveFocus();
  expect(firstValue).toHaveAttribute("aria-invalid", "true");
  await user.clear(firstValue);
  await user.type(firstValue, "5");
  await user.clear(screen.getByLabelText("Line discount value 2"));
  await user.click(save);
  await screen.findByText("Draft saved.");
  expect(request).toHaveBeenLastCalledWith(url, expect.objectContaining({
    method: "PATCH",
    body: { revision: 1, lines: [
      { description: "CAT6 connectors", quantity: "10", unit_price: "10.00", taxable: true,
        discount: { mode: "percentage", value: "5.00" } },
      { description: "Labor", quantity: "1", unit_price: "600.00", taxable: false, discount: zeroLineDiscount },
    ] },
  }));
  expect(screen.getByText("Line discount: 5.00% · -$5.00 · Net amount: $95.00")).toBeVisible();
  for (const [label, amount] of [
    ["Gross subtotal", "$700.00"], ["Total line discounts", "-$5.00"], ["Net subtotal", "$695.00"],
    ["Invoice-wide discount (10.00%)", "-$69.50"], ["Discounted subtotal", "$625.50"],
    ["Taxable net subtotal", "$95.00"], ["Taxable portion of invoice-wide discount", "-$9.50"],
    ["Taxable amount after discounts", "$85.50"],
    ["Tax (Custom rate, 7.00%)", "$5.99"], ["Total due (USD)", "$631.49"],
  ]) {
    expect(screen.getByText(label, { exact: true }).nextElementSibling).toHaveTextContent(amount);
  }
});

const marketRate = {
  id: "66666666-aaaa-4bbb-8ccc-123456789012", name: "Market rate", rate: "7.00",
  country: "US", region: "IN", locality: "", note: "", archived: false,
  created_at: draft.created_at, updated_at: draft.updated_at,
};

it("reconciles the approved review example in three sections and aligns read-only monetary columns", async () => {
  const { user } = setup({
    ...issued, subtotal: "3550.00", line_discount_total: "220.00", net_subtotal: "3330.00",
    discounted_subtotal: "3163.50", discount: { mode: "percentage", value: "5.0000", amount: "166.50" },
    taxable_subtotal: "2110.00", taxable_net_subtotal: "2000.00", nontaxable_subtotal: "1440.00",
    nontaxable_net_subtotal: "1330.00", taxable_discount: "100.00", discounted_taxable_subtotal: "1900.00",
    tax: { mode: "percentage", value: "7.0000", amount: "133.00" }, tax_profile: marketRate, total_due: "3296.50",
    lines: [
      { description: "Connectors", quantity: "10.000", unit_price: "200.00", taxable: true,
        extended_amount: "2000.00", discount: { mode: "percentage", value: "5.00", amount: "100.00" },
        net_extended_amount: "1900.00" },
      { description: "Patch panel", quantity: "1.000", unit_price: "110.00", taxable: true,
        extended_amount: "110.00", discount: { mode: "fixed", value: "10.00", amount: "10.00" },
        net_extended_amount: "100.00" },
      { description: "Labor", quantity: "1.000", unit_price: "1440.00", taxable: false,
        extended_amount: "1440.00", discount: { mode: "fixed", value: "110.00", amount: "110.00" },
        net_extended_amount: "1330.00" },
      { description: "Included setup", quantity: "1.000", unit_price: "0.00", taxable: true,
        extended_amount: "0.00", discount: { ...zeroLineDiscount, amount: "0.00" }, net_extended_amount: "0.00" },
    ],
  });
  await open(user, "Invoice 000007 · Billing name");
  const headings = screen.getAllByRole("heading", { name: /^(Invoice subtotal|Tax calculation|Amount due)$/ });
  expect(headings.map((heading) => heading.textContent)).toEqual(["Invoice subtotal", "Tax calculation", "Amount due"]);
  const expected = [
    ["Gross subtotal", "$3,550.00", "Total line discounts", "-$220.00", "Net subtotal", "$3,330.00",
      "Invoice-wide discount (5.00%)", "-$166.50", "Discounted subtotal", "$3,163.50"],
    ["Taxable net subtotal", "$2,000.00", "Taxable portion of invoice-wide discount", "-$100.00",
      "Taxable amount after discounts", "$1,900.00", "Tax (Market rate, 7.00%)", "$133.00"],
    ["Total due (USD)", "$3,296.50"],
  ];
  headings.forEach((heading, index) => {
    const rows = Array.from(heading.parentElement!.querySelectorAll("dt, dd"));
    expect(rows.map((row) => row.textContent)).toEqual(expected[index]);
    rows.filter((row) => row.tagName === "DD").forEach((value) => expect(value).toHaveClass("text-right", "tabular-nums"));
  });
  const table = within(screen.getByRole("table"));
  for (const [line, values] of [
    ["Connectors", ["$200.00", "$2,000.00", "5.00%-$100.00", "$1,900.00"]],
    ["Patch panel", ["$110.00", "$110.00", "-$10.00", "$100.00"]],
    ["Included setup", ["$0.00", "$0.00", "—", "$0.00"]],
  ] as const) {
    const amounts = within(table.getByRole("row", { name: new RegExp(line) })).getAllByRole("cell").slice(2);
    expect(amounts.map((amount) => amount.textContent)).toEqual(values);
    amounts.forEach((amount) => expect(amount).toHaveClass("text-right", "tabular-nums"));
  }
});

it("inherits line taxability, submits a saved rate without a manual value, and shows saved breakdowns", async () => {
  const { user, request } = setup(draft, (path, options) => {
    if (path === ratesRoute + "?page=1&scope=active") {
      return { results: [marketRate], page: 1, has_more: false, default_line_taxable: true };
    }
    if (path === url && options?.method === "PATCH") {
      return {
        ...draft, revision: 2, tax_profile_id: marketRate.id, tax_profile: marketRate,
        tax: { mode: "percentage", value: "7.0000", amount: "1.75" }, taxable_subtotal: "25.00", taxable_net_subtotal: "25.00",
        nontaxable_subtotal: "10.10", taxable_discount: "0.00", discounted_taxable_subtotal: "25.00",
      };
    }
  });
  await open(user);
  expect(await screen.findByRole("checkbox", { name: "Taxable 1" })).not.toBeChecked();
  await user.click(screen.getByRole("button", { name: "Add line" }));
  const taxable = screen.getByRole("checkbox", { name: "Taxable 2" });
  expect(taxable).toBeChecked();
  await user.click(taxable);
  expect(taxable).not.toBeChecked();
  await user.click(taxable);
  await user.type(screen.getByLabelText("Description 2"), "Goods");
  await user.clear(screen.getByLabelText("Unit price 2 (USD)"));
  await user.type(screen.getByLabelText("Unit price 2 (USD)"), "25");
  await user.selectOptions(screen.getByLabelText("Tax mode"), "percentage");
  await user.selectOptions(await screen.findByLabelText("Select a saved tax rate"), marketRate.id);
  expect(screen.getByLabelText("Tax value")).toHaveValue("7.00");
  expect(screen.getByLabelText("Tax value")).toHaveAttribute("readonly");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await screen.findByRole("heading", { name: /revision 2/ });
  expect(request).toHaveBeenCalledWith(url, expect.objectContaining({
    method: "PATCH",
    body: { revision: 1, tax_profile_id: marketRate.id, lines: [
      { description: "Labor", quantity: "1", unit_price: "10.10", taxable: false, discount: zeroLineDiscount },
      { description: "Goods", quantity: "1", unit_price: "25.00", taxable: true, discount: zeroLineDiscount },
    ] },
  }));
  expect(screen.getByText(/Tax rate: Market rate · 7.00% · US \/ IN/)).toBeVisible();
  expect(screen.getByText("Taxable amount after discounts")).toBeVisible();
  expect(screen.getByText("Tax (Market rate, 7.00%)").nextElementSibling).toHaveTextContent("$1.75");
});

it("keeps a saved rate snapshot until explicit reselection and allows a custom fixed override", async () => {
  let saved: Invoice = {
    ...draft, tax_profile: marketRate, tax_profile_id: marketRate.id, tax: { mode: "percentage", value: "7.0000", amount: "0.00" },
  };
  const next = { ...marketRate, rate: "8.00" };
  const { user, request } = setup(saved, (path, options) => {
    if (path.startsWith(ratesRoute + "?")) return { results: [next], page: 1, has_more: false, default_line_taxable: false };
    if (path === url && options?.method === "PATCH") {
      saved = saved.revision === 1 ? { ...saved, tax_profile: next, tax: { ...saved.tax, value: "8.0000" }, revision: 2 }
        : { ...saved, tax_profile: null, tax_profile_id: null, tax: { mode: "fixed", value: "8.00", amount: "8.00" }, revision: 3 };
      return saved;
    }
  });
  await open(user);
  expect(await screen.findByText(/Tax rate: Market rate · 7.00%/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Save draft" })).toBeDisabled();
  await user.selectOptions(await screen.findByLabelText("Select a saved tax rate"), marketRate.id);
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await screen.findByRole("heading", { name: /revision 2/ });
  expect(request).toHaveBeenCalledWith(url, expect.objectContaining({ body: { revision: 1, tax_profile_id: marketRate.id } }));
  await user.click(screen.getByRole("button", { name: "Use custom rate" }));
  expect(screen.getByText("Tax rate: Custom rate")).toBeVisible();
  await user.selectOptions(screen.getByLabelText("Tax mode"), "fixed");
  expect(screen.getByText(/Manual override/)).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await screen.findByRole("heading", { name: /revision 3/ });
  expect(screen.getByText("Tax (manual fixed override, $8.00)").nextElementSibling).toHaveTextContent("$8.00");
  expect(screen.queryByText("Taxable net subtotal")).toBeNull();
  expect(request).toHaveBeenCalledWith(url, expect.objectContaining({
    body: { revision: 2, tax: { mode: "fixed", value: "8.00" } },
  }));
});

it("requires legacy taxability review to be saved before issuance and preserves the exact legacy rate", async () => {
  const legacy: Invoice = {
    ...draft, taxability_review_required: true, lines: [{ ...draft.lines[0], taxable: true }],
    tax: { mode: "percentage", value: "7.2501", amount: "0.64" },
  };
  const { user, request } = setup(legacy, (path, options) => {
    if (path === url && options?.method === "PATCH") return { ...legacy, revision: 2, taxability_review_required: false };
  }, admin);
  await open(user);
  const issueButton = screen.getByRole("button", { name: "Issue invoice" });
  expect(issueButton).toBeDisabled();
  expect(screen.getByText(/Review each line and save your confirmation/)).toBeVisible();
  expect(screen.getByLabelText("Tax value")).toHaveValue("7.2501");
  await user.click(screen.getByRole("checkbox", { name: "I reviewed the taxability of every line" }));
  expect(issueButton).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await screen.findByRole("heading", { name: /revision 2/ });
  expect(issueButton).toBeEnabled();
  expect(screen.getByLabelText("Tax value")).toHaveValue("7.2501");
  expect(request).toHaveBeenCalledWith(url, expect.objectContaining({ body: { revision: 1, confirm_taxability_review: true } }));
});

it("validates a new custom rate with native field focus and accepts a corrected rate", async () => {
  const unchanged: Invoice = { ...draft, tax: { mode: "percentage", value: "0.0000", amount: "0.00" } };
  const { user, request } = setup(unchanged, (path, options) => {
    if (path === url && options?.method === "PATCH") {
      return { ...unchanged, revision: 2, tax: { mode: "percentage", value: "8.2500", amount: "0.00" } };
    }
  });
  await open(user);
  const value = screen.getByLabelText("Tax value");
  await user.clear(value);
  await user.type(value, "8.251");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(value).toHaveAttribute("aria-invalid", "true");
  expect(value).toHaveFocus();
  expect(request.mock.calls.some(([, options]) => options?.method === "PATCH")).toBe(false);
  await user.clear(value);
  await user.type(value, "8.25");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await screen.findByRole("heading", { name: /revision 2/ });
  expect(value).toHaveValue("8.25");
});

it("manages saved rates and default taxability from authorized settings", async () => {
  const settingsPath = root + "settings/";
  const initial = {
    letterhead: draft.letterhead, starting_number: 1, starting_number_locked: false, has_graphic: false,
    default_line_taxable: false, default_tax_profile_id: null,
  };
  let rates: (typeof marketRate)[] = [];
  const { user, request } = setup(draft, (path, options) => {
    if (path === settingsPath) return { ...initial, ...options?.body as object };
    if (path === ratesRoute + "?page=1&scope=all") {
      return { results: rates, page: 1, has_more: false, default_line_taxable: false };
    }
    if (path === ratesRoute && options?.method === "POST") {
      rates = [{ ...marketRate, ...options.body as object }];
      return rates[0];
    }
    if (path === ratesRoute + marketRate.id + "/") {
      rates = [{ ...marketRate, ...options?.body as object }];
      return rates[0];
    }
    if (path === ratesRoute + marketRate.id + "/archive/") {
      rates = [{ ...rates[0], archived: true }];
      return rates[0];
    }
  }, admin);
  await user.click(await screen.findByRole("button", { name: "Invoicing settings" }));
  const settings = await screen.findByRole("region", { name: "Sales tax settings" });
  const withinTax = within(settings);
  await user.click(withinTax.getByRole("button", { name: "New tax rate" }));
  await user.type(withinTax.getByLabelText("Tax rate name"), marketRate.name);
  await user.type(withinTax.getByLabelText("Rate (%)"), "7");
  await user.click(withinTax.getByRole("button", { name: "Save tax rate" }));
  await withinTax.findByRole("button", { name: "Edit tax rate Market rate" });
  await user.selectOptions(withinTax.getByLabelText("Default saved tax rate"), marketRate.id);
  await user.click(withinTax.getByLabelText("New lines are taxable by default"));
  await user.click(withinTax.getByRole("button", { name: "Save tax defaults" }));
  expect(await withinTax.findByText("Tax defaults saved.")).toBeVisible();
  expect(request).toHaveBeenCalledWith(settingsPath, expect.objectContaining({
    body: { default_line_taxable: true, default_tax_profile_id: marketRate.id },
  }));
  await user.click(withinTax.getByRole("button", { name: "Edit tax rate Market rate" }));
  await user.clear(withinTax.getByLabelText("Rate (%)"));
  await user.type(withinTax.getByLabelText("Rate (%)"), "8.25");
  await user.click(withinTax.getByRole("button", { name: "Save tax rate" }));
  expect(await within(await withinTax.findByRole("list")).findByText(/Market rate · 8.25%/)).toBeVisible();
  await user.click(withinTax.getByRole("button", { name: "Archive tax rate Market rate" }));
  await user.click(withinTax.getByRole("button", { name: "Confirm archive" }));
  expect(await withinTax.findByText("Archived")).toBeVisible();
  expect(withinTax.getByLabelText("Default saved tax rate")).toHaveValue("");
});

it("asks for missing legacy line classifications on the first edit of a fixed-tax draft", async () => {
  const legacy: Invoice = { ...draft, lines: [{ ...draft.lines[0], taxable: null }] };
  const { user, request } = setup(legacy, (path, options) => {
    if (path === url && options?.method === "PATCH") {
      return { ...legacy, revision: 2, lines: [{ ...legacy.lines[0], taxable: false }], notes: "Updated" };
    }
  });
  await open(user);
  const classification = screen.getByLabelText("Taxability 1");
  await user.type(screen.getByLabelText("Notes"), "Updated");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(classification).toHaveFocus();
  expect(classification).toHaveAccessibleDescription("Choose taxable or non-taxable for this legacy line.");
  expect(request.mock.calls.some(([, options]) => options?.method === "PATCH")).toBe(false);
  await user.selectOptions(classification, "nontaxable");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await screen.findByRole("heading", { name: /revision 2/ });
  expect(screen.getByRole("checkbox", { name: "Taxable 1" })).not.toBeChecked();
  expect(request).toHaveBeenCalledWith(url, expect.objectContaining({
    body: { revision: 1, notes: "Updated", lines: [
      { description: "Labor", quantity: "1", unit_price: "10.10", taxable: false, discount: zeroLineDiscount },
    ] },
  }));
});


it.each([
  [issued, "Invoice actions", ["Duplicate", "Void invoice", "Email invoice"]],
  [voided, "Invoice actions", ["Duplicate"]],
])("uses shared action groups for the %s invoice state", async (invoice, label, expectedActions) => {
  const { user } = setup(invoice, undefined, admin);
  await open(user, invoice.status === "issued" ? "Invoice 000007 · Billing name" : "Invoice 000007 · Billing name");
  const invoiceActions = screen.getByRole("group", { name: label });
  expect(within(invoiceActions).getAllByRole("button").map((action) => action.textContent)).toEqual(expectedActions);
  expect(screen.getByRole("group", { name: "PDF actions" })).toBeVisible();
  if (invoice.status === "issued") expect(within(invoiceActions).getByRole("button", { name: "Void invoice" })).toHaveClass("border-red-700");
});

it("adds catalog and manual lines with editable copies and the existing tax default", async () => {
  const catalog = [
    { name: "Garden kit", sku: "KIT-01", product_type: "physical", price: "35.00" },
    { name: "Garden guide", sku: "GUIDE-01", product_type: "digital", price: "12.50" },
    { name: "Garden planning", sku: "PLAN-01", product_type: "service", price: "80.00" },
  ];
  const catalogPath = root + "catalog/search/";
  const { user, request } = setup(draft, (path, options) => {
    if (path === catalogPath) {
      const { query, page } = options?.body as { query: string; page: number };
      const results = catalog.filter(({ name, sku }) =>
        [name, sku].some((field) => field.toLowerCase().includes(query.toLowerCase())));
      return { results, page, has_more: false };
    }
    if (path.startsWith(ratesRoute + "?")) {
      return { results: [], page: 1, has_more: false, default_line_taxable: true };
    }
    if (path === url && options?.method === "PATCH") return { ...draft, revision: 2 };
  });
  await open(user);
  const addCatalog = screen.getByRole("button", { name: "Add from catalog" });
  for (const [index, item] of catalog.entries()) {
    await waitFor(() => expect(addCatalog).toBeEnabled());
    await user.click(addCatalog);
    const search = screen.getByRole("searchbox", { name: "Find an item by name or SKU" });
    expect(search).toHaveFocus();
    await user.type(search, item.sku.toLowerCase());
    await user.keyboard("{Enter}");
    await waitFor(() => expect(request).toHaveBeenCalledWith(catalogPath, expect.objectContaining({
      method: "POST", body: { query: item.sku.toLowerCase(), page: 1 },
    })));
    await user.click(await screen.findByRole("button", { name: new RegExp(item.name) }));
    const line = index + 2;
    expect(screen.getByLabelText(`Description ${line}`)).toHaveValue(item.name);
    expect(screen.getByLabelText(`Unit price ${line} (USD)`)).toHaveValue(item.price);
    expect(screen.getByLabelText(`Quantity ${line}`)).toHaveValue("1");
    expect(screen.getByRole("checkbox", { name: `Taxable ${line}` })).toBeChecked();
  }
  await user.click(screen.getByRole("button", { name: "Add line" }));
  await user.type(screen.getByLabelText("Description 5"), "Manual work");
  const serviceDescription = screen.getByLabelText("Description 4");
  await user.clear(serviceDescription);
  await user.type(serviceDescription, "Custom plan");
  const digitalPrice = screen.getByLabelText("Unit price 3 (USD)");
  await user.clear(digitalPrice);
  await user.type(digitalPrice, "20");
  const physicalQty = screen.getByLabelText("Quantity 2");
  await user.clear(physicalQty);
  await user.type(physicalQty, "2");
  await user.click(screen.getByRole("checkbox", { name: "Taxable 4" }));
  const discount = screen.getByLabelText("Line discount value 2");
  await user.clear(discount);
  await user.type(discount, "5.00");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  const patch = request.mock.calls.find(([, options]) => options?.method === "PATCH");
  const body = patch?.[1]?.body as { revision: number; lines: unknown[] };
  expect(body.revision).toBe(1);
  expect(body.lines.slice(1)).toEqual([
    { description: "Garden kit", quantity: "2", unit_price: "35.00", taxable: true,
      discount: { mode: "percentage", value: "5.00" } },
    { description: "Garden guide", quantity: "1", unit_price: "20.00", taxable: true, discount: zeroLineDiscount },
    { description: "Custom plan", quantity: "1", unit_price: "80.00", taxable: false, discount: zeroLineDiscount },
    { description: "Manual work", quantity: "1", unit_price: "0.00", taxable: true, discount: zeroLineDiscount },
  ]);
});

it("keeps manual entry available when the invoice catalog is empty", async () => {
  const { user } = setup(draft, (path) => {
    if (path === root + "catalog/search/") return { results: [], page: 1, has_more: false };
  });
  await open(user);
  const addCatalog = screen.getByRole("button", { name: "Add from catalog" });
  await waitFor(() => expect(addCatalog).toBeEnabled());
  await user.click(addCatalog);
  expect(await screen.findByText("No active catalog items. You can add a line manually.")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Add line" }));
  expect(screen.getByLabelText("Description 2")).toHaveValue("");
});
