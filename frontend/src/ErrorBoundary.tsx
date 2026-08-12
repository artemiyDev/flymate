import { Component, type ErrorInfo, type ReactNode } from "react";

import { reportClientError } from "./telemetry";


interface Props {
  children: ReactNode;
}

interface State {
  failed: boolean;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { failed: false };

  static getDerivedStateFromError(): State {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    void reportClientError({
      kind: "javascript_error",
      message: error.message || "React render failed",
      stack: `${error.stack ?? ""}\n${info.componentStack}`,
    });
  }

  render(): ReactNode {
    if (this.state.failed) {
      return (
        <main className="center-state">
          <div className="brand-mark">!</div>
          <h1>Не удалось открыть FlyMate</h1>
          <p>Ошибка уже отправлена команде. Попробуйте загрузить приложение ещё раз.</p>
          <button className="button primary" onClick={() => window.location.reload()}>
            Повторить
          </button>
        </main>
      );
    }
    return this.props.children;
  }
}
