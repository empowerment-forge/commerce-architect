import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import App from "../App";
import type { OperatorOrganization } from "../types/operator";

const identity = {
  id: 17, username: "alice", first_name: "Alice", last_name: "",
  phone: "", email: "alice@example.com", email_verified: true, email_verified_at: null,
};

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
}: {
  signedIn?: boolean;
  access?: () => Response | Promise<Response>;
  refresh?: () => Response | Promise<Response>;
  login?: () => Response;
  logout?: () => Response;
} = {}) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    switch (String(input)) {
      case "/api/auth/refresh/":
        return refresh ? refresh() : signedIn ? reply({ access: "restored" }) : reply({}, 401);
      case "/api/auth/me/": return reply(identity);
      case "/api/auth/token/": return login();
      case "/api/auth/logout/": return logout();
      case "/api/operator/access-context/": return access();
      case "/api/products/": return reply([]);
      default: throw new Error("Unexpected request: " + String(input));
    }
  });
}

async function submitLogin() {
  const user = userEvent.setup();
  await screen.findByRole("heading", { name: "Operator sign-in" });
  await user.type(screen.getByLabelText("Username or Email"), "alice@example.com");
  await user.type(screen.getByLabelText("Password"), "example-password");
  await user.click(screen.getByRole("button", { name: "Login" }));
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
    expect(screen.getByRole("heading", { name: "Commerce Architect Management" })).toBeVisible();
    expect(screen.getByText("Signed in as alice")).toBeVisible();
    expect(screen.getByText("Organization role: Owner")).toBeVisible();
    expect(screen.getByRole("heading", { name: "Harbor" })).toBeVisible();
    expect(screen.queryByRole("button", { name: /login \| register/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Team|Products|Orders|Customers/ })).not.toBeInTheDocument();
    expect(fetch.mock.calls.map(([url]) => url)).toEqual([
      "/api/auth/refresh/", "/api/auth/token/", "/api/auth/me/", "/api/operator/access-context/",
    ]);
    expect(fetch.mock.calls.at(-1)?.[1]?.headers).toEqual({ Authorization: "Bearer signed-in" });

    await user.click(screen.getByRole("button", { name: "Organization" }));
    expect(await screen.findByText("Organization ID")).toBeVisible();
    expect(screen.getByText("Your membership")).toBeVisible();
    expect(window.location.pathname).toBe("/manage");

    await user.click(screen.getByRole("button", { name: "Personal account" }));
    expect(screen.getByRole("button", { name: "Update account" })).toBeVisible();
  });

  it("keeps invalid credentials in the existing sign-in flow", async () => {
    const fetch = mockSession({
      signedIn: false,
      login: () => reply({ detail: "No active account found" }, 401),
    });
    render(<App />);
    await submitLogin();

    expect(await screen.findByRole("alert")).toHaveTextContent("No active account found");
    expect(fetch.mock.calls.map(([url]) => url)).not.toContain("/api/operator/access-context/");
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

  it("denies an authenticated ordinary User while preserving account identity and sign-out", async () => {
    mockSession({ access: () => reply({ code: "operator_not_authorized" }, 403) });
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("You do not have access");
    expect(screen.getByText("Signed in as alice")).toBeVisible();
    expect(screen.getByRole("button", { name: "Sign out" })).toBeVisible();
    expect(screen.queryByRole("navigation", { name: "Management areas" })).not.toBeInTheDocument();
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

  it("removes a newly unauthorized area and ignores an access response after sign-out", async () => {
    const late = deferredResponse();
    const access = vi.fn<() => Response | Promise<Response>>()
      .mockImplementationOnce(() => reply({ organizations: [harbor] }))
      .mockImplementationOnce(() => reply({
        organizations: [{ ...orchard, id: harbor.id, name: harbor.name }],
      }))
      .mockImplementationOnce(() => late.promise);
    mockSession({ access });
    const user = userEvent.setup();
    render(<App />);

    await user.click(await screen.findByRole("button", { name: "Capabilities" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("selected management context is unavailable");
    expect(screen.queryByRole("heading", { name: "Harbor" })).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Organization to manage"), "10");
    expect(await screen.findByText("Checking management access…")).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Operator sign-in" })).toBeVisible();
    await act(() => late.resolve(reply({ organizations: [harbor] })));
    expect(screen.queryByRole("heading", { name: "Harbor" })).not.toBeInTheDocument();
  });

  it("retries a transient access check without losing the session", async () => {
    const access = vi.fn<() => Response>()
      .mockImplementationOnce(() => reply({}, 503))
      .mockImplementationOnce(() => reply({ organizations: [harbor] }));
    mockSession({ access });
    const user = userEvent.setup();
    render(<App />);

    expect(await screen.findByRole("alert")).toHaveTextContent("Try again");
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
    await waitFor(() => expect(refresh).toHaveBeenCalledTimes(2));
    expect(fetch.mock.calls.map(([url]) => url)).not.toContain("/api/products/");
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
    expect(screen.getByText("Signed in as alice")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "Harbor" })).toBeVisible();
  });

  it("completes a rotating refresh before signing out without restoring the old workspace", async () => {
    const rotation = deferredResponse();
    const refresh = vi.fn<() => Response | Promise<Response>>()
      .mockImplementationOnce(() => reply({ access: "restored" }))
      .mockImplementationOnce(() => rotation.promise);
    const fetch = mockSession({ refresh, access: () => reply({}, 401) });
    const user = userEvent.setup();
    render(<App />);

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
