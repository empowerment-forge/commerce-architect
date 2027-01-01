import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import App from "../App";
import type { CommerceAction, CommerceCapability, CommerceState, Transition } from "../api/productCommerce";
import type { OperatorOrganization } from "../types/operator";

const absent: CommerceState = { configured: false, is_enabled: false, is_publicly_shown: false };
const disabled: CommerceState = { ...absent, configured: true };
const enabled: CommerceState = { ...disabled, is_enabled: true };
const shown: CommerceState = { ...enabled, is_publicly_shown: true };
const proof = "opaque-test-proof";
const password = "  test password  ";
const blocker = "This organization has no configured public storefront route.";
const identity = {
  id: 17, username: "alice", first_name: "Alice", last_name: "", phone: "",
  email: "alice@example.com", email_verified: true, email_verified_at: null,
};
const harbor: OperatorOrganization = {
  id: 10, name: "Harbor", status: "active", role: "owner", areas: ["organization", "capabilities"],
  permissions: ["organization.view", "organization.capabilities.view", "organization.capabilities.manage"],
};
const orchard: OperatorOrganization = { ...harbor, id: 11, name: "Orchard", role: "administrator" };
const copy = {
  enable: "Records Product Commerce as enabled with public presentation hidden.",
  keepDisabled: "Records Product Commerce as disabled with public presentation hidden. Existing catalog data is retained.",
  show: "Shows the public Products section on the next public entry or refresh.",
  hide: "Hides the public Products section on the next public entry or refresh. Product Commerce stays enabled.",
  disable: "Disables Product Commerce and clears its configured public presentation. Existing catalog data is retained.",
};
const action = (transition: Transition, label: string, consequence: string): CommerceAction =>
  ({ transition, label, consequence, blockers: [] });

function actions(state: CommerceState, storefront: boolean): CommerceAction[] {
  if (!state.is_enabled) {
    const enable = action("enable", "Enable", copy.enable);
    return state.configured ? [enable] : [enable, action("disable", "Keep disabled", copy.keepDisabled)];
  }
  const presentation = state.is_publicly_shown ? action("hide", "Hide", copy.hide) : action("show", "Show", copy.show);
  if (!storefront && presentation.transition === "show") {
    presentation.blockers.push({ code: "storefront_not_configured", detail: blocker });
  }
  return [presentation, action("disable", "Disable", copy.disable)];
}

function reply(body: unknown, status = 200, headers?: HeadersInit) {
  return new Response(JSON.stringify(body), { status, headers });
}

function deferred() {
  let resolve!: (value: Response) => void;
  const promise = new Promise<Response>((done) => { resolve = done; });
  return { resolve, promise };
}

type Write = { transition: Transition; operation_id: string };

function server(initial: CommerceState = absent, advertiseProducts = false) {
  const states = new Map([[10, initial], [11, absent]]);
  let currentIdentity = identity;
  let organizations = [harbor];
  const read = vi.fn((id: number): Response | Promise<Response> => capabilityResponse(id));
  const write = vi.fn<(id: number, body: Write, init?: RequestInit) => Response | Promise<Response>>((id, body) => {
    const next = body.transition === "disable" ? disabled : body.transition === "show" ? shown : enabled;
    states.set(id, next);
    return writeResponse(id, body, next);
  });
  const reauth = vi.fn<(init?: RequestInit) => Response | Promise<Response>>(() => reply({ proof, expires_in: 300 }));
  const refresh = vi.fn(() => reply({ access: "access" }));
  const accessContext = vi.fn(() => reply({ organizations: organizations.map((organization) => {
    if (!advertiseProducts || !states.get(organization.id)?.is_enabled) return organization;
    return {
      ...organization,
      areas: ["products", ...organization.areas],
      permissions: ["product_commerce.products.view", ...organization.permissions],
    };
  }) }));

  function capabilityResponse(id: number, overrides?: Partial<CommerceCapability>) {
    const state = states.get(id)!;
    return reply({
      organization_id: id,
      capabilities: [{
        key: "product_commerce", name: "Product Commerce", installed: true, state,
        is_configured_storefront: id === 10, actions: actions(state, id === 10), ...overrides,
      }],
    });
  }

  function writeResponse(id: number, body: Write, state: CommerceState) {
    return reply({ organization_id: id, capability: "product_commerce", ...body, resulting_state: state });
  }

  const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    if (url === "/api/installation/description/") return reply({ sections: [] });
    if (url === "/api/auth/refresh/") return refresh();
    if (url === "/api/auth/me/") return reply(currentIdentity);
    if (url === "/api/operator/sign-in/") return reply({ access: "signed-in" });
    if (url === "/api/auth/logout/") return reply({});
    if (url === "/api/operator/access-context/") return accessContext();
    if (url === "/api/auth/reauthenticate/") return reauth(init);
    if (url === "/api/products/") return reply([]);
    const ciam = url.match(/^\/api\/operator\/organizations\/(\d+)\/capabilities\/ciam\/$/);
    if (ciam) return reply({
      organization_id: Number(ciam[1]), key: "ciam",
      state: { configured: false, is_enabled: false }, actions: [],
    });
    const match = url.match(/^\/api\/operator\/organizations\/(\d+)\/capabilities\/(product_commerce\/transitions\/)?$/);
    if (!match) throw new Error("Unexpected request");
    const id = Number(match[1]);
    return match[2] ? write(id, JSON.parse(String(init?.body)), init) : read(id);
  });

  return {
    fetch, reauth, refresh, accessContext, read, write, states, capabilityResponse, writeResponse,
    useOrganizations: (...value: OperatorOrganization[]) => { organizations = value; },
    useIdentity: (id: number) => { currentIdentity = { ...identity, id, username: "bob" }; },
  };
}

type User = ReturnType<typeof userEvent.setup>;
const button = (name: string) => screen.getByRole("button", { name });
const passwordField = () => screen.getByLabelText("Current password");
const choose = (user: User, name: string) => user.click(button(name));

async function confirmPassword(user: User, value = password) {
  await screen.findByRole("dialog", { name: "Confirm your password" });
  await user.type(passwordField(), value);
  await choose(user, "Confirm and continue");
}

async function start(initial: CommerceState = absent) {
  const api = server(initial);
  render(<App />);
  await screen.findByText(initial.configured ? "Configured" : "Not configured", { exact: true });
  return { api, user: userEvent.setup() };
}

beforeEach(() => {
  vi.restoreAllMocks();
  window.history.replaceState({}, "", "/manage");
});

it("records first Enable, Show, Hide, Show and Disable using one proof and current GET state", async () => {
  const { api, user } = await start();
  expect(screen.getByText("Disabled", { exact: true })).toBeVisible();
  expect(screen.getByText("Hidden", { exact: true })).toBeVisible();
  expect(screen.getByText(/The public Products section follows the saved presentation on the next public entry or refresh/)).toBeVisible();
  expect(screen.getByText("This organization is the configured public storefront.")).toBeVisible();
  expect(screen.getByText(copy.keepDisabled)).toBeVisible();
  await choose(user, "Enable");
  const dialog = screen.getByRole("dialog", { name: "Confirm your password" });
  expect(within(dialog).getByText("Harbor")).toBeVisible();
  expect(passwordField()).toHaveFocus();
  expect(passwordField()).toHaveAttribute("type", "password");
  expect(passwordField()).toHaveAttribute("autocomplete", "current-password");
  expect(button("Enable")).toBeDisabled();

  await user.type(passwordField(), password);
  await user.pointer({ keys: "[MouseLeft>]", target: button("Hold to show current password") });
  expect(passwordField()).toHaveAttribute("type", "text");
  await user.pointer("[/MouseLeft]");
  expect(passwordField()).toHaveAttribute("type", "password");
  expect(api.reauth).not.toHaveBeenCalled();
  await choose(user, "Confirm and continue");
  expect(await screen.findByText("Product Commerce configuration saved.")).toBeVisible();
  expect(screen.getByText("Enabled", { exact: true })).toBeVisible();
  expect(screen.getByText("Hidden", { exact: true })).toBeVisible();
  expect(JSON.parse(String(api.reauth.mock.calls[0][0]?.body))).toEqual({
    organization_id: 10, purpose: "product_commerce.configuration", password,
  });

  await choose(user, "Show");
  expect(await screen.findByText("Shown", { exact: true })).toBeVisible();
  await choose(user, "Hide");
  expect(await screen.findByText("Hidden", { exact: true })).toBeVisible();
  await choose(user, "Show");
  expect(await screen.findByText("Shown", { exact: true })).toBeVisible();
  await choose(user, "Disable");
  const disable = screen.getByRole("dialog", { name: "Disable Product Commerce?" });
  expect(within(disable).getByText("Harbor")).toBeVisible();
  expect(within(disable).getByText(/Existing products and images are retained/)).toBeVisible();
  expect(button("Cancel")).toHaveFocus();
  await user.keyboard("{Escape}");
  expect(button("Disable")).toHaveFocus();
  expect(api.write).toHaveBeenCalledTimes(4);

  await choose(user, "Disable");
  await choose(user, "Disable Product Commerce");
  expect(await screen.findByText("Disabled", { exact: true })).toBeVisible();
  expect(screen.getByText("Hidden", { exact: true })).toBeVisible();
  expect(api.write.mock.calls.map(([id, body]) => [id, body.transition])).toEqual([
    [10, "enable"], [10, "show"], [10, "hide"], [10, "show"], [10, "disable"],
  ]);
  const ids = api.write.mock.calls.map(([, body]) => body.operation_id);
  expect(new Set(ids).size).toBe(5);
  for (const id of ids) expect(id).toMatch(/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/);
  expect(api.read).toHaveBeenCalledTimes(6);
  expect(api.reauth).toHaveBeenCalledTimes(1);
  expect(api.write.mock.calls.at(-1)?.[2]?.headers).toMatchObject({
    Accept: "application/json", Authorization: "Bearer access", "X-Recent-Authentication": proof,
  });
  expect(window.location.href).not.toContain(proof);
  expect(document.cookie).not.toContain(proof);
  expect(JSON.stringify(localStorage)).not.toContain(proof);
  expect(JSON.stringify(sessionStorage)).not.toContain(proof);
  expect(api.fetch.mock.calls.some(([url]) => url === "/api/products/")).toBe(false);
});

it("records Keep disabled using disable and only offers Enable afterward", async () => {
  const { api, user } = await start();
  await choose(user, "Keep disabled");
  expect(screen.queryByRole("dialog", { name: "Disable Product Commerce?" })).not.toBeInTheDocument();
  await confirmPassword(user);
  expect(await screen.findByText("Configured", { exact: true })).toBeVisible();
  expect(button("Enable")).toBeEnabled();
  expect(screen.queryByRole("button", { name: "Keep disabled" })).not.toBeInTheDocument();
  expect(api.write.mock.calls[0][1].transition).toBe("disable");
});

it("uses server-filtered actions, renders blockers and loads only the selected scope", async () => {
  const api = server();
  api.useOrganizations(harbor, orchard);
  api.states.set(11, enabled);
  api.read.mockImplementation((id) => id === 10 ? api.capabilityResponse(id, { actions: [] }) : api.capabilityResponse(id));
  const user = userEvent.setup();
  render(<App />);
  const chooser = await screen.findByLabelText("Organization to manage");
  expect(api.read).not.toHaveBeenCalled();
  await user.selectOptions(chooser, "10");
  expect(await screen.findByText("No actions are available for this configuration.")).toBeVisible();
  const pending = deferred();
  api.read.mockReturnValueOnce(pending.promise);
  await user.selectOptions(screen.getByLabelText("Organization to manage"), "11");
  expect(await screen.findByText("Loading Product Commerce configuration…")).toBeVisible();
  expect(screen.queryByText("Not configured")).not.toBeInTheDocument();
  await act(() => pending.resolve(api.capabilityResponse(11)));
  expect(button("Show — unavailable")).toBeDisabled();
  expect(screen.getAllByText(blocker)).toHaveLength(2);
  expect(screen.getByText(copy.show)).toBeVisible();
  expect(button("Disable")).toBeEnabled();
  expect(api.write).not.toHaveBeenCalled();
});

it("traps password focus, clears a wrong password, and cancels without a write", async () => {
  const { api, user } = await start();
  api.reauth.mockReturnValueOnce(reply({ code: "invalid_password", detail: "Server detail ignored" }, 400));
  await choose(user, "Enable");
  expect(passwordField()).toHaveFocus();
  await user.tab({ shift: true });
  expect(button("Confirm and continue")).toHaveFocus();
  await user.tab();
  expect(passwordField()).toHaveFocus();
  await confirmPassword(user, "wrong");
  expect(await screen.findByText("Current password is incorrect")).toBeVisible();
  expect(passwordField()).toHaveValue("");
  expect(passwordField()).toHaveFocus();
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(button("Enable")).toHaveFocus();
  expect(api.write).not.toHaveBeenCalled();
});

it("cancels an in-flight password request, clears input on dispatch and prevents duplicate submissions", async () => {
  const { api, user } = await start();
  const pending = deferred();
  api.reauth.mockReturnValueOnce(pending.promise);
  await choose(user, "Enable");
  await user.type(passwordField(), password);
  const form = passwordField().closest("form")!;
  fireEvent.submit(form);
  fireEvent.submit(form);
  expect(passwordField()).toHaveValue("");
  expect(api.reauth).toHaveBeenCalledOnce();
  expect(button("Confirm and continue")).toBeDisabled();
  await choose(user, "Cancel");
  expect(api.reauth.mock.calls[0][0]?.signal?.aborted).toBe(true);
  await act(() => pending.resolve(reply({ proof, expires_in: 300 })));
  expect(api.write).not.toHaveBeenCalled();
  await choose(user, "Enable");
  expect(passwordField()).toHaveValue("");
});

it("allows manual password retry after a transient failure and cancels a definitive malformed request", async () => {
  const { api, user } = await start();
  api.reauth.mockImplementationOnce(() => Promise.reject(new TypeError("Network error")));
  api.reauth.mockReturnValueOnce(reply({ code: "unsupported_purpose", detail: "Unsafe remote detail" }, 400));
  await choose(user, "Enable");
  await confirmPassword(user);
  expect(await screen.findByText("Password confirmation could not be completed. Try again.")).toBeVisible();
  expect(passwordField()).toHaveValue("");
  await confirmPassword(user);
  expect(await screen.findByText(/Password confirmation could not be processed/)).toBeVisible();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(button("Enable")).toBeEnabled();
  expect(api.write).not.toHaveBeenCalled();
  expect(api.read).toHaveBeenCalledTimes(2);
});

it.each([false, true])("applies account cooldown across modal and Organization changes (fallback: %s)", async (fallback) => {
  const api = server();
  api.useOrganizations(harbor, orchard);
  api.reauth.mockReturnValueOnce(reply({}, 429, fallback ? undefined : { "Retry-After": "12" }));
  const user = userEvent.setup();
  render(<App />);
  await user.selectOptions(await screen.findByLabelText("Organization to manage"), "10");
  await user.click(await screen.findByRole("button", { name: "Enable" }));
  await confirmPassword(user);
  expect(await screen.findByText(fallback ? /Try again in a minute/ : /Try again in 12 seconds/)).toBeVisible();
  expect(button("Confirm and continue")).toBeDisabled();
  await choose(user, "Cancel");
  await user.selectOptions(screen.getByLabelText("Organization to manage"), "11");
  await user.click(await screen.findByRole("button", { name: "Enable" }));
  expect(button("Confirm and continue")).toBeDisabled();

  const time = vi.spyOn(Date, "now").mockReturnValue(Date.now() + 61_000);
  await waitFor(() => expect(button("Confirm and continue")).toBeEnabled());
  time.mockRestore();
  expect(api.reauth).toHaveBeenCalledOnce();
  expect(api.write).not.toHaveBeenCalled();
});

it("preserves proof across area navigation and discards it on local expiry", async () => {
  const { api, user } = await start();
  api.reauth.mockReturnValueOnce(reply({ proof, expires_in: 15 }));
  await choose(user, "Enable");
  await confirmPassword(user);
  await screen.findByText("Product Commerce configuration saved.");
  await choose(user, "Organization");
  await screen.findByText("Organization ID");
  await choose(user, "Capabilities");
  await screen.findByRole("button", { name: "Show" });
  await choose(user, "Show");
  await screen.findByText("Shown", { exact: true });
  expect(api.reauth).toHaveBeenCalledOnce();

  const time = vi.spyOn(Date, "now").mockReturnValue(Date.now() + 16_000);
  await choose(user, "Hide");
  expect(screen.getByRole("dialog", { name: "Confirm your password" })).toBeVisible();
  expect(api.write).toHaveBeenCalledTimes(2);
  time.mockRestore();
});

it("bounds proof validity from the start of password submission", async () => {
  const { api, user } = await start();
  const pending = deferred();
  api.reauth.mockReturnValueOnce(pending.promise);
  await choose(user, "Enable");
  await confirmPassword(user);
  const time = vi.spyOn(Date, "now").mockReturnValue(Date.now() + 2_000);
  await act(() => pending.resolve(reply({ proof, expires_in: 1 })));
  expect(await screen.findByText(/Password confirmation expired/)).toBeVisible();
  expect(api.write).not.toHaveBeenCalled();
  time.mockRestore();
});

it("reloads after proof rejection and only recovers the same UUID once", async () => {
  const { api, user } = await start();
  api.write.mockImplementation(() => reply({ code: "recent_authentication_required" }, 403));
  await choose(user, "Enable");
  await confirmPassword(user);
  await waitFor(() => expect(api.read).toHaveBeenCalledTimes(2));
  await screen.findByRole("dialog", { name: "Confirm your password" });
  expect(api.write).toHaveBeenCalledOnce();
  await confirmPassword(user);
  expect(await screen.findByText(/Recent authentication is required/)).toBeVisible();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(api.write).toHaveBeenCalledTimes(2);
  expect(api.write.mock.calls[0][1]).toEqual(api.write.mock.calls[1][1]);
  expect(api.read).toHaveBeenCalledTimes(3);
});

it("requires a fresh selection when permission or state changes during proof recovery", async () => {
  const { api, user } = await start();
  api.write.mockImplementationOnce(() => {
    api.states.set(10, enabled);
    return reply({ code: "recent_authentication_required" }, 403);
  });
  await choose(user, "Enable");
  await confirmPassword(user);
  expect(await screen.findByText(/configuration changed/)).toBeVisible();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(button("Show")).toBeEnabled();
});

it("uses the same UUID and header during shared same-session access refresh", async () => {
  const { api, user } = await start();
  api.refresh.mockReturnValueOnce(reply({ access: "rotated" }));
  api.write.mockReturnValueOnce(reply({ code: "not_authenticated" }, 401));
  await choose(user, "Enable");
  await confirmPassword(user);
  expect(await screen.findByText("Product Commerce configuration saved.")).toBeVisible();
  expect(api.write.mock.calls[0][1]).toEqual(api.write.mock.calls[1][1]);
  expect(api.write.mock.calls.map(([, , init]) => new Headers(init?.headers).get("Authorization")))
    .toEqual(["Bearer access", "Bearer rotated"]);
  expect(api.write.mock.calls.map(([, , init]) => new Headers(init?.headers).get("X-Recent-Authentication")))
    .toEqual([proof, proof]);
});

it("keeps actions inert during dispatch and uses GET after a historical result", async () => {
  const { api, user } = await start();
  const pending = deferred();
  api.write.mockReturnValueOnce(pending.promise);
  await choose(user, "Enable");
  await confirmPassword(user);
  expect(await screen.findByText("Saving Product Commerce configuration…")).toBeVisible();
  expect(button("Enable")).toBeDisabled();
  expect(button("Keep disabled")).toBeDisabled();
  fireEvent.click(button("Enable"));
  expect(api.write).toHaveBeenCalledOnce();
  api.states.set(10, shown);
  const body = api.write.mock.calls[0][1];
  await act(() => pending.resolve(api.writeResponse(10, body, enabled)));
  expect(await screen.findByText("The operation was recorded. The panel shows the latest configuration.")).toBeVisible();
  expect(screen.getByText("Shown", { exact: true })).toBeVisible();
  expect(button("Hide")).toBeEnabled();
});

it("uses GET only to recover from a failed post-save read", async () => {
  const { api, user } = await start();
  api.read.mockReturnValueOnce(reply({}, 503));
  await choose(user, "Enable");
  await confirmPassword(user);
  expect(await screen.findByText("The operation was recorded. Current configuration could not be loaded.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Enable" })).not.toBeInTheDocument();
  await choose(user, "Refresh configuration");
  expect(await screen.findByText("Product Commerce configuration saved.")).toBeVisible();
  expect(api.write).toHaveBeenCalledOnce();
  expect(api.read).toHaveBeenCalledTimes(3);
});

it("recovers an initial read failure before offering actions", async () => {
  const api = server();
  api.read.mockReturnValueOnce(reply({}, 500));
  render(<App />);
  expect(await screen.findByText("Product Commerce configuration could not be loaded.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Enable" })).not.toBeInTheDocument();
  await choose(userEvent.setup(), "Refresh configuration");
  expect(await screen.findByRole("button", { name: "Enable" })).toBeEnabled();
});

it.each([
  ["invalid_transition", /configuration changed/],
  ["storefront_not_configured", /no configured public storefront route/],
  ["operation_id_conflict", /operation ID is already in use/],
  ["catalog_busy", /configuration is busy/],
])("discards a 409 %s intent and requires a new action", async (code, message) => {
  const { api, user } = await start();
  api.write.mockReturnValueOnce(reply({ code, detail: "Unsafe remote detail" }, 409));
  await choose(user, "Enable");
  await confirmPassword(user);
  expect(await screen.findByRole("alert")).toHaveTextContent(message);
  expect(api.read).toHaveBeenCalledTimes(2);
  expect(api.write).toHaveBeenCalledOnce();
  await choose(user, "Enable");
  await screen.findByText("Product Commerce configuration saved.");
  expect(api.write.mock.calls[0][1].operation_id).not.toBe(api.write.mock.calls[1][1].operation_id);
});

it.each(["network", "server", "unexpected"])("requires deliberate retry with the same UUID after %s failure", async (failure) => {
  const { api, user } = await start();
  if (failure === "network") api.write.mockImplementationOnce(() => Promise.reject(new TypeError("Network error")));
  else api.write.mockReturnValueOnce(reply({}, failure === "server" ? 500 : 200));
  await choose(user, "Enable");
  await confirmPassword(user);
  expect(await screen.findByText(/operation could not be confirmed/)).toBeVisible();
  expect(api.read).toHaveBeenCalledTimes(2);
  expect(api.write).toHaveBeenCalledOnce();
  await choose(user, "Retry operation");
  await screen.findByText("Product Commerce configuration saved.");
  expect(api.write.mock.calls[0][1]).toEqual(api.write.mock.calls[1][1]);
  expect(api.reauth).toHaveBeenCalledOnce();
});

it("discards an uncertain intent if other action availability changes after refresh", async () => {
  const { api, user } = await start();
  api.write.mockImplementationOnce(() => {
    api.read.mockReturnValueOnce(api.capabilityResponse(10, { actions: [action("enable", "Enable", copy.enable)] }));
    return reply({}, 500);
  });
  await choose(user, "Enable");
  await confirmPassword(user);
  expect(await screen.findByText(/configuration changed/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Retry operation" })).not.toBeInTheDocument();
});

it("ignores old A reads after switching A to B to A", async () => {
  const api = server();
  api.useOrganizations(harbor, orchard);
  const stale = deferred();
  api.read.mockReturnValueOnce(stale.promise);
  const user = userEvent.setup();
  render(<App />);
  await user.selectOptions(await screen.findByLabelText("Organization to manage"), "10");
  await screen.findByText("Loading Product Commerce configuration…");
  const first = api.fetch.mock.calls.find(([url]) => String(url).endsWith("/10/capabilities/"));
  await user.selectOptions(screen.getByLabelText("Organization to manage"), "11");
  await screen.findByRole("heading", { name: "Orchard" });
  await screen.findByRole("button", { name: "Enable" });
  await user.selectOptions(screen.getByLabelText("Organization to manage"), "10");
  await screen.findByRole("heading", { name: "Harbor" });
  expect(await screen.findByText("Not configured")).toBeVisible();
  expect(first?.[1]?.signal?.aborted).toBe(true);
  await act(() => stale.resolve(api.capabilityResponse(10, { state: shown, actions: actions(shown, true) })));
  expect(screen.getByText("Not configured")).toBeVisible();
  expect(screen.queryByText("Shown", { exact: true })).not.toBeInTheDocument();
});

it("ignores late write completion and clears proof across A to B to A", async () => {
  const api = server();
  api.useOrganizations(harbor, orchard);
  const user = userEvent.setup();
  const stale = deferred();
  api.write.mockReturnValueOnce(stale.promise);
  render(<App />);
  await user.selectOptions(await screen.findByLabelText("Organization to manage"), "10");
  await user.click(await screen.findByRole("button", { name: "Enable" }));
  await confirmPassword(user);
  await screen.findByText("Saving Product Commerce configuration…");
  await user.selectOptions(screen.getByLabelText("Organization to manage"), "11");
  await user.click(await screen.findByRole("button", { name: "Keep disabled" }));
  expect(screen.getByRole("dialog", { name: "Confirm your password" })).toBeVisible();
  await choose(user, "Cancel");
  await user.selectOptions(screen.getByLabelText("Organization to manage"), "10");
  await user.click(await screen.findByRole("button", { name: "Enable" }));
  expect(screen.getByRole("dialog", { name: "Confirm your password" })).toBeVisible();
  expect(api.write.mock.calls[0][2]?.signal?.aborted).toBe(true);
  await act(() => stale.resolve(api.writeResponse(10, api.write.mock.calls[0][1], enabled)));
  expect(screen.getByRole("dialog", { name: "Confirm your password" })).toBeVisible();
  expect(api.read.mock.calls.map(([id]) => id)).toEqual([10, 11, 10]);
});

it("suppresses a late write after leaving Capabilities and reads again on return", async () => {
  const { api, user } = await start();
  const stale = deferred();
  api.write.mockReturnValueOnce(stale.promise);
  await choose(user, "Enable");
  await confirmPassword(user);
  await screen.findByText("Saving Product Commerce configuration…");
  await choose(user, "Organization");
  await screen.findByText("Organization ID");
  expect(api.write.mock.calls[0][2]?.signal?.aborted).toBe(true);
  await act(() => stale.resolve(api.writeResponse(10, api.write.mock.calls[0][1], enabled)));
  expect(api.read).toHaveBeenCalledOnce();
  expect(screen.queryByText("Product Commerce configuration saved.")).not.toBeInTheDocument();
  await choose(user, "Capabilities");
  expect(await screen.findByText("Not configured")).toBeVisible();
  expect(api.read).toHaveBeenCalledTimes(2);
  await choose(user, "Keep disabled");
  expect(await screen.findByText("Configured", { exact: true })).toBeVisible();
  expect(api.reauth).toHaveBeenCalledOnce();
});

it("rechecks access after a denial and clears proof when Capabilities stays readable", async () => {
  const { api, user } = await start();
  api.write.mockReturnValueOnce(reply({ code: "operator_not_authorized" }, 403));
  await choose(user, "Enable");
  await confirmPassword(user);
  expect(await screen.findByText("Operator authorization failed.")).toBeVisible();
  expect(api.accessContext).toHaveBeenCalledTimes(2);
  await choose(user, "Enable");
  expect(screen.getByRole("dialog", { name: "Confirm your password" })).toBeVisible();
});

it("falls back to a permitted area after live authorization loss", async () => {
  const { api, user } = await start();
  api.useOrganizations({ ...harbor, areas: ["organization"], permissions: ["organization.view"] });
  api.reauth.mockReturnValueOnce(reply({ code: "operator_not_authorized" }, 403));
  await choose(user, "Enable");
  await confirmPassword(user);
  expect(await screen.findByText("Organization ID")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Capabilities" })).not.toBeInTheDocument();
  expect(api.write).not.toHaveBeenCalled();
});

it("returns to sign-in if recent authentication is unavailable for this session", async () => {
  const { api, user } = await start();
  api.reauth.mockReturnValueOnce(reply({ code: "reauthentication_unavailable" }, 403));
  await choose(user, "Enable");
  await confirmPassword(user);
  expect(await screen.findByRole("heading", { name: "Operator sign-in" })).toBeVisible();
  expect(screen.getByText("Sign in again before reauthenticating.")).toBeVisible();
  expect(api.write).not.toHaveBeenCalled();
});

it("discards proof after sign-out, identity replacement and document reload", async () => {
  const api = server();
  const user = userEvent.setup();
  const management = render(<App />);
  await user.click(await screen.findByRole("button", { name: "Enable" }));
  await confirmPassword(user);
  await screen.findByText("Product Commerce configuration saved.");
  await choose(user, "Sign out");
  await screen.findByRole("heading", { name: "Operator sign-in" });
  api.useIdentity(18);
  await user.type(screen.getByLabelText("Username or Email"), "bob");
  await user.type(screen.getByLabelText("Password"), "bob-password");
  await choose(user, "Sign in");
  await screen.findByText("Signed in as bob");
  await user.click(await screen.findByRole("button", { name: "Show" }));
  await confirmPassword(user);
  await screen.findByText("Shown", { exact: true });
  management.unmount();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Disable" }));
  await choose(user, "Disable Product Commerce");
  expect(screen.getByRole("dialog", { name: "Confirm your password" })).toBeVisible();
  expect(api.write).toHaveBeenCalledTimes(2);
});

it("refreshes Management Products access after enabling with presentation hidden and after disabling", async () => {
  server(absent, true);
  render(<App />);
  const user = userEvent.setup();
  await screen.findByText("Not configured");
  expect(screen.queryByRole("button", { name: "Products" })).toBeNull();
  await choose(user, "Enable");
  await confirmPassword(user);
  expect(await screen.findByRole("button", { name: "Products" })).toBeVisible();
  expect(await screen.findByText("Product Commerce configuration saved.")).toBeVisible();
  expect(screen.getByText("Hidden", { exact: true })).toBeVisible();
  await choose(user, "Disable");
  await choose(user, "Disable Product Commerce");
  await waitFor(() => expect(screen.queryByRole("button", { name: "Products" })).toBeNull());
  expect(await screen.findByText("Disabled", { exact: true })).toBeVisible();
});
