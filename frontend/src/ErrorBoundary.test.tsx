import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ErrorBoundary } from "./ErrorBoundary";
import { reportClientError } from "./telemetry";


vi.mock("./telemetry", () => ({ reportClientError: vi.fn() }));


function Broken(): never {
  throw new Error("render exploded");
}


beforeEach(() => {
  vi.mocked(reportClientError).mockReset();
  vi.spyOn(console, "error").mockImplementation(() => undefined);
});


it("shows a recoverable fallback and reports React render errors", async () => {
  render(
    <ErrorBoundary>
      <Broken />
    </ErrorBoundary>,
  );

  expect(screen.getByText("Не удалось открыть FlyMate")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Повторить" })).toBeInTheDocument();
  await waitFor(() => expect(reportClientError).toHaveBeenCalledOnce());
});
