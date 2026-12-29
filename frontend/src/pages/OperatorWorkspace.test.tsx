import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import App from "../App";
import type { OperatorOrganization } from "../types/operator";

const identity = {
  id: 17, username: "alice", first_name: "Alice", last_name: "",
  phone: "", email: "alice@example.com", email_verified: true, email_verified_at: null,
};

const customerIdentityPath = "/api/installation/customer-identity/";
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
}: {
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
} = {}) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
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
      case "/api/operator/organizations/10/capabilities/": return reply({
        organization_id: 10,
        capabilities: [{
          key: "product_commerce", name: "Product Commerce", installed: true,
          state: { configured: false, is_enabled: false, is_publicly_shown: false },
          is_configured_storefront: false, actions: [],
        }],
      });
      case "/api/installation/description/": return reply({ sections: [] });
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

  it("signs in an Owner without rendering public authentication or fetching products", async () => {
    const fetch = mockSession({ signedIn: false });
    render(<App />);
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
