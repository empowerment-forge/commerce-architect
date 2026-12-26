import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { PasswordInput } from "./PasswordInput";

function renderField() {
  const submitted = vi.fn();
  const view = render(
    <form onSubmit={(event) => {
      event.preventDefault();
      submitted(new FormData(event.currentTarget).get("password"));
    }}>
      <label htmlFor="password">Password</label>
      <PasswordInput
        aria-describedby="feedback"
        autoComplete="current-password"
        id="password"
        name="password"
        required
        visibilityLabel="Hold to show password"
      />
      <p id="feedback">Password feedback</p>
      <button type="submit">Sign in</button>
    </form>,
  );
  return {
    ...view,
    field: screen.getByLabelText<HTMLInputElement>("Password"),
    eye: screen.getByRole("button", { name: "Hold to show password" }),
    submit: screen.getByRole("button", { name: "Sign in" }),
    submitted,
  };
}

const pen = { button: 0, isPrimary: true, pointerId: 10, pointerType: "pen" };

it.each(["MouseLeft", "TouchA"])("reveals only while %s is held and retains the field value", async (key) => {
  const user = userEvent.setup();
  const { field, eye, submit, submitted } = renderField();
  expect(field).toHaveAttribute("type", "password");
  expect(field).toHaveAttribute("autocomplete", "current-password");
  expect(field).toHaveAccessibleDescription("Password feedback");
  await user.click(submit);
  expect(field.validity.valueMissing).toBe(true);
  expect(submitted).not.toHaveBeenCalled();

  const value = "  test password  ";
  await user.type(field, value);
  await user.pointer({ keys: `[${key}>]`, target: eye });
  expect(field).toHaveAttribute("type", "text");
  expect(field).toHaveValue(value);
  await user.pointer(`[/${key}]`);
  expect(field).toHaveAttribute("type", "password");
  expect(field).toHaveValue(value);
  expect(screen.getByLabelText("Password")).toBe(field);
  expect(submitted).not.toHaveBeenCalled();

  fireEvent.click(eye);
  expect(field).toHaveAttribute("type", "password");
  await user.click(submit);
  expect(submitted).toHaveBeenCalledExactlyOnceWith(value);
});

it.each([
  ["Space", " ", "[Space>]", "[/Space]"],
  ["Enter", "Enter", "{Enter>}", "{/Enter}"],
])("supports a momentary keyboard hold with %s", async (_label, key, press, release) => {
  const user = userEvent.setup();
  const { field, eye, submitted } = renderField();
  await user.tab();
  await user.type(field, "test password");
  await user.tab();
  expect(eye).toHaveFocus();

  await user.keyboard(press);
  expect(field).toHaveAttribute("type", "text");
  await user.keyboard(release);
  expect(field).toHaveAttribute("type", "password");
  expect(submitted).not.toHaveBeenCalled();

  fireEvent.keyDown(eye, { key });
  expect(field).toHaveAttribute("type", "text");
  fireEvent.blur(window);
  fireEvent.keyDown(eye, { key, repeat: true });
  expect(field).toHaveAttribute("type", "password");
  fireEvent.keyUp(eye, { key });
  fireEvent.keyDown(eye, { key });
  expect(field).toHaveAttribute("type", "text");
  fireEvent.keyUp(eye, { key });
  expect(field).toHaveAttribute("type", "password");
});

it.each([
  ["release outside the field", () => fireEvent.pointerUp(document.body, pen)],
  ["pointer cancellation", (eye: HTMLElement) => fireEvent.pointerCancel(eye, pen)],
  ["lost pointer capture", (eye: HTMLElement) => fireEvent.lostPointerCapture(eye, pen)],
  ["focus loss", (eye: HTMLElement) => fireEvent.focusOut(eye)],
  ["window blur", () => fireEvent.blur(window)],
])("conceals a pen hold on %s", (_reason, interrupt) => {
  const { field, eye } = renderField();
  fireEvent.pointerDown(eye, pen);
  expect(field).toHaveAttribute("type", "text");
  interrupt(eye);
  expect(field).toHaveAttribute("type", "password");
  fireEvent.pointerUp(eye, pen);
  fireEvent.click(eye);
  expect(field).toHaveAttribute("type", "password");
});

it("conceals on document visibility loss and unmount", () => {
  const { field, eye, unmount } = renderField();
  fireEvent.pointerDown(eye, pen);
  expect(field).toHaveAttribute("type", "text");

  const visibility = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
  try {
    fireEvent(document, new Event("visibilitychange"));
    expect(field).toHaveAttribute("type", "password");
    visibility.mockReturnValue("visible");
    fireEvent(document, new Event("visibilitychange"));
    expect(field).toHaveAttribute("type", "password");
  } finally {
    visibility.mockRestore();
  }

  fireEvent.pointerUp(eye, pen);
  fireEvent.pointerDown(eye, pen);
  expect(field).toHaveAttribute("type", "text");
  unmount();
  expect(field).toHaveAttribute("type", "password");
});
