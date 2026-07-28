import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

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

const profilePayload = {
  user_id: 1,
  username: "flyer",
  first_name: "Test",
  last_name: null,
  language: "ru",
  is_premium: false,
  plan: "basic",
  notifications_enabled: true,
  subs_active_cnt: 0,
};


beforeEach(() => {
  window.Telegram = { WebApp: telegram };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/auth/telegram")) {
        return new Response(
          JSON.stringify(profilePayload),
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

afterEach(() => cleanup());


it("loads the profile and shows the manual airport form without AI", async () => {
  render(<App />);
  expect(await screen.findByText("Ваши маршруты")).toBeInTheDocument();
  await waitFor(() => {
    expect(screen.getByLabelText("Откуда")).toBeInTheDocument();
    expect(screen.getByLabelText("Куда")).toBeInTheDocument();
  });
  expect(screen.queryByText("AI")).not.toBeInTheDocument();
  expect(screen.queryByRole("textbox", { name: /быстрое заполнение/i })).not.toBeInTheDocument();
});


it("keeps advanced search controls collapsed by default", async () => {
  render(<App />);
  await screen.findByText("Ваши маршруты");
  expect(screen.queryByLabelText("Пересадки")).not.toBeVisible();
  fireEvent.click(screen.getByText("Дополнительные настройки"));
  expect(screen.getByLabelText("Пересадки")).toBeVisible();
  expect(screen.getByLabelText("Вылет с")).not.toHaveValue(new Date().toISOString().slice(0, 10));
});


it("finishes authentication before requesting first-time user data", async () => {
  let releaseAuthentication = () => {};
  let authenticated = false;
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/auth/telegram")) {
        return new Promise<Response>((resolve) => {
          releaseAuthentication = () => {
            authenticated = true;
            resolve(new Response(JSON.stringify(profilePayload), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }));
          };
        });
      }
      if (url.endsWith("/subscriptions")) {
        expect(authenticated).toBe(true);
        return Promise.resolve(new Response("[]", {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }));
      }
      throw new Error(`Unexpected URL: ${url}`);
    }),
  );

  render(<App />);
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
  releaseAuthentication();

  expect(await screen.findByText("Ваши маршруты")).toBeInTheDocument();
  expect(fetch).toHaveBeenCalledTimes(2);
});
