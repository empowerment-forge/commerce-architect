import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import App from "../App";
import { PRODUCT_LIST_PATH } from "../api/products";
import type { OperatorOrganization } from "../types/operator";

const identity = {
  id: 17, username: "alice", first_name: "Alice", last_name: "",
  phone: "", email: "alice@example.com", email_verified: true, email_verified_at: null,
};

const customerIdentityPath = "/api/installation/customer-identity/";
const installationDescriptionPath = "/api/installation/description/";
const ciamPath = "/api/operator/organizations/10/capabilities/ciam/";

const managementSignIn = "/api/operator/sign-in/";
const signInDenied = "Unable to sign in to Management with these credentials.";

const accessDeniedMessage = "You do not have access to the management workspace.";

const harbor: OperatorOrganization = {
  id: 10, name: "Harbor", status: "active", role: "owner",
  areas: ["organization", "capabilities"],
  permissions: ["organization.capabilities.view", "organization.view"],
};
const orchard: OperatorOrganization = {
  id: 11, name: "Orchard", status: "active", role: "staff",
  areas: ["organization"], permissions: ["organization.view"],
};

function reply(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

function mockSession({
  websiteSettings = () => reply({}, 404),
  installationDescription = () => reply({ sections: [] }),
  signedIn = true,
  access = () => reply({ organizations: [harbor] }),
  refresh,
  login = () => reply({ access: "signed-in" }),
  logout = () => reply({ detail: "Logged out." }),
  updateAccount = () => reply(identity),
  customerIdentity = () => true,
  ciamDetail = () => reply({ organization_id: 10, key: "ciam", state: { configured: false, is_enabled: false }, actions: [] }),
  reauth = () => reply({ proof: "ciam-proof", expires_in: 300 }),
  ciamTransition = () => reply({}, 400),
  contacts = () => reply({}, 404),
  invoices = () => reply({ results: [], page: 1, has_more: false }),
  products = () => reply({ results: [], page: 1, has_more: false }),
}: {
  websiteSettings?: (init?: RequestInit) => Response;
  installationDescription?: () => Response;
  signedIn?: boolean;
  access?: () => Response | Promise<Response>;
  refresh?: () => Response | Promise<Response>;
  login?: () => Response;
  logout?: () => Response;
  updateAccount?: () => Response;
  customerIdentity?: () => boolean;
  ciamDetail?: () => Response;
  reauth?: (init?: RequestInit) => Response;
  ciamTransition?: (init?: RequestInit) => Response;
  contacts?: (path: string, init?: RequestInit) => Response | Promise<Response>;
  invoices?: (path: string, init?: RequestInit) => Response | Promise<Response>;
  products?: (path: string, init?: RequestInit) => Response | Promise<Response>;
} = {}) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    if (/^\/api\/operator\/organizations\/\d+\/contacts\//.test(String(input))) {
      return contacts(String(input), init);
    }
    if (/^\/api\/operator\/organizations\/\d+\/invoices\//.test(String(input))) {
      return invoices(String(input), init);
    }
    if (/^\/api\/operator\/organizations\/\d+\/products\//.test(String(input))) {
      return products(String(input), init);
    }
    switch (String(input)) {
      case "/api/auth/refresh/":
        return refresh ? refresh() : signedIn ? reply({ access: "restored" }) : reply({}, 401);
      case "/api/auth/me/": return init?.method === "PATCH" ? updateAccount() : reply(identity);
      case "/api/auth/token/":
      case managementSignIn: return login();
      case "/api/auth/logout/": return logout();
      case "/api/auth/reauthenticate/": return reauth(init);
      case ciamPath: return ciamDetail();
      case ciamPath + "transitions/": return ciamTransition(init);
      case customerIdentityPath: return reply({ is_enabled: customerIdentity() });
      case "/api/operator/access-context/": return access();
      case "/api/operator/organizations/10/website-settings/": return websiteSettings(init);
      case "/api/operator/organizations/10/capabilities/": return reply({
        organization_id: 10,
        capabilities: [{
          key: "product_commerce", name: "Product Commerce", installed: true,
          state: { configured: false, is_enabled: false, is_publicly_shown: false },
          is_configured_storefront: false, actions: [],
        }],
      });
      case installationDescriptionPath: return installationDescription();
      default: throw new Error("Unexpected request: " + String(input));
    }
  });
}

async function submitLogin() {
  const user = userEvent.setup();
  await screen.findByRole("heading", { name: "Operator sign-in" });
  await user.type(screen.getByLabelText("Username or Email"), "alice@example.com");
  await user.type(screen.getByLabelText("Password"), "example-password");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  return user;
}

function deferredResponse() {
  let resolve!: (response: Response) => void;
  const promise = new Promise<Response>((done) => { resolve = done; });
  return { resolve, promise };
}

describe("Management at /manage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.history.replaceState({}, "", "/manage");
  });

  it("shows field errors, saves website settings, and reloads the saved values on reopening", async () => {
    let settings = { website_title: "Commerce Architect", website_description: "Default description" };
    mockSession({
      access: () => reply({ organizations: [{ ...harbor, website_settings_available: true }] }),
      installationDescription: () => reply({ sections: [], ...settings }),
      websiteSettings: (init) => {
        if (init?.method === "PUT") {
          const next = JSON.parse(String(init.body)) as typeof settings;
          if (!next.website_title.trim()) return reply({ website_title: ["This field may not be blank."] }, 400);
          settings = { website_title: next.website_title.trim(), website_description: next.website_description.trim() };
        }
        return reply(settings);
      },
    });
    const { unmount } = render(<App />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Organization" }));
    const title = await screen.findByRole("textbox", { name: "Website title" });
    const description = screen.getByRole("textbox", { name: "Website description" });
    const save = screen.getByRole("button", { name: "Save website settings" });
    expect(title).toHaveValue("Commerce Architect");
    await user.clear(title);
    await user.type(title, " ");
    await user.click(save);
    expect(await screen.findByText("This field may not be blank.")).toBeVisible();
    expect(title).toHaveAttribute("aria-invalid", "true");
    await user.type(title, " Harbor Supply ");
    await user.clear(description);
    await user.click(save);
    expect(await screen.findByText("Website settings saved.")).toBeVisible();
    expect(screen.getByRole("heading", { name: "Harbor" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Capabilities" }));
    await user.click(await screen.findByRole("button", { name: "Organization" }));
    expect(await screen.findByRole("textbox", { name: "Website title" })).toHaveValue("Harbor Supply");
    expect(screen.getByRole("textbox", { name: "Website description" })).toHaveValue("");
    unmount();
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Harbor" })).toBeVisible();
    expect(screen.getByRole("heading", { level: 1, name: "Harbor Supply Management" })).toBeVisible();
  });

  it.each([
    { ciam: false, products: false }, { ciam: true, products: false },
    { ciam: false, products: true }, { ciam: true, products: true },
  ])("uses the website title before and after sign-in with CIAM $ciam and Product Commerce $products", async ({ ciam, products }) => {
    const fetch = mockSession({
      signedIn: false,
      customerIdentity: () => ciam,
      ciamDetail: () => reply({ organization_id: 10, key: "ciam", state: { configured: ciam, is_enabled: ciam }, actions: [] }),
      installationDescription: () => reply({
        website_title: "<Harbor> & Sons",
        sections: products ? [{ type: "product_commerce", data_url: PRODUCT_LIST_PATH }] : [],
      }),
    });
    render(<App />);
    await screen.findByRole("heading", { name: "Operator sign-in" });
    const heading = { level: 1, name: "<Harbor> & Sons Management" };
    expect(screen.getByRole("heading", heading)).toBeVisible();

    await submitLogin();
    expect(await screen.findByRole("heading", { name: "Harbor" })).toBeVisible();
    expect(await screen.findByText(`Customer accounts: ${ciam ? "Enabled" : "Disabled"}`)).toBeVisible();
    expect(screen.getByRole("heading", heading)).toBeVisible();
    const paths = fetch.mock.calls.map(([path]) => path);
    expect(paths.filter((path) => path === installationDescriptionPath)).toHaveLength(1);
    expect(paths).not.toContain(customerIdentityPath);
    expect(paths).not.toContain(PRODUCT_LIST_PATH);
  });

  it("signs in an Owner without rendering public authentication or fetching products", async () => {
    const fetch = mockSession({ signedIn: false });
    render(<App />);
    await screen.findByRole("heading", { name: "Operator sign-in" });
    expect(screen.getByRole("heading", { level: 1, name: "Commerce Architect Management" })).toBeVisible();
    const user = await submitLogin();

    expect(await screen.findByRole("heading", { name: "Capabilities" })).toBeVisible();
    expect(await screen.findByText("Customer accounts: Disabled")).toBeVisible();
    expect(screen.getByRole("heading", { name: "Commerce Architect Management" })).toBeVisible();
    expect(screen.getByText("Signed in as alice")).toBeVisible();
    expect(screen.getByText("Organization role: Owner")).toBeVisible();
    expect(screen.getByRole("heading", { name: "Harbor" })).toBeVisible();
    expect(screen.queryByRole("button", { name: /sign in \| register/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Team|Products|Orders|Customers/ })).not.toBeInTheDocument();
    expect(fetch.mock.calls.map(([url]) => url)).toEqual([
      "/api/installation/description/", "/api/auth/refresh/", managementSignIn, "/api/auth/me/",
      "/api/operator/access-context/",
      "/api/operator/organizations/10/capabilities/", ciamPath,
    ]);
    expect(fetch.mock.calls.at(-1)?.[1]?.headers).toEqual({
      Accept: "application/json", Authorization: "Bearer signed-in",
    });

    await user.click(screen.getByRole("button", { name: "Organization" }));
    expect(await screen.findByText("Organization ID")).toBeVisible();
    expect(screen.getByText("Your membership")).toBeVisible();
    expect(window.location.pathname).toBe("/manage");

    await user.click(screen.getByRole("button", { name: "Account" }));
    expect(screen.getByRole("button", { name: "Update account" })).toBeVisible();
    expect(within(screen.getByRole("group", { name: "Account actions" }))
      .queryByRole("button", { name: "Sign out" })).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Sign out" })).toHaveLength(1);
  });

  it.each([false, true])("keeps a rejected Management sign-in retryable with CIAM enabled: %s", async (enabled) => {
    const login = vi.fn()
      .mockReturnValueOnce(reply({ detail: signInDenied }, 403))
      .mockReturnValue(reply({ access: "operator" }));
    const fetch = mockSession({ signedIn: false, login, customerIdentity: () => enabled });
    render(<App />);
    const user = await submitLogin();

    expect(await screen.findByRole("alert")).toHaveTextContent(signInDenied);
    expect(window.location.pathname).toBe("/manage");
    expect(fetch.mock.calls.map(([url]) => url)).not.toContain("/api/operator/access-context/");
    expect(fetch.mock.calls.map(([url]) => url)).not.toContain("/api/auth/token/");
    expect(fetch.mock.calls.map(([url]) => url)).not.toContain("/api/auth/me/");

    const username = screen.getByLabelText("Username or Email");
    await user.clear(username);
    await user.type(username, "operator");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { name: "Harbor" })).toBeVisible();
    expect(login).toHaveBeenCalledTimes(2);
  });

  it("restores authorization before showing an Administrator workspace and signs out after a server failure", async () => {
    const context = deferredResponse();
    const fetch = mockSession({
      access: () => context.promise,
      logout: () => reply({}, 503),
    });
    const user = userEvent.setup();
    render(<App />);

    expect(await screen.findByText("Checking management access…")).toBeVisible();
    expect(screen.queryByText("Harbor")).not.toBeInTheDocument();
    await act(() => context.resolve(reply({ organizations: [{ ...harbor, role: "administrator" }] })));
    expect(await screen.findByText("Organization role: Administrator")).toBeVisible();
    expect(fetch.mock.calls.map(([url]) => url)).not.toContain("/api/auth/token/");

    await user.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Operator sign-in" })).toBeVisible();
    expect(screen.queryByText("Harbor")).not.toBeInTheDocument();
    expect(fetch.mock.calls.map(([url]) => url)).toContain("/api/auth/logout/");
    expect(window.location.pathname).toBe("/manage");
  });

  it.each([false, true])("supports explicit sign-out of a denied session with CIAM enabled: %s", async (enabled) => {
    let hasCookie = true;
    const access = vi.fn()
      .mockReturnValueOnce(reply({ code: "operator_not_authorized" }, 403))
      .mockReturnValue(reply({ organizations: [harbor] }));
    const logout = vi.fn()
      .mockReturnValueOnce(reply({}, 503))
      .mockImplementation(() => {
        hasCookie = false;
        return reply({ detail: "Logged out." });
      });
    const fetch = mockSession({
      access, logout, customerIdentity: () => enabled,
      refresh: () => hasCookie ? reply({ access: "customer" }) : reply({}, 401),
    });
    const user = userEvent.setup();
    const initial = render(<App />);

    expect(await screen.findByRole("alert")).toHaveTextContent(accessDeniedMessage);
    expect(window.location.pathname).toBe("/manage");
    expect(screen.queryByRole("button", { name: "Account" })).not.toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Management areas" })).not.toBeInTheDocument();
    expect(logout).not.toHaveBeenCalled();
    expect(hasCookie).toBe(true);

    await user.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByText("Sign-out could not be completed. Try again.")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Operator sign-in" })).toBeVisible();

    initial.unmount();
    render(<App />);
    await submitLogin();
    expect(await screen.findByRole("heading", { name: "Harbor" })).toBeVisible();
    expect(hasCookie).toBe(false);
    expect(fetch.mock.calls.filter(([url]) => url === managementSignIn)).toHaveLength(1);
  });

  it("clears the active Organization and open management account panel when access is revoked", async () => {
    const revoked = deferredResponse();
    const access = vi.fn<() => Response | Promise<Response>>()
      .mockImplementationOnce(() => reply({ organizations: [harbor] }))
      .mockImplementationOnce(() => revoked.promise);
    const fetch = mockSession({ access });
    const user = userEvent.setup();
    render(<App />);

    expect(await screen.findByRole("heading", { name: "Harbor" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Account" }));
    expect(screen.getByRole("heading", { name: "Account" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Organization" }));
    expect(await screen.findByText("Checking management access…")).toBeVisible();
    expect(screen.queryByText("Harbor")).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Account" })).not.toBeInTheDocument();

    await act(() => revoked.resolve(reply({ code: "operator_not_authorized" }, 403)));
    expect(await screen.findByRole("alert")).toHaveTextContent(accessDeniedMessage);
    expect(window.location.pathname).toBe("/manage");
    expect(screen.getByRole("button", { name: "Sign out" })).toBeVisible();
    expect(screen.queryByText("Harbor")).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Account" })).not.toBeInTheDocument();
    expect(fetch.mock.calls.map(([url]) => url)).not.toContain("/api/auth/logout/");
  });

  it("requires a chooser and revalidates switching without showing the previous scope or changing the URL", async () => {
    const switching = deferredResponse();
    const access = vi.fn<() => Response | Promise<Response>>()
      .mockImplementationOnce(() => reply({ organizations: [harbor, orchard] }))
      .mockImplementationOnce(() => reply({ organizations: [harbor, orchard] }))
      .mockImplementationOnce(() => switching.promise);
    mockSession({ access });
    const user = userEvent.setup();
    render(<App />);

    const chooser = await screen.findByLabelText("Organization to manage");
    expect(chooser).toHaveValue("");
    await user.selectOptions(chooser, "10");
    expect(await screen.findByRole("heading", { name: "Harbor" })).toBeVisible();
    await user.selectOptions(screen.getByLabelText("Organization to manage"), "11");
    expect(await screen.findByText("Checking management access…")).toBeVisible();
    expect(screen.queryByText("Harbor")).not.toBeInTheDocument();
    await act(() => switching.resolve(reply({ organizations: [harbor, orchard] })));

    expect(await screen.findByRole("heading", { name: "Orchard" })).toBeVisible();
    expect(screen.getByText("Organization role: Staff")).toBeVisible();
    const navigation = screen.getByRole("navigation", { name: "Management areas" });
    expect(within(navigation).queryByRole("button", { name: "Capabilities" })).not.toBeInTheDocument();
    expect(window.location.pathname).toBe("/manage");
    expect(access).toHaveBeenCalledTimes(3);
  });

  it("keeps an authorized Organization selectable when an area becomes unavailable", async () => {
    const access = vi.fn<() => Response | Promise<Response>>()
      .mockImplementationOnce(() => reply({ organizations: [harbor] }))
      .mockImplementation(() => reply({
        organizations: [{ ...orchard, id: harbor.id, name: harbor.name }],
      }));
    mockSession({ access });
    const user = userEvent.setup();
    render(<App />);

    await user.click(await screen.findByRole("button", { name: "Capabilities" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("selected management context is unavailable");
    expect(screen.queryByRole("heading", { name: "Harbor" })).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Organization to manage"), "10");
    expect(await screen.findByRole("heading", { name: "Harbor" })).toBeVisible();
    expect(screen.getByText("Organization role: Staff")).toBeVisible();
    expect(window.location.pathname).toBe("/manage");
  });

  it.each([503, 403])("retries an access check with HTTP %s outside the denial contract", async (status) => {
    const access = vi.fn<() => Response>()
      .mockImplementationOnce(() => reply({}, status))
      .mockImplementationOnce(() => reply({ organizations: [harbor] }));
    mockSession({ access });
    const user = userEvent.setup();
    render(<App />);

    expect(await screen.findByRole("alert")).toHaveTextContent("Try again");
    expect(screen.queryByText(accessDeniedMessage)).not.toBeInTheDocument();
    expect(window.location.pathname).toBe("/manage");
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "Harbor" })).toBeVisible();
  });

  it("handles terminal session expiry through the shared requester", async () => {
    const refresh = vi.fn<() => Response>()
      .mockImplementationOnce(() => reply({ access: "restored" }))
      .mockImplementationOnce(() => reply({}, 401));
    const fetch = mockSession({ refresh, access: () => reply({}, 401) });
    render(<App />);

    expect(await screen.findByRole("heading", { name: "Operator sign-in" })).toBeVisible();
    expect(screen.getByRole("alert")).toHaveTextContent("Your session has expired");
    expect(window.location.pathname).toBe("/manage");
    await waitFor(() => expect(refresh).toHaveBeenCalledTimes(2));
    expect(fetch.mock.calls.map(([url]) => url)).not.toContain("/api/products/");
    expect(fetch.mock.calls.filter(([url]) => url === "/api/installation/description/")).toHaveLength(1);
  });

  it("offers retry when token refresh is temporarily unavailable", async () => {
    const refresh = vi.fn<() => Response>()
      .mockImplementationOnce(() => reply({ access: "restored" }))
      .mockImplementationOnce(() => reply({}, 503))
      .mockImplementationOnce(() => reply({ access: "renewed" }));
    const access = vi.fn<() => Response>()
      .mockImplementationOnce(() => reply({}, 401))
      .mockImplementationOnce(() => reply({}, 401))
      .mockImplementationOnce(() => reply({ organizations: [harbor] }));
    mockSession({ refresh, access });
    const user = userEvent.setup();
    render(<App />);

    expect(await screen.findByRole("alert")).toHaveTextContent("Try again");
    expect(screen.queryByRole("button", { name: "Account" })).not.toBeInTheDocument();
    expect(window.location.pathname).toBe("/manage");
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "Harbor" })).toBeVisible();
  });

  it("completes a rotating refresh before signing out without restoring the old workspace", async () => {
    const rotation = deferredResponse();
    const refresh = vi.fn<() => Response | Promise<Response>>()
      .mockImplementationOnce(() => reply({ access: "restored" }))
      .mockImplementationOnce(() => rotation.promise);
    const fetch = mockSession({ refresh, updateAccount: () => reply({}, 401) });
    const user = userEvent.setup();
    render(<App />);

    await user.click(await screen.findByRole("button", { name: "Account" }));
    await user.click(screen.getByRole("button", { name: "Update account" }));
    await user.type(screen.getByLabelText("Last name"), "Example");
    await user.click(screen.getByRole("button", { name: "Update information" }));
    await waitFor(() => expect(refresh).toHaveBeenCalledTimes(2));
    await user.click(screen.getByRole("button", { name: "Sign out" }));
    expect(screen.getByText("Signing out…")).toBeVisible();
    expect(fetch.mock.calls.map(([url]) => url)).not.toContain("/api/auth/logout/");

    await act(() => rotation.resolve(reply({ access: "old-session-replacement" })));
    expect(await screen.findByRole("heading", { name: "Operator sign-in" })).toBeVisible();
    expect(fetch.mock.calls.at(-1)?.[0]).toBe("/api/auth/logout/");
    expect(fetch.mock.calls.filter(([url]) => url === "/api/operator/access-context/")).toHaveLength(1);
  });
});

describe("Navigation between the storefront and management", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.history.replaceState({}, "", "/");
  });

  it("offers an Owner explicit navigation in both directions using the existing session", async () => {
    const refresh = vi.fn<() => Response>()
      .mockImplementationOnce(() => reply({}, 401))
      .mockImplementation(() => reply({ access: "restored" }));
    const fetch = mockSession({ refresh });
    const user = userEvent.setup();
    const storefront = render(<App />);
    await user.click(await screen.findByRole("button", { name: "Sign in | Register" }));
    await user.type(screen.getByLabelText("Username or Email"), "alice");
    await user.type(screen.getByLabelText("Password"), "example-password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await user.click(await screen.findByRole("button", { name: "alice" }));

    const manage = await screen.findByRole("link", { name: "Manage business" });
    expect(manage).toHaveAttribute("href", "/manage");
    expect(window.location.pathname).toBe("/");
    expect(within(screen.getByRole("group", { name: "Account actions" }))
      .getByRole("button", { name: "Sign out" })).toBeVisible();

    // jsdom does not follow document links. Load their destinations as a browser would.
    storefront.unmount();
    window.history.replaceState({}, "", manage.getAttribute("href"));
    const management = render(<App />);
    expect(await screen.findByRole("heading", { name: "Harbor" })).toBeVisible();
    expect(screen.queryByRole("heading", { name: "Operator sign-in" })).not.toBeInTheDocument();
    expect(fetch.mock.calls.filter(([url]) => url === "/api/operator/access-context/")).toHaveLength(2);

    const viewSite = screen.getByRole("link", { name: "View site" });
    expect(viewSite).toHaveAttribute("href", "/");
    management.unmount();
    window.history.replaceState({}, "", viewSite.getAttribute("href"));
    render(<App />);
    expect(await screen.findByRole("button", { name: "alice" })).toBeVisible();
    expect(fetch.mock.calls.filter(([url]) => url === "/api/auth/token/")).toHaveLength(1);
    expect(fetch.mock.calls.map(([url]) => url)).not.toContain("/api/auth/logout/");
  });

  it.each([403, 503])("keeps the link hidden while checking and after an access-context %s", async (status) => {
    const pending = deferredResponse();
    const fetch = mockSession({ access: () => pending.promise });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "alice" }));
    await waitFor(() => expect(fetch.mock.calls.map(([url]) => url)).toContain("/api/operator/access-context/"));
    expect(screen.queryByRole("link", { name: "Manage business" })).not.toBeInTheDocument();
    await act(() => pending.resolve(reply({}, status)));
    expect(screen.queryByRole("link", { name: "Manage business" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out" })).toBeVisible();
  });

  it("keeps the account signed in when a background access check cannot refresh temporarily", async () => {
    const refresh = vi.fn<() => Response>()
      .mockImplementationOnce(() => reply({ access: "restored" }))
      .mockImplementationOnce(() => reply({}, 503));
    mockSession({ refresh, access: () => reply({}, 401) });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "alice" }));
    await waitFor(() => expect(refresh).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole("link", { name: "Manage business" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out" })).toBeVisible();
  });

  it("discards an old eligibility response after sign-out and a new sign-in", async () => {
    const old = deferredResponse();
    const access = vi.fn<() => Response | Promise<Response>>()
      .mockImplementationOnce(() => old.promise)
      .mockImplementation(() => reply({}, 403));
    const fetch = mockSession({ access });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "alice" }));
    const oldSignal = fetch.mock.calls.find(([url]) => url === "/api/operator/access-context/")?.[1]?.signal;

    await user.click(screen.getByRole("button", { name: "Sign out" }));
    expect(oldSignal?.aborted).toBe(true);
    await user.click(await screen.findByRole("button", { name: "Sign in | Register" }));
    await user.type(screen.getByLabelText("Username or Email"), "alice");
    await user.type(screen.getByLabelText("Password"), "example-password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await user.click(await screen.findByRole("button", { name: "alice" }));
    await waitFor(() => expect(access).toHaveBeenCalledTimes(2));
    await act(() => old.resolve(reply({ organizations: [harbor] })));
    expect(screen.queryByRole("link", { name: "Manage business" })).not.toBeInTheDocument();
  });
});

it.each([false, true])("changes CIAM to %s and follows View site with the operator session intact", async (nextEnabled) => {
  vi.restoreAllMocks();
  window.history.replaceState({}, "", "/manage/");
  let enabled = !nextEnabled;
  const reauth = vi.fn(() => reply({ proof: "ciam-proof", expires_in: 300 }));
  const transition = vi.fn((init?: RequestInit) => {
    const body = JSON.parse(String(init?.body));
    enabled = body.transition === "enable";
    return reply({
      organization_id: 10, capability: "ciam", ...body,
      resulting_state: { configured: true, is_enabled: enabled },
    });
  });
  const fetch = mockSession({
    signedIn: false,
    access: () => reply({ organizations: [{
      ...harbor, permissions: [...harbor.permissions, "organization.capabilities.manage"],
    }] }),
    customerIdentity: () => enabled,
    ciamDetail: () => reply({
      organization_id: 10, key: "ciam", state: { configured: true, is_enabled: enabled },
      actions: [{
        transition: enabled ? "disable" : "enable", label: enabled ? "Disable CIAM" : "Enable CIAM",
        consequence: "Changes customer account availability.",
      }],
    }),
    reauth, ciamTransition: transition,
    refresh: vi.fn()
      .mockImplementationOnce(() => reply({}, 401))
      .mockImplementation(() => reply({ access: "restored" })),
  });
  const management = render(<App />);
  const user = await submitLogin();

  await user.click(await screen.findByRole("button", { name: nextEnabled ? "Enable CIAM" : "Disable CIAM" }));
  const dialog = screen.getByRole("dialog", { name: "Confirm your password" });
  await user.type(within(dialog).getByLabelText("Current password"), "example-password");
  await user.click(within(dialog).getByRole("button", { name: "Confirm and continue" }));
  expect(await screen.findByText(nextEnabled ? "Customer accounts: Enabled" : "Customer accounts: Disabled")).toBeVisible();
  expect(screen.getByRole("button", { name: nextEnabled ? "Disable CIAM" : "Enable CIAM" })).toBeVisible();
  expect(reauth).toHaveBeenCalledWith(expect.objectContaining({
    body: JSON.stringify({ organization_id: 10, purpose: "ciam.configuration", password: "example-password" }),
  }));
  expect(transition).toHaveBeenCalledWith(expect.objectContaining({
    headers: expect.objectContaining({ "X-Recent-Authentication": "ciam-proof" }),
  }));

  const destination = screen.getByRole("link", { name: "View site" }).getAttribute("href");
  expect(destination).toBe("/");
  management.unmount();
  window.history.replaceState({}, "", destination);
  const storefront = render(<App />);
  await screen.findByText("Authentication and catalog development surface");
  expect(screen.queryByRole("button", { name: "Sign in | Register" })).not.toBeInTheDocument();
  if (nextEnabled) {
    expect(await screen.findByRole("button", { name: "alice" })).toBeVisible();
  } else {
    expect(screen.queryByRole("button", { name: "alice" })).not.toBeInTheDocument();
  }

  storefront.unmount();
  window.history.replaceState({}, "", "/manage/");
  render(<App />);
  expect(await screen.findByText("Signed in as alice")).toBeVisible();
  expect(fetch.mock.calls.filter(([path]) => path === managementSignIn)).toHaveLength(1);
});

const harborContacts: OperatorOrganization = {
  ...harbor,
  areas: ["organization", "capabilities", "contacts"],
  permissions: [...harbor.permissions, "contacts.view", "contacts.edit", "contacts.delete"],
};
const orchardContacts: OperatorOrganization = {
  ...orchard,
  areas: ["organization", "contacts"],
  permissions: [...orchard.permissions, "contacts.view", "contacts.edit"],
};
const harborList = "/api/operator/organizations/10/contacts/";
const orchardList = "/api/operator/organizations/11/contacts/";
const ada = {
  id: "3f592db6-c3ad-4146-a55b-55f096a0fd19",
  first_name: "Ada", last_name: "Lovelace", company_name: "Analytical Engines", display_name: "Ada Lovelace",
  preferred_contact_method: "email", notes: "First line\nSecond line",
  phone_numbers: [{ label: "mobile", value: "+1 234 567 8900" }],
  email_addresses: [{ label: "work", value: "ada@example.com" }],
  postal_addresses: [{ label: "home", line1: "First Street", line2: "", locality: "", region: "", postal_code: "", country: "UK" }],
};
const contactRow = {
  id: ada.id, first_name: ada.first_name, last_name: ada.last_name,
  company_name: ada.company_name, display_name: ada.display_name,
};
const contactsPage = (results = [contactRow], page = 1, has_more = false) => reply({ results, page, has_more });

describe("Contacts in Management", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.history.replaceState({}, "", "/manage");
  });

  it("opens Contacts after sign-in with both optional capabilities disabled and orders available areas", async () => {
    const fetch = mockSession({
      signedIn: false,
      customerIdentity: () => false,
      access: () => reply({ organizations: [harborContacts] }),
      contacts: () => contactsPage(),
    });
    render(<App />);
    const user = await submitLogin();
    expect(await screen.findByRole("button", { name: /Ada Lovelace/ })).toBeVisible();
    const tabs = within(screen.getByRole("navigation", { name: "Management areas" })).getAllByRole("button");
    expect(tabs.map((tab) => tab.textContent)).toEqual(["Contacts", "Capabilities", "Organization"]);
    expect(tabs[0]).toHaveAttribute("aria-current", "page");
    await user.click(tabs[1]);
    expect(await screen.findByText("Customer accounts: Disabled")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Invoicing" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Contacts" }));
    expect(await screen.findByRole("searchbox", { name: "Search contacts" })).toBeVisible();
    expect(fetch.mock.calls.some(([path]) => String(path).startsWith("/api/catalog/"))).toBe(false);
  });

  it("opens Contacts first and makes Invoicing the second destination when granted", async () => {
    mockSession({
      customerIdentity: () => false,
      contacts: () => contactsPage(),
      access: () => reply({ organizations: [{
        ...harborContacts,
        areas: [...harborContacts.areas, "invoicing"],
        permissions: [...harborContacts.permissions, "invoices.view", "invoices.edit"],
      }] }),
    });
    const user = userEvent.setup();
    render(<App />);
    expect(await screen.findByRole("button", { name: /Ada Lovelace/ })).toBeVisible();
    const tabs = within(screen.getByRole("navigation", { name: "Management areas" })).getAllByRole("button");
    expect(tabs.map((tab) => tab.textContent)).toEqual(["Contacts", "Invoicing", "Capabilities", "Organization"]);
    expect(tabs[0]).toHaveAttribute("aria-current", "page");
    await user.click(tabs[1]);
    expect(await screen.findByText("No invoices yet.")).toBeVisible();
    expect(screen.getByRole("button", { name: "New draft" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Invoicing settings" })).toBeNull();
  });

  it("keeps search in the request body and restores search and page after opening detail", async () => {
    const contacts = vi.fn((path: string, init?: RequestInit) => {
      if (path === harborList + "search/") {
        const { query, page } = JSON.parse(String(init?.body));
        return contactsPage(query === "unknown" ? [] : [contactRow], page, page === 1);
      }
      return path.includes(ada.id) ? reply(ada) : contactsPage();
    });
    mockSession({ access: () => reply({ organizations: [harborContacts] }), contacts });
    const user = userEvent.setup();
    render(<App />);
    const search = await screen.findByRole("searchbox", { name: "Search contacts" });
    await user.type(search, "unknown");
    expect(await screen.findByText("No matching contacts.")).toBeVisible();
    await user.clear(search);
    await user.type(search, "ada@example.com");
    await user.click(await screen.findByRole("button", { name: "Next page" }));
    await user.click(await screen.findByRole("button", { name: /Ada Lovelace/ }));
    expect(await screen.findByText("ada@example.com")).toBeVisible();
    expect(screen.getByText("First line Second line")).toBeVisible();
    expect(screen.getByText("First Street UK")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Back to contacts" }));
    expect(screen.getByRole("searchbox")).toHaveValue("ada@example.com");
    expect(await screen.findByText("Page 2")).toBeVisible();
    expect(contacts).toHaveBeenLastCalledWith(harborList + "search/", expect.objectContaining({
      method: "POST", cache: "no-store", body: JSON.stringify({ query: "ada@example.com", page: 2 }),
    }));
    expect(window.location.href).not.toContain("ada");
  });

  it("lets Staff create and edit, maps repeatable-field errors and retains the draft", async () => {
    let firstSave = true;
    let currentContact = { ...ada };
    const contacts = vi.fn((_path: string, init?: RequestInit) => {
      if (init?.method === "POST" && firstSave) {
        firstSave = false;
        return reply({ code: "invalid_request", errors: { phone_numbers: [{ value: ["Enter a valid phone."] }] } }, 400);
      }
      if (init?.method === "POST" || init?.method === "PATCH") {
        const draft = JSON.parse(String(init.body));
        currentContact = { ...currentContact, ...draft, display_name: draft.first_name || currentContact.display_name };
        return reply(currentContact, init.method === "POST" ? 201 : 200);
      }
      return contactsPage([]);
    });
    mockSession({ access: () => reply({ organizations: [orchardContacts] }), contacts });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Add contact" }));
    await user.type(screen.getByLabelText("First name"), "Ada");
    await user.click(screen.getByRole("button", { name: "Add phone" }));
    const phone = within(screen.getByRole("group", { name: "Phone 1" })).getByLabelText("Phone");
    await user.type(phone, "12");
    await user.click(screen.getByRole("button", { name: "Save contact" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Check the contact fields");
    expect(phone).toHaveAccessibleDescription("Enter a valid phone.");
    expect(phone).toHaveValue("12");
    await user.type(phone, "3");
    await user.click(screen.getByRole("button", { name: "Save contact" }));
    expect(await screen.findByText("Contact saved.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("button", { name: "Remove phone 1" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByText("123")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Edit" }));
    await user.type(screen.getByLabelText("Notes"), "Updated note");
    await user.click(screen.getByRole("button", { name: "Save contact" }));
    expect(await screen.findByText("Updated note")).toBeVisible();
    expect(contacts).toHaveBeenLastCalledWith(orchardList + ada.id + "/", expect.objectContaining({ method: "PATCH", body: JSON.stringify({ notes: "Updated note" }) }));
  });

  it.each([204, 404])("confirms deletion, retries recoverable failures, and refreshes the list after HTTP %s", async (status) => {
    const deleting = deferredResponse();
    let deletes = 0;
    let removed = false;
    const contacts = vi.fn((path: string, init?: RequestInit) => {
      if (init?.method === "DELETE") {
        deletes += 1;
        if (deletes === 1) return deleting.promise;
        removed = true;
        return status === 204 ? new Response(null, { status }) : reply({ code: "contact_not_found" }, status);
      }
      return path.includes(ada.id) ? reply(ada) : contactsPage(removed ? [] : [contactRow]);
    });
    mockSession({ access: () => reply({ organizations: [harborContacts] }), contacts });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: /Ada Lovelace/ }));
    await user.click(await screen.findByRole("button", { name: "Delete" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(deletes).toBe(0);
    await user.click(screen.getByRole("button", { name: "Delete" }));
    const confirm = screen.getByRole("button", { name: "Confirm delete" });
    await user.dblClick(confirm);
    expect(confirm).toBeDisabled();
    expect(deletes).toBe(1);
    await act(() => deleting.resolve(reply({}, 503)));
    expect(await screen.findByRole("alert")).toHaveTextContent("Contact could not be deleted");
    expect(screen.getByText("ada@example.com")).toBeVisible();
    await user.click(confirm);
    expect(await screen.findByText(status === 204 ? "Contact deleted." : "This contact is unavailable.")).toBeVisible();
    expect(await screen.findByText("No contacts yet.")).toBeVisible();
    expect(screen.queryByText("ada@example.com")).toBeNull();
  });

  it("ignores superseded search and Organization responses and clears scoped state", async () => {
    const stale = deferredResponse();
    const oldOrg = deferredResponse();
    const contacts = vi.fn((path: string, init?: RequestInit) => {
      if (path === harborList + "search/") {
        const { query } = JSON.parse(String(init?.body));
        if (query === "prior") return stale.promise;
        if (query === "old org") return oldOrg.promise;
      }
      return contactsPage([]);
    });
    mockSession({ access: () => reply({ organizations: [harborContacts, orchardContacts] }), contacts });
    const user = userEvent.setup();
    render(<App />);
    const chooser = await screen.findByLabelText("Organization to manage");
    await user.selectOptions(chooser, "10");
    const search = await screen.findByRole("searchbox");
    await user.type(search, "prior");
    await waitFor(() => expect(contacts).toHaveBeenLastCalledWith(harborList + "search/", expect.anything()));
    const priorSignal = contacts.mock.calls.at(-1)?.[1]?.signal;
    await user.clear(search);
    await user.type(search, "latest");
    expect(await screen.findByText("No matching contacts.")).toBeVisible();
    await act(() => stale.resolve(contactsPage()));
    expect(priorSignal?.aborted).toBe(true);
    expect(screen.queryByText(ada.display_name)).toBeNull();
    await user.clear(search);
    await user.type(search, "old org");
    await waitFor(() => expect(contacts.mock.calls.at(-1)?.[1]?.body).toContain("old org"));
    const oldSignal = contacts.mock.calls.at(-1)?.[1]?.signal;
    await user.selectOptions(screen.getByLabelText("Organization to manage"), "11");
    expect(await screen.findByText("No contacts yet.")).toBeVisible();
    await act(() => oldOrg.resolve(contactsPage()));
    expect(oldSignal?.aborted).toBe(true);
    expect(screen.getByRole("searchbox")).toHaveValue("");
    expect(screen.queryByText(ada.display_name)).toBeNull();
  });

  it.each(["contacts.edit", "contacts.view"])("clears the draft and rechecks context after losing %s", async (grant) => {
    let revoked = false;
    mockSession({
      access: () => reply({ organizations: [revoked ? {
        ...harborContacts,
        permissions: harborContacts.permissions.filter((permission) => permission !== grant),
      } : harborContacts] }),
      contacts: (_path, init) => {
        if (init?.method === "POST") {
          revoked = true;
          return reply({ code: "operator_not_authorized" }, 403);
        }
        return contactsPage([]);
      },
    });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Add contact" }));
    await user.type(screen.getByLabelText("Company name"), "Private draft");
    await user.click(screen.getByRole("button", { name: "Save contact" }));
    expect(await screen.findByRole("heading", { name: grant === "contacts.view" ? "Capabilities" : "Contacts" })).toBeVisible();
    expect(screen.queryByDisplayValue("Private draft")).toBeNull();
    expect(screen.queryByRole("button", { name: "Add contact" })).toBeNull();
  });

  it("clears contact data after a terminal 401 and returns to Management sign-in", async () => {
    const refresh = vi.fn().mockReturnValueOnce(reply({ access: "restored" })).mockReturnValue(reply({}, 401));
    mockSession({
      refresh,
      access: () => reply({ organizations: [harborContacts] }),
      contacts: (path) => path.includes(ada.id) ? reply({}, 401) : contactsPage(),
    });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: /Ada Lovelace/ }));
    expect(await screen.findByRole("heading", { name: "Operator sign-in" })).toBeVisible();
    expect(screen.queryByRole("searchbox")).toBeNull();
    expect(screen.queryByText(ada.display_name)).toBeNull();
  });
});

it("recovers from list and detail read failures and returns to the list when a contact disappears", async () => {
  window.history.replaceState({}, "", "/manage");
  let listAttempts = 0;
  let detailAttempts = 0;
  mockSession({
    access: () => reply({ organizations: [harborContacts] }),
    contacts: (path) => {
      if (!path.includes(ada.id)) {
        listAttempts += 1;
        if (listAttempts === 1) return reply({}, 503);
        return contactsPage(listAttempts === 2 ? [contactRow] : []);
      }
      detailAttempts += 1;
      return detailAttempts === 1 ? reply({}, 503) : reply({ code: "contact_not_found" }, 404);
    },
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Try again" }));
  await user.click(await screen.findByRole("button", { name: /Ada Lovelace/ }));
  await user.click(await screen.findByRole("button", { name: "Try again" }));
  expect(await screen.findByText("This contact is unavailable.")).toBeVisible();
  expect(await screen.findByText("No contacts yet.")).toBeVisible();
});

const productRoot = "/api/operator/organizations/10/products/";
const widget = {
  portable_id: "00000000-0000-4000-8000-000000000001",
  name: "Garden Widget", sku: "WIDGET-1", product_type: "physical" as const,
  price: "12.50", stock_quantity: 0, is_active: false, description: "Two lines\nof detail",
  created_at: "2026-12-31T00:00:00Z", updated_at: "2026-12-31T00:00:00Z",
};
const productDetail = `${productRoot}${widget.portable_id}/`;
const withProducts: OperatorOrganization = {
  ...harbor, areas: ["invoicing", "products", ...harbor.areas],
  permissions: [...harbor.permissions, "invoices.view", "product_commerce.products.view", "product_commerce.products.edit"],
};

describe("Management Products", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.history.replaceState({}, "", "/manage");
  });

  it("navigates in area order, searches and pages, and opens service records without edit controls for staff", async () => {
    const service = { ...widget, name: "Garden Service", sku: "SERVICE", product_type: "service" };
    const product = vi.fn((url: string, init?: RequestInit) => {
      if (url === productDetail) return reply(service);
      const search = url.endsWith("search/") ? JSON.parse(String(init?.body)) : null;
      return reply({
        results: !search ? [widget] : search.query === "missing" ? [] : [search.page === 1 ? widget : service],
        page: search?.page ?? 1,
        has_more: Boolean(search && search.query !== "missing" && search.page === 1),
      });
    });
    mockSession({
      access: () => reply({ organizations: [{
        ...withProducts, role: "staff",
        permissions: withProducts.permissions.filter((permission) => !permission.endsWith(".edit")),
      }] }),
      products: product,
    });
    render(<App />);
    const user = userEvent.setup();
    const nav = await screen.findByRole("navigation", { name: "Management areas" });
    expect(within(nav).getAllByRole("button").map((button) => button.textContent)).toEqual(
      ["Invoicing", "Products", "Capabilities", "Organization"],
    );
    await user.click(within(nav).getByRole("button", { name: "Products" }));
    await screen.findByRole("button", { name: widget.name });
    expect(screen.getByRole("heading", { name: "Products" })).toHaveFocus();
    expect(screen.getByText("$12.50")).toBeVisible();
    expect(screen.getByText("Inactive")).toBeVisible();
    expect(screen.queryByRole("button", { name: "New product" })).toBeNull();
    const search = screen.getByRole("searchbox", { name: "Search products" });
    await user.type(search, "wIdGeT");
    await user.click(await screen.findByRole("button", { name: "Next page" }));
    await user.click(await screen.findByRole("button", { name: service.name }));
    expect(await screen.findByRole("heading", { name: service.name })).toHaveFocus();
    expect(screen.getByText("Service", { exact: true })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
    expect(product.mock.calls.filter(([url]) => url.endsWith("search/")).map(([, init]) => JSON.parse(String(init?.body))))
      .toEqual([{ query: "wIdGeT", page: 1 }, { query: "wIdGeT", page: 2 }]);
    await user.click(screen.getByRole("button", { name: "Back to products" }));
    await user.clear(screen.getByRole("searchbox"));
    await user.type(screen.getByRole("searchbox"), "missing");
    expect(await screen.findByText("No matching products.")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Clear search" }));
    expect(await screen.findByRole("button", { name: widget.name })).toBeVisible();
  });

  it("keeps a draft and focuses validation, announces a save, and patches only changed fields", async () => {
    let saved = widget;
    const pending = deferredResponse();
    const products = vi.fn((url: string, init?: RequestInit) => {
      if (init?.method === "POST") {
        if (products.mock.calls.filter(([, options]) => options?.method === "POST").length === 1) {
          return reply({ code: "invalid_request", errors: { sku: ["SKU is already in use."] } }, 400);
        }
        return pending.promise;
      }
      if (init?.method === "PATCH") {
        saved = { ...saved, ...JSON.parse(String(init.body)) };
        return reply(saved);
      }
      return url === productDetail ? reply(saved) : reply({ results: [saved], page: 1, has_more: false });
    });
    mockSession({ access: () => reply({ organizations: [withProducts] }), products });
    render(<App />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Products" }));
    await user.click(await screen.findByRole("button", { name: "New product" }));
    expect(screen.getByRole("heading", { name: "New product" })).toHaveFocus();
    expect(screen.getByRole("checkbox", { name: "Active" })).toBeChecked();
    expect(screen.getByLabelText("Description")).toHaveValue("");
    const name = screen.getByLabelText("Name");
    const sku = screen.getByLabelText("SKU");
    const price = screen.getByLabelText("Price (USD)");
    const stock = screen.getByLabelText("Stock quantity");
    const save = screen.getByRole("button", { name: "Save product" });
    await user.click(save);
    expect(name).toHaveFocus();
    expect(name).toHaveAttribute("aria-invalid", "true");
    expect(within(screen.getByRole("alert")).getByText(/Enter a name/)).toBeVisible();
    await user.type(name, widget.name);
    await user.type(sku, "ABC");
    await user.type(price, "12.5");
    await user.type(stock, "0");
    await user.click(save);
    expect(await screen.findByText("Check the product fields and try again.")).toBeVisible();
    expect(sku).toHaveFocus();
    expect(sku).toHaveAccessibleDescription(/SKU is already in use/);
    expect(price).toHaveValue("12.50");
    expect(name).toHaveValue(widget.name);
    await user.clear(sku);
    await user.type(sku, widget.sku);
    await user.dblClick(save);
    expect(screen.getByRole("status")).toHaveTextContent("Saving product");
    expect(save).toBeDisabled();
    const posts = products.mock.calls.filter(([, init]) => init?.method === "POST");
    expect(posts).toHaveLength(2);
    expect(JSON.parse(String(posts[1][1]?.body))).toEqual({
      name: widget.name, sku: widget.sku, price: widget.price, product_type: "physical", stock_quantity: 0, description: "", is_active: true,
    });
    saved = { ...widget, description: "", is_active: true };
    await act(async () => pending.resolve(reply(saved, 201)));
    expect(await screen.findByRole("heading", { name: widget.name })).toHaveFocus();
    expect(screen.getByRole("status")).toHaveTextContent("Product saved.");
    await user.click(screen.getByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("checkbox", { name: "Active" }));
    await user.click(screen.getByRole("button", { name: "Save product" }));
    expect(await screen.findByText("Inactive")).toBeVisible();
    const patch = products.mock.calls.find(([, init]) => init?.method === "PATCH");
    expect(patch?.[0]).toBe(productDetail);
    expect(JSON.parse(String(patch?.[1]?.body))).toEqual({ is_active: false });
    await user.click(screen.getByRole("button", { name: "Edit" }));
    await user.type(screen.getByLabelText("Description"), "Cancelled");
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByText("Cancelled")).toBeNull();
    expect(screen.getByRole("heading", { name: widget.name })).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Back to products" }));
    expect(await screen.findByText("Inactive")).toBeVisible();
    expect(products.mock.calls.filter(([url]) => url === `${productRoot}?page=1`)).toHaveLength(2);
  });

  it("drops old results and drafts on organization change and falls back when access is revoked", async () => {
    const old = deferredResponse();
    let lost = false;
    let oldSignal: AbortSignal | null | undefined;
    const fresh: OperatorOrganization = {
      ...orchard, areas: ["products", "organization"], permissions: [...orchard.permissions, "product_commerce.products.view"],
    };
    const access = vi.fn(() => reply({ organizations: [
      withProducts, lost ? orchard : fresh,
    ] }));
    mockSession({
      access,
      products: (url, init) => {
        if (url.startsWith(productRoot)) {
          if (url.endsWith("search/")) {
            oldSignal = init?.signal;
            return old.promise;
          }
          return reply({ results: [widget], page: 1, has_more: false });
        }
        if (lost) return reply({ code: "operator_not_authorized" }, 403);
        return reply({ results: [{ ...widget, name: "Orchard Widget" }], page: 1, has_more: false });
      },
    });
    render(<App />);
    const user = userEvent.setup();
    await screen.findByRole("combobox", { name: "Organization to manage" });
    const select = () => screen.getByRole("combobox", { name: "Organization to manage" });
    await user.selectOptions(select(), "10");
    await user.click(await screen.findByRole("button", { name: "Products" }));
    await user.type(await screen.findByRole("searchbox"), "garden");
    await waitFor(() => expect(oldSignal).toBeDefined());
    await user.selectOptions(select(), "11");
    expect(await screen.findByRole("button", { name: "Orchard Widget" })).toBeVisible();
    expect(oldSignal?.aborted).toBe(true);
    await act(async () => old.resolve(reply({ results: [widget], page: 1, has_more: false })));
    expect(screen.queryByRole("button", { name: widget.name })).toBeNull();
    expect(screen.getByRole("searchbox")).toHaveValue("");

    await user.selectOptions(select(), "10");
    await user.click(await screen.findByRole("button", { name: "Products" }));
    await user.click(await screen.findByRole("button", { name: "New product" }));
    await user.type(screen.getByLabelText("Name"), "Unsaved Harbor product");
    await user.selectOptions(select(), "11");
    expect(await screen.findByRole("button", { name: "Orchard Widget" })).toBeVisible();
    expect(screen.queryByDisplayValue("Unsaved Harbor product")).toBeNull();
    expect(screen.queryByRole("button", { name: "New product" })).toBeNull();

    lost = true;
    await user.type(screen.getByRole("searchbox"), "access check");
    expect(await screen.findByRole("heading", { name: "Organization", level: 3 })).toBeVisible();
    expect(access).toHaveBeenCalledTimes(8);
    expect(screen.queryByRole("button", { name: "Products" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Orchard Widget" })).toBeNull();
  });

  it("returns to the list after a missing detail and retries a failed list request", async () => {
    let attempt = 0;
    mockSession({
      access: () => reply({ organizations: [withProducts] }),
      products: (url) => url === productDetail
        ? reply({ code: "product_not_found" }, 404)
        : ++attempt === 1 ? reply({}, 500) : reply({ results: [widget], page: 1, has_more: false }),
    });
    render(<App />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Products" }));
    expect(await screen.findByText("Products could not be loaded.")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await user.click(await screen.findByRole("button", { name: widget.name }));
    expect(await screen.findByText("This product is unavailable.")).toBeVisible();
    expect(screen.getByRole("heading", { name: "Products" })).toHaveFocus();
  });
});

it("edits catalog types and requires confirmation before clearing stored stock", async () => {
  window.history.replaceState({}, "", "/manage");
  let saved: { product_type: string; stock_quantity: number; name: string } & Omit<
    typeof widget, "product_type" | "stock_quantity" | "name"
  > = { ...widget, stock_quantity: 7 };
  const products = vi.fn((url: string, init?: RequestInit) => {
    if (init?.method === "PATCH") {
      saved = { ...saved, ...JSON.parse(String(init.body)) };
      return reply(saved);
    }
    return url === productDetail ? reply(saved) : reply({ results: [saved], page: 1, has_more: false });
  });
  mockSession({ access: () => reply({ organizations: [withProducts] }), products });
  render(<App />);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Products" }));
  await user.click(await screen.findByRole("button", { name: widget.name }));
  await user.click(await screen.findByRole("button", { name: "Edit" }));
  expect(screen.getByLabelText("Product type")).toHaveValue("physical");
  expect(screen.getByLabelText("Stock quantity")).toHaveValue("7");
  await user.selectOptions(screen.getByLabelText("Product type"), "digital");
  expect(screen.queryByLabelText("Stock quantity")).toBeNull();
  const clear = screen.getByRole("checkbox", { name: "Clear stored stock on save" });
  const save = screen.getByRole("button", { name: "Save product" });
  await user.click(save);
  expect(clear).toHaveFocus();
  expect(clear).toHaveAttribute("aria-invalid", "true");
  expect(products.mock.calls.some(([, options]) => options?.method === "PATCH")).toBe(false);
  await user.click(clear);
  await user.click(save);
  expect(await screen.findByText("Not applicable")).toBeVisible();
  expect(screen.getByText("Digital", { exact: true })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Edit" }));
  await user.selectOptions(screen.getByLabelText("Product type"), "service");
  expect(screen.queryByLabelText("Stock quantity")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Save product" }));
  expect(await screen.findByText("Service", { exact: true })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Edit" }));
  await user.selectOptions(screen.getByLabelText("Product type"), "physical");
  const stock = screen.getByLabelText("Stock quantity");
  expect(stock).toHaveValue("");
  await user.click(screen.getByRole("button", { name: "Save product" }));
  expect(stock).toHaveFocus();
  await user.type(stock, "0");
  await user.click(screen.getByRole("button", { name: "Save product" }));
  expect(await screen.findByText("Physical", { exact: true })).toBeVisible();
  expect(products.mock.calls.filter(([, options]) => options?.method === "PATCH").map(([, options]) =>
    JSON.parse(String(options?.body)))).toEqual([
    { product_type: "digital", stock_quantity: 0 },
    { product_type: "service" },
    { product_type: "physical", stock_quantity: 0 },
  ]);
});
