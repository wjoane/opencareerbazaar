/**
 * Makes @testing-library/jest-dom's matcher augmentation visible to tsc
 * for the test files colocated under src/. The matchers themselves are
 * registered at runtime by tests/unit/setup.ts.
 */
import "@testing-library/jest-dom/vitest";
