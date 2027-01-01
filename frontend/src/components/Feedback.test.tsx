import { act, fireEvent, render, screen } from "@testing-library/react";
import { Feedback, SUCCESS_FEEDBACK_MS } from "./Feedback";
import { ValidationField, ValidationForm } from "./ValidationForm";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("reveals feedback when it appears and dismisses a success after its timeout", () => {
  vi.useFakeTimers();
  const scroll = vi.fn();
  const original = HTMLElement.prototype.scrollIntoView;
  HTMLElement.prototype.scrollIntoView = scroll;
  try {
    render(<Feedback tone="success">Saved</Feedback>);
    expect(screen.getByRole("status")).toHaveTextContent("✓");
    expect(scroll).toHaveBeenCalledWith({ block: "nearest" });
    act(() => { vi.advanceTimersByTime(SUCCESS_FEEDBACK_MS); });
    expect(screen.queryByText("Saved")).not.toBeInTheDocument();
  } finally {
    HTMLElement.prototype.scrollIntoView = original;
  }
});

it("keeps errors until dismissed and uses a dismissible triangle warning where requested", () => {
  vi.useFakeTimers();
  const dismissed = vi.fn();
  const { rerender } = render(<Feedback tone="error">Could not save</Feedback>);
  act(() => { vi.advanceTimersByTime(SUCCESS_FEEDBACK_MS * 2); });
  expect(screen.getByRole("alert")).toHaveTextContent("×");
  expect(screen.getByText("Could not save")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Dismiss error message" }));
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();

  rerender(<Feedback key="warning" tone="warning" dismissible onDismiss={dismissed}>Check for a duplicate</Feedback>);
  const alert = screen.getByRole("alert");
  expect(alert.querySelector('svg[aria-hidden="true"]')).toBeInTheDocument();
  expect(alert).not.toHaveTextContent("!");
  fireEvent.click(screen.getByRole("button", { name: "Dismiss warning message" }));
  expect(dismissed).toHaveBeenCalledOnce();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

it("shows and focuses the first invalid field from a submit and scrolls to a general error without moving focus", () => {
  const scroll = vi.fn();
  const original = HTMLElement.prototype.scrollIntoView;
  HTMLElement.prototype.scrollIntoView = scroll;
  try {
    const submit = vi.fn();
    const form = (general = false) => (
      <ValidationForm
        actions={<><button type="submit">Save</button><button type="button">Cancel</button></>}
        feedback={general ? { text: "Could not save", tone: "error" } : undefined}
        onSubmit={(event) => { event.preventDefault(); submit(); }}>
        <ValidationField label="First"><input name="first" required /></ValidationField>
        <ValidationField label="Second"><input name="second" required /></ValidationField>
      </ValidationForm>
    );
    const { rerender } = render(form());
    const save = screen.getByRole("button", { name: "Save" });
    fireEvent.click(save);
    const first = screen.getByLabelText("First");
    const second = screen.getByLabelText("Second");
    expect(submit).not.toHaveBeenCalled();
    expect(first).toHaveAttribute("aria-invalid", "true");
    expect(first).toHaveFocus();
    expect(first).toHaveAccessibleDescription();
    expect(second).toHaveAttribute("aria-invalid", "true");
    expect(scroll).toHaveBeenLastCalledWith({ block: "center" });
    const summary = screen.getByRole("alert");
    expect(screen.getByRole("button", { name: "Cancel" }).compareDocumentPosition(summary))
      .toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(summary.compareDocumentPosition(first)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);

    fireEvent.change(first, { target: { value: "One" } });
    fireEvent.change(second, { target: { value: "Two" } });
    expect(first).not.toHaveAttribute("aria-invalid");
    save.focus();
    fireEvent.click(save);
    expect(submit).toHaveBeenCalledOnce();
    rerender(form(true));
    expect(screen.getByRole("alert")).toHaveTextContent("Could not save");
    expect(scroll).toHaveBeenLastCalledWith({ block: "nearest" });
    expect(save).toHaveFocus();
  } finally {
    HTMLElement.prototype.scrollIntoView = original;
  }
});


it("replaces a previous success notice when the next submit fails native validation", () => {
  render(
    <ValidationForm actions={<button type="submit">Save</button>}
      feedback={{ tone: "success", text: "Previously saved" }}>
      <ValidationField label="Required"><input name="required" required /></ValidationField>
    </ValidationForm>,
  );
  expect(screen.getByText("Previously saved")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(screen.queryByText("Previously saved")).not.toBeInTheDocument();
  expect(screen.getByRole("alert")).toBeVisible();
  expect(screen.getByLabelText("Required")).toHaveFocus();
});
