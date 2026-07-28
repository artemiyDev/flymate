import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import App from "./App";


const telegram = {
  initData: "signed-init-data",
  colorScheme: "dark" as const,
  ready: vi.fn(),
  expand: vi.fn(),
  close: vi.fn(),
  BackButton: {
    show: vi.fn(),
    hide: vi.fn(),
    onClick: vi.fn(),
    offClick: vi.fn(),
  },
  HapticFeedback: {
    impactOccurred: vi.fn(),
    notificationOccurred: vi.fn(),
  },
};


beforeEach(() => {
  window.Telegram = { WebApp: telegram };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/auth/telegram")) {
        return new Response(
          JSON.stringify({
            user_id: 1,
            username: "flyer",
            first_name: "Test",
            last_name: null,
            language: "ru",
            is_premium: false,
            plan: "basic",
            notifications_enabled: true,
            subs_active_cnt: 0,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/subscriptions")) {
        return new Response("[]", {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      throw new Error(`Unexpected URL: ${url}`);
    }),
  );
});


it("loads the Telegram profile and opens the subscription form", async () => {
  render(<App />);
  expect(await screen.findByText("Ваши маршруты")).toBeInTheDocument();
  expect(screen.getByText("Пока нет маршрутов")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: /Новая подписка/i }));
  await waitFor(() => {
    expect(screen.getByLabelText("Откуда")).toBeInTheDocument();
    expect(screen.getByLabelText("Куда")).toBeInTheDocument();
  });
});
