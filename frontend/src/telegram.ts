interface TelegramBackButton {
  show(): void;
  hide(): void;
  onClick(callback: () => void): void;
  offClick(callback: () => void): void;
}

interface TelegramHapticFeedback {
  impactOccurred(style: "light" | "medium" | "heavy"): void;
  notificationOccurred(type: "error" | "success" | "warning"): void;
}

interface TelegramWebApp {
  initData: string;
  colorScheme: "light" | "dark";
  platform?: string;
  version?: string;
  ready(): void;
  expand(): void;
  close(): void;
  BackButton: TelegramBackButton;
  HapticFeedback?: TelegramHapticFeedback;
  showConfirm?(message: string, callback: (confirmed: boolean) => void): void;
}

declare global {
  interface Window {
    Telegram?: { WebApp?: TelegramWebApp };
  }
}

export function telegramApp(): TelegramWebApp | undefined {
  return window.Telegram?.WebApp;
}

export function initializeTelegram(): TelegramWebApp | undefined {
  const app = telegramApp();
  app?.ready();
  app?.expand();
  return app;
}

export function telegramInitData(): string {
  return telegramApp()?.initData ?? "";
}

export function setBackHandler(handler?: () => void): () => void {
  const button = telegramApp()?.BackButton;
  if (!button || !handler) {
    button?.hide();
    return () => undefined;
  }
  button.show();
  button.onClick(handler);
  return () => {
    button.offClick(handler);
    button.hide();
  };
}

export function confirmAction(message: string): Promise<boolean> {
  const app = telegramApp();
  if (app?.showConfirm) {
    return new Promise((resolve) => app.showConfirm?.(message, resolve));
  }
  return Promise.resolve(window.confirm(message));
}

export function successHaptic(): void {
  telegramApp()?.HapticFeedback?.notificationOccurred("success");
}

export function errorHaptic(): void {
  telegramApp()?.HapticFeedback?.notificationOccurred("error");
}
