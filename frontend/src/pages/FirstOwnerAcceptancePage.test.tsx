import { StrictMode } from "react";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import App from "../App";

const route = "/accept-organization-ownership";
const invite = "019fbaff-b803-701b-9310-87c30caee234";
const token = "disposable-test-token";
const endpoint = "/api/operator/first-owner-invitations/accept/";

const identity = {
  id: 17, username: "first-owner", first_name: "First", last_name: "Owner",
  phone: "", email: "owner@example.test", email_verified: true, email_verified_at: null,
};

function reply(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

function mockRequests({ restored = false, acceptStatus = 204 } = {}) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    switch (String(input)) {
      case "/api/auth/refresh/": return restored ? reply({ access: "restored" }) : reply({}, 401);
      case "/api/auth/token/": return reply({ access: "signed-in" });
      case "/api/auth/me/": return reply(identity);
      case endpoint: return acceptStatus === 204 ? new Response(null, { status: 204 }) : reply({}, acceptStatus);
      case "/api/operator/access-context/": return reply({ organizations: [{
        id: 1, name: "First Shop", status: "active", role: "owner",
        areas: ["organization", "capabilities"],
        permissions: ["organization.view", "organization.capabilities.view"],
      }] });
      case "/api/operator/organizations/1/capabilities/": return reply({
        organization_id: 1, capabilities: [{
          key: "product_commerce", name: "Product Commerce", installed: true,
          state: { configured: false, is_enabled: false, is_publicly_shown: false },
          is_configured_storefront: true, actions: [],
        }],
      });
      default: throw new Error("Unexpected request: " + String(input));
    }
  });
}

beforeEach(() => {
  vi.restoreAllMocks();
  window.history.replaceState({}, "", `${route}#invitation=${invite}&token=${token}`);
});

it("removes the link fragment, reuses sign-up and sign-in, and waits for explicit acceptance", async () => {
  const fetch = mockRequests();
  const user = userEvent.setup();
  render(<StrictMode><App /></StrictMode>);
  expect(window.location.hash).toBe("");
  const registration = await screen.findByRole("button", { name: "Show register form" });
  expect(fetch.mock.calls.every(([url]) => url !== endpoint)).toBe(true);
  await user.click(registration);
  expect(screen.getByRole("heading", { name: "Create account" })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Show sign in form" }));
  await user.type(screen.getByLabelText("Username or Email"), "owner@example.test");
  await user.type(screen.getByLabelText("Password"), "disposable-password");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  const accept = await screen.findByRole("button", { name: "Accept ownership" });
  expect(fetch.mock.calls.every(([url]) => url !== endpoint)).toBe(true);
  await user.click(accept);
  expect(await screen.findByRole("heading", { name: "First Shop" })).toBeVisible();
  expect(await screen.findByText("Not configured")).toBeVisible();
  expect(window.location.pathname).toBe("/manage");
  const call = fetch.mock.calls.find(([url]) => url === endpoint);
  expect(call?.[1]?.method).toBe("POST");
  expect(call?.[1]?.headers).toMatchObject({ Authorization: "Bearer signed-in" });
  expect(JSON.parse(String(call?.[1]?.body))).toEqual({ invitation: invite, token, confirmed: true });
  expect(fetch.mock.calls.every(([url]) => !String(url).includes(token))).toBe(true);
  expect(window.sessionStorage.getItem("token")).toBeNull();
});

it("restores a signed-in session after the invitation is reopened and handles a rejected link", async () => {
  const fetch = mockRequests({ restored: true, acceptStatus: 403 });
  const user = userEvent.setup();
  render(<App />);
  const accept = await screen.findByRole("button", { name: "Accept ownership" });
  expect(fetch.mock.calls.every(([url]) => url !== endpoint)).toBe(true);
  await user.click(accept);
  expect(await screen.findByRole("alert")).toHaveTextContent("This invitation cannot be accepted.");
  expect(window.location.pathname).toBe(route);
  expect(window.location.hash).toBe("");
});

it("asks the user to reopen the original email after a reload without credentials", async () => {
  const fetch = mockRequests({ restored: true });
  window.history.replaceState({}, "", route);
  await act(async () => { render(<App />); });
  expect(screen.getByRole("alert")).toHaveTextContent("Reopen the invitation from your email");
  expect(fetch.mock.calls.every(([url]) => url !== endpoint)).toBe(true);
});
