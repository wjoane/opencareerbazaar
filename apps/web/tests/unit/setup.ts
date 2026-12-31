import "@testing-library/jest-dom/vitest";
import { afterEach } from "vitest";
import { cleanup } from "@testing-library/react";

if (typeof window !== "undefined" && !window.matchMedia) {
  window.matchMedia = (query: string) =>
    ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    }) as unknown as MediaQueryList;
}

if (typeof window !== "undefined") {
  // jsdom lacks these; Radix Select calls both when it opens.
  window.Element.prototype.hasPointerCapture ??= () => false;
  window.Element.prototype.scrollIntoView ??= () => {};
}

afterEach(() => {
  cleanup();
});
