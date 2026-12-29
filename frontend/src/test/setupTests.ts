import '@testing-library/jest-dom';

// jsdom renders dialog elements but does not implement their modal methods.
beforeAll(() => {
  if (typeof HTMLDialogElement !== "undefined" && !HTMLDialogElement.prototype.showModal) {
    Object.defineProperties(HTMLDialogElement.prototype, {
      showModal: { value(this: HTMLDialogElement) { this.open = true; } },
      close: { value(this: HTMLDialogElement) { this.open = false; } },
    });
  }
});
