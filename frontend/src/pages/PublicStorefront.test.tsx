import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { MockInstance } from "vitest";

import App from "../App";
import { PublicStorefront } from "./PublicStorefront";

const descriptionPath = "/api/installation/description/";
const customerIdentityPath = "/api/installation/customer-identity/";
const productsPath = "/api/products/";
const productSection = { type: "product_commerce", data_url: productsPath };
const eligible = { sections: [productSection] };
const hidden = { sections: [] };
const unavailable = { code: "storefront_section_unavailable", detail: "This storefront section is unavailable." };
const installationUninitialized = { code: "installation_uninitialized", detail: "The installation has not been initialized." };
const catalogUnavailable = { code: "catalog_not_configured", detail: "The storefront catalog is not configured." };
const storefrontError = "Unable to load the storefront right now.";
const productError = "Unable to load products right now. Please try again later.";
const product = {
  id: 42,
  name: "Example product",
  description: "Example description",
  product_type: "physical",
  price: "29.99",
  is_active: true,
  created_at: "2026-12-25T15:00:00Z",
  images: [{
    portable_id: "00000000-0000-4000-8000-000000000001",
    url: "https://images.example/product.png",
    alt_text: "Product photo",
    sort_order: 0,
    is_primary: true,
  }],
};

function reply(body: unknown, status = 200) {
  return Response.json(body, { status });
}

function deferredResponse() {
  let resolve!: (value: Response) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<Response>((accept, fail) => {
    resolve = accept;
    reject = fail;
  });
  return { promise, resolve, reject };
}

function movedTo(path: string) {
  window.history.pushState({}, "", path);
  fireEvent(window, new PopStateEvent("popstate"));
}

function publicPaths(requests: MockInstance<typeof fetch>) {
  return requests.mock.calls.map(([path]) => path).filter((path) => path === descriptionPath || path === productsPath);
}

function expectNoProducts() {
  expect(screen.queryByRole("heading", { name: "Products" })).not.toBeInTheDocument();
  expect(screen.queryByText("Explore our currently available catalog.")).not.toBeInTheDocument();
  expect(screen.queryByText("Loading products...")).not.toBeInTheDocument();
  expect(screen.queryByText("No products available.")).not.toBeInTheDocument();
  expect(screen.queryByText(productError)).not.toBeInTheDocument();
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
}

beforeEach(() => {
  vi.restoreAllMocks();
  window.history.replaceState({}, "", "/");
});

it("validates the description before anonymously requesting Products at the fixed path", async () => {
  const description = deferredResponse();
  const products = deferredResponse();
  const fetch = vi.spyOn(globalThis, "fetch")
    .mockReturnValueOnce(description.promise)
    .mockReturnValueOnce(products.promise);
  render(<PublicStorefront />);

  expect(screen.getByRole("status")).toHaveTextContent("Loading storefront…");
  expect(fetch.mock.calls.map(([path]) => path)).toEqual([descriptionPath]);
  expectNoProducts();

  description.resolve(reply({ sections: [
    { type: "future_section", data_url: "/future_section/v2-42" },
    { ...productSection, futureProperty: true },
  ] }));
  expect(await screen.findByText("Loading products...")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Products" })).toBeInTheDocument();
  expect(fetch.mock.calls.map(([path]) => path)).toEqual([descriptionPath, productsPath]);
  for (const [, options] of fetch.mock.calls) {
    expect(options).toMatchObject({
      method: "GET", cache: "no-store", credentials: "omit", headers: { Accept: "application/json" },
      signal: expect.any(AbortSignal),
    });
  }

  products.resolve(reply([product]));
  expect(await screen.findByRole("heading", { name: product.name })).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Product photo" })).toHaveAttribute("src", product.images[0].url);
  expect(screen.getByText("$29.99")).toBeInTheDocument();
});

it.each([
  ["unconfigured", hidden],
  ["explicitly hidden", hidden],
  ["unsupported only", { extra: "ignored", sections: [{ type: "future", data_url: "/valid_42/path-2/" }] }],
])("renders only the public shell for %s", async (_label, description) => {
  const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async (path) => (
    path === descriptionPath ? reply(description) :
      path === customerIdentityPath ? reply({ is_enabled: true }) : reply({}, 401)
  ));
  render(<App />);
  expect(await screen.findByRole("heading", { name: "Commerce Architect" })).toBeInTheDocument();
  const signIn = await screen.findByRole("button", { name: "Sign in | Register" });
  await waitFor(() => expect(screen.queryByText("Loading storefront…")).not.toBeInTheDocument());
  fireEvent.click(signIn);
  expect(screen.getByRole("heading", { name: "Welcome back" })).toBeInTheDocument();
  expectNoProducts();
  expect(publicPaths(fetch)).toEqual([descriptionPath]);
});

it.each([
  ["uninitialized", 503, installationUninitialized],
  ["awaiting first Owner acceptance", 200, { sections: [], setup_pending: true }],
])("shows the neutral public page when %s", async (_label, status, description) => {
  const pending = deferredResponse();
  const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async (path) => (
    path === descriptionPath ? pending.promise : reply({}, 401)
  ));
  window.history.replaceState({}, "", "/login");
  render(<App />);
  expect(screen.queryByText("Sign in | Register")).not.toBeInTheDocument();
  pending.resolve(reply(description, status));
  expect(await screen.findByRole("heading", { name: "Coming soon" })).toBeVisible();
  expect(screen.getByRole("heading", { name: "Commerce Architect" })).toBeVisible();
  expect(screen.getByText("This site is currently being prepared.")).toBeVisible();
  expect(screen.queryByText("Authentication and catalog development surface")).not.toBeInTheDocument();
  expect(screen.queryByText("Sign in | Register")).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Welcome back" })).not.toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  expectNoProducts();
  expect(publicPaths(fetch)).toEqual([descriptionPath]);
});

it("shows the normal public controls after ownership is accepted and the page is revalidated", async () => {
  let ready = false;
  const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async (path) => (
    path === descriptionPath ? reply(ready ? hidden : { sections: [], setup_pending: true }) :
      path === customerIdentityPath ? reply({ is_enabled: ready }) : reply({}, 401)
  ));
  render(<App />);
  expect(await screen.findByText("Coming soon")).toBeVisible();
  ready = true;
  fireEvent(window, new PageTransitionEvent("pageshow", { persisted: true }));
  expect(await screen.findByRole("button", { name: "Sign in | Register" })).toBeVisible();
  expect(screen.queryByText("Coming soon")).not.toBeInTheDocument();
  expectNoProducts();
  expect(publicPaths(fetch)).toEqual([descriptionPath, descriptionPath]);
});

it.each([
  ["network failure", () => Promise.reject(new Error("offline"))],
  ["invalid JSON", async () => new Response("<html>")],
  ["generic failure", async () => reply({}, 500)],
  ["inactive scope", async () => reply(catalogUnavailable, 503)],
  ["uninitialized code with the wrong status", async () => reply(installationUninitialized, 500)],
  ["successful status other than 200", async () => reply(eligible, 201)],
])("shows the generic storefront error for %s and retries the description", async (_label, first) => {
  const fetch = vi.spyOn(globalThis, "fetch")
    .mockImplementationOnce(first)
    .mockResolvedValueOnce(reply(hidden));
  render(<PublicStorefront />);
  expect(await screen.findByRole("alert")).toHaveTextContent(storefrontError);
  expectNoProducts();
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(screen.getByRole("status")).toHaveTextContent("Loading storefront…");
  await waitFor(() => expect(screen.queryByRole("status")).not.toBeInTheDocument());
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(fetch.mock.calls.map(([path]) => path)).toEqual([descriptionPath, descriptionPath]);
});

it.each<[string, unknown]>([
  ["null root", null], ["array root", []], ["missing sections", {}], ["invalid sections", { sections: null }],
  ["malformed readiness", { sections: [], setup_pending: "true" }],
  ["pending with sections", { ...eligible, setup_pending: true }],
  ["null item", { sections: [productSection, null] }],
  ["duplicate Product Commerce", { sections: [productSection, productSection] }],
  ["missing type", { sections: [{ data_url: productsPath }] }],
  ["empty type", { sections: [{ type: "", data_url: productsPath }] }],
  ["missing URL", { sections: [{ type: "future" }] }],
  ["invalid URL type", { sections: [{ type: "future", data_url: 12 }] }],
  ["wrong Product path", { sections: [{ ...productSection, data_url: "/api/products" }] }],
  ...[
    "https://other.example/asset", "//other.example/asset", "relative/route", "/",
    "/first//second", "/first/../second", "/first/./second", "/encoded%2fpath", "/white space",
    "/trailing\n", "/query?key=value", "/fragment#id", "/first\\second",
  ].map((data_url) => [JSON.stringify(data_url), { sections: [productSection, { type: "future", data_url }] }] as [string, unknown]),
])("rejects malformed description %s without fetching a section URL", async (_label, body) => {
  const fetch = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(reply(body));
  render(<PublicStorefront />);
  expect(await screen.findByRole("alert")).toHaveTextContent(storefrontError);
  expectNoProducts();
  expect(fetch.mock.calls.map(([path]) => path)).toEqual([descriptionPath]);
});

it("keeps the existing empty state for an eligible empty catalog", async () => {
  vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(reply(eligible)).mockResolvedValueOnce(reply([]));
  render(<PublicStorefront />);
  expect(await screen.findByText("No products available.")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Products" })).toBeInTheDocument();
});

it.each([
  ["network error", () => Promise.reject(new Error("offline"))],
  ["generic 404", async () => reply({ detail: "Not found" }, 404)],
  ["generic 503", async () => reply({}, 503)],
  ["wrong eligibility status", async () => reply(unavailable, 503)],
  ["wrong code", async () => reply(catalogUnavailable, 404)],
  ["malformed array", async () => reply([null])],
  ["malformed image", async () => reply([{ ...product, images: [null] }])],
  ["malformed collection", async () => reply({ results: [product] })],
])("keeps the Products error for %s", async (_label, result) => {
  const fetch = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(reply(eligible)).mockImplementationOnce(result);
  render(<PublicStorefront />);
  expect(await screen.findByText(productError)).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Products" })).toBeInTheDocument();
  expect(screen.queryByText(storefrontError)).not.toBeInTheDocument();
  expect(fetch.mock.calls.map(([path]) => path)).toEqual([descriptionPath, productsPath]);
});

it.each([
  [404, unavailable, hidden],
  [503, catalogUnavailable, { sections: [{ type: "future", data_url: "/safe" }] }],
])("clears Products and rechecks the description for HTTP %s", async (status, error, outcome) => {
  const products = deferredResponse();
  const recheck = deferredResponse();
  const fetch = vi.spyOn(globalThis, "fetch")
    .mockResolvedValueOnce(reply(eligible))
    .mockReturnValueOnce(products.promise)
    .mockReturnValueOnce(recheck.promise);
  render(<PublicStorefront />);
  expect(await screen.findByText("Loading products...")).toBeInTheDocument();

  products.resolve(reply(error, status));
  expect(await screen.findByText("Loading storefront…")).toBeInTheDocument();
  expectNoProducts();
  recheck.resolve(reply(outcome));
  await waitFor(() => expect(screen.queryByRole("status")).not.toBeInTheDocument());
  expectNoProducts();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(fetch.mock.calls.map(([path]) => path)).toEqual([descriptionPath, productsPath, descriptionPath]);
});

it.each([
  ["still eligible", reply(eligible)],
  ["failed", reply({}, 500)],
  ["malformed", reply({ sections: [null] })],
])("requires explicit retry after a %s automatic description recheck", async (_label, secondDescription) => {
  const fetch = vi.spyOn(globalThis, "fetch")
    .mockResolvedValueOnce(reply(eligible))
    .mockResolvedValueOnce(reply(unavailable, 404))
    .mockResolvedValueOnce(secondDescription)
    .mockResolvedValueOnce(reply(eligible))
    .mockResolvedValueOnce(reply([product]));
  render(<PublicStorefront />);

  expect(await screen.findByRole("alert")).toHaveTextContent(storefrontError);
  expectNoProducts();
  expect(fetch.mock.calls.map(([path]) => path)).toEqual([descriptionPath, productsPath, descriptionPath]);
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("heading", { name: product.name })).toBeInTheDocument();
  expect(fetch.mock.calls.map(([path]) => path)).toEqual([
    descriptionPath, productsPath, descriptionPath, descriptionPath, productsPath,
  ]);
});

it.each([
  ["description success", descriptionPath, () => reply(eligible), false],
  ["description failure", descriptionPath, () => new Error("offline"), true],
  ["Product success", productsPath, () => reply([product]), false],
  ["Product eligibility rejection", productsPath, () => reply(unavailable, 404), false],
  ["Product network failure", productsPath, () => new Error("offline"), true],
] as const)("ignores stale %s after navigation", async (_label, stage, oldResult, reject) => {
  const old = deferredResponse();
  const fresh = deferredResponse();
  let descriptions = 0;
  const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async (path) => {
    if (path === descriptionPath) {
      if (descriptions === 2) return fresh.promise;
      if (descriptions++ === 1) return reply(hidden);
      return stage === descriptionPath ? old.promise : reply(eligible);
    }
    if (path === productsPath) return old.promise;
    return reply({}, 401);
  });
  render(<App />);
  if (stage === productsPath) expect(await screen.findByText("Loading products...")).toBeInTheDocument();
  const original = fetch.mock.calls.find(([path]) => path === stage)?.[1]?.signal;
  expect(original?.aborted).toBe(false);
  movedTo("/manage");
  const viewSite = screen.getByRole("link", { name: "View site" });
  expect(original?.aborted).toBe(true);
  expectNoProducts();
  movedTo(viewSite.getAttribute("href")!);
  expect(screen.getByRole("status")).toHaveTextContent("Loading storefront…");

  await act(async () => {
    const result = oldResult();
    if (reject) old.reject(result);
    else old.resolve(result as Response);
  });
  expectNoProducts();
  expect(screen.queryByText(storefrontError)).not.toBeInTheDocument();
  fresh.resolve(reply(hidden));
  await waitFor(() => expect(screen.queryByText("Loading storefront…")).not.toBeInTheDocument());
  expect(publicPaths(fetch)).toEqual(stage === descriptionPath
    ? [descriptionPath, descriptionPath, descriptionPath]
    : [descriptionPath, productsPath, descriptionPath, descriptionPath]);
});

it("revalidates a BFCache-restored public document and clears its prior Products", async () => {
  const restored = deferredResponse();
  const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async (path) => {
    if (path === descriptionPath) {
      const entries = publicPaths(fetch).filter((url) => url === descriptionPath);
      return entries.length === 1 ? reply(eligible) : restored.promise;
    }
    if (path === productsPath) return reply([product]);
    return reply({}, 401);
  });
  render(<App />);
  expect(await screen.findByRole("heading", { name: product.name })).toBeInTheDocument();
  fireEvent(window, new PageTransitionEvent("pageshow"));
  expect(publicPaths(fetch)).toEqual([descriptionPath, productsPath]);
  fireEvent(window, new PageTransitionEvent("pagehide", { persisted: true }));
  fireEvent(window, new PageTransitionEvent("pageshow", { persisted: true }));
  expectNoProducts();
  expect(screen.getByRole("status")).toHaveTextContent("Loading storefront…");
  restored.resolve(reply(hidden));
  await waitFor(() => expect(screen.queryByRole("status")).not.toBeInTheDocument());
  expect(publicPaths(fetch)).toEqual([descriptionPath, productsPath, descriptionPath]);
});

it.each(["/verify-email", "/reset-password", "/accept-organization-ownership"])("makes no public reads from %s", async (route) => {
  window.history.replaceState({}, "", route);
  const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async () => reply({}, 401));
  render(<App />);
  await act(async () => {});
  expect(publicPaths(fetch)).toEqual([]);
  expectNoProducts();
});

it.each([
  ["disabled", { is_enabled: false }, 200],
  ["unavailable", {}, 503],
])("keeps a visible catalog while customer identity is %s", async (_state, identity, status) => {
  vi.spyOn(globalThis, "fetch").mockImplementation(async (path) => {
    if (path === descriptionPath) return reply(eligible);
    if (path === productsPath) return reply([product]);
    if (path === customerIdentityPath) return reply(identity, status);
    return reply({}, 401);
  });
  render(<App />);

  expect(await screen.findByRole("heading", { name: product.name })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Sign in | Register" })).not.toBeInTheDocument();
});

it.each([
  [false, false], [true, false], [false, true], [true, true],
])("renders the literal saved header with CIAM=%s and Products=%s", async (ciam, products) => {
  const title = "<Harbor> & Sons";
  const description = "<strong>Plain text</strong>";
  vi.spyOn(globalThis, "fetch").mockImplementation(async (path) => {
    if (path === descriptionPath) return reply({
      ...(products ? eligible : hidden), website_title: title, website_description: description,
    });
    if (path === customerIdentityPath) return reply({ is_enabled: ciam });
    if (path === productsPath) return reply([product]);
    return reply({}, 401);
  });
  render(<App />);
  expect(await screen.findByRole("heading", { name: title })).toBeVisible();
  expect(screen.getByText(description)).toBeVisible();
  expect(screen.queryByText("Plain text", { selector: "strong" })).not.toBeInTheDocument();
  if (ciam) expect(await screen.findByRole("button", { name: "Sign in | Register" })).toBeVisible();
  else expect(screen.queryByRole("button", { name: "Sign in | Register" })).not.toBeInTheDocument();
  expect(Boolean(screen.queryByRole("heading", { name: "Products" }))).toBe(products);
});

it("hides a saved empty website description", async () => {
  vi.spyOn(globalThis, "fetch").mockImplementation(async (path) => path === descriptionPath ? reply({
    ...hidden, website_title: "Harbor", website_description: "",
  }) : reply({}, 401));
  const { container } = render(<App />);
  expect(await screen.findByRole("heading", { name: "Harbor" })).toBeVisible();
  expect(container.querySelector("header p")).toBeNull();
});
