import { useCallback, useEffect, useMemo, useState } from "react";

import { ApiClient } from "./api";
import { SubscriptionForm } from "./components/SubscriptionForm";
import { translations } from "./i18n";
import { errorHaptic, initializeTelegram, setBackHandler, successHaptic, telegramInitData } from "./telegram";
import type { Language, Subscription, User } from "./types";

type View = { name: "dashboard" } | { name: "create" } | { name: "edit"; subscription: Subscription } | { name: "settings" };

function formatDate(value: string, language: Language): string {
  return new Intl.DateTimeFormat(language === "ru" ? "ru-RU" : "en-GB", { day: "numeric", month: "short" }).format(new Date(`${value}T00:00:00`));
}

function formatDateTime(value: string | null, language: Language, fallback: string): string {
  if (!value) return fallback;
  return new Intl.DateTimeFormat(language === "ru" ? "ru-RU" : "en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(new Date(value));
}

function routeLabel(name: string | null, code: string): string {
  return name && name.toUpperCase() !== code ? `${name} (${code})` : code;
}

export default function App() {
  const [initData] = useState(() => telegramInitData());
  const client = useMemo(() => new ApiClient(initData, import.meta.env.DEV ? 10001 : undefined), [initData]);
  const [user, setUser] = useState<User | null>(null);
  const [subscriptions, setSubscriptions] = useState<Subscription[]>([]);
  const [view, setView] = useState<View>({ name: "dashboard" });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const language: Language = user?.language ?? "ru";
  const copy = translations(language);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const profile = await client.authenticate();
      const alerts = await client.subscriptions();
      setUser(profile);
      setSubscriptions(alerts);
      const requestedId = Number(new URLSearchParams(window.location.search).get("subscription"));
      const requested = alerts.find((subscription) => subscription.id === requestedId);
      if (requested) setView({ name: "edit", subscription: requested });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : copy.appError);
    } finally {
      setLoading(false);
    }
  }, [client, copy.appError]);

  useEffect(() => {
    initializeTelegram();
    if (initData || import.meta.env.DEV) void load();
    else setLoading(false);
  }, [initData, load]);

  useEffect(() => {
    if (view.name === "dashboard") return setBackHandler();
    return setBackHandler(() => setView({ name: "dashboard" }));
  }, [view.name]);

  const refreshAndClose = async () => {
    const alerts = await client.subscriptions();
    setSubscriptions(alerts);
    setView({ name: "dashboard" });
  };

  const toggle = async (subscription: Subscription) => {
    try {
      const updated = await client.updateSubscription(subscription.id, { active: !subscription.active });
      setSubscriptions((current) => current.map((item) => item.id === updated.id ? updated : item));
      successHaptic();
    } catch (reason) {
      errorHaptic();
      setError(reason instanceof Error ? reason.message : copy.appError);
    }
  };

  if (!initData && !import.meta.env.DEV) {
    return <main className="center-state"><div className="brand-mark">✈</div><h1>FlyMate</h1><p>{copy.telegramOnly}</p></main>;
  }
  if (loading) return <main className="center-state"><div className="loader" /><p>{copy.loading}</p></main>;
  if (error && !user) return <main className="center-state"><div className="brand-mark">!</div><h1>{copy.appError}</h1><p>{error}</p><button className="button primary" onClick={() => void load()}>{copy.retry}</button></main>;

  if (view.name === "create" || view.name === "edit") {
    return (
      <main className="app-shell">
        <header className="compact-header"><button className="back-link" onClick={() => setView({ name: "dashboard" })}>←</button><span className="logo">FlyMate</span></header>
        <SubscriptionForm client={client} copy={copy} subscription={view.name === "edit" ? view.subscription : undefined} onSaved={refreshAndClose} onCancel={() => setView({ name: "dashboard" })} />
      </main>
    );
  }

  if (view.name === "settings" && user) {
    return (
      <main className="app-shell">
        <header className="compact-header"><button className="back-link" onClick={() => setView({ name: "dashboard" })}>←</button><span className="logo">FlyMate</span></header>
        <SettingsPage
          user={user}
          copy={copy}
          onSave={async (values) => {
            const updated = await client.updateSettings(values);
            setUser(updated);
            successHaptic();
            setView({ name: "dashboard" });
          }}
        />
      </main>
    );
  }

  return (
    <main className="app-shell">
      <header className="hero">
        <div><div className="logo">FlyMate <span>✦</span></div><h1>{copy.title}</h1><p>{copy.subtitle}</p></div>
        <button className="icon-button" aria-label={copy.settings} onClick={() => setView({ name: "settings" })}>⚙</button>
      </header>

      {error && <div className="error-banner" role="alert">{error}</div>}

      {subscriptions.length === 0 ? (
        <SubscriptionForm client={client} copy={copy} onSaved={refreshAndClose} />
      ) : <section className="subscription-list">
        {subscriptions.map((subscription) => (
          <article className={`subscription-card card ${subscription.active ? "" : "is-paused"}`} key={subscription.id}>
            <div className="card-top"><span className={`status ${subscription.active ? "active" : "paused"}`}>{subscription.active ? copy.active : copy.paused}</span><button className="text-button" onClick={() => setView({ name: "edit", subscription })}>{copy.edit}</button></div>
            <div className="route"><strong>{routeLabel(subscription.origin_name, subscription.origin)}</strong><div className="flight-line"><span>✈</span></div><strong>{routeLabel(subscription.destination_name, subscription.destination)}</strong></div>
            <div className={`price-result ${subscription.current_price == null ? "is-empty" : ""}`}>
              <small>{copy.bestPrice}</small>
              {subscription.current_price != null ? (
                subscription.current_deeplink
                  ? <a href={subscription.current_deeplink} target="_blank" rel="noreferrer">{subscription.current_price} {subscription.currency}</a>
                  : <strong>{subscription.current_price} {subscription.currency}</strong>
              ) : <span>{subscription.last_checked_at ? copy.noOffers : copy.searchingPrices}</span>}
            </div>
            <div className="meta-grid">
              <div><small>{copy.departure.toUpperCase()}</small><span>{formatDate(subscription.range_from, language)} — {formatDate(subscription.range_to, language)}</span></div>
              {subscription.return_from && <div><small>{copy.returnFlight.toUpperCase()}</small><span>{formatDate(subscription.return_from, language)} — {formatDate(subscription.return_to!, language)}</span></div>}
              <div><small>{copy.budget.toUpperCase()}</small><span>{subscription.max_price == null ? copy.noLimit : `${subscription.max_price} ${subscription.currency}`}</span></div>
            </div>
            <div className="card-footer"><small>{copy.lastChecked}: {formatDateTime(subscription.last_checked_at, language, copy.never)}</small><button className="pill-button" onClick={() => void toggle(subscription)}>{subscription.active ? copy.pause : copy.resume}</button></div>
          </article>
        ))}
      </section>}

      {subscriptions.length > 0 && <button className="fab" onClick={() => setView({ name: "create" })}><span>＋</span>{copy.create}</button>}
    </main>
  );
}

function SettingsPage({ user, copy, onSave }: { user: User; copy: ReturnType<typeof translations>; onSave: (values: Pick<User, "language" | "notifications_enabled">) => Promise<void> }) {
  const [language, setLanguage] = useState<Language>(user.language);
  const [notifications, setNotifications] = useState(user.notifications_enabled);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <section className="page"><div className="card settings-card"><h1>{copy.settings}</h1><label className="field"><span>{copy.language}</span><select value={language} onChange={(event) => setLanguage(event.target.value as Language)}><option value="ru">Русский</option><option value="en">English</option></select></label><label className="switch-row"><span>{copy.notifications}</span><input type="checkbox" checked={notifications} onChange={(event) => setNotifications(event.target.checked)} /></label>{error && <div className="error-banner">{error}</div>}<button className="button primary" disabled={busy} onClick={async () => { setBusy(true); setError(""); try { await onSave({ language, notifications_enabled: notifications }); } catch (reason) { setError(reason instanceof Error ? reason.message : copy.appError); setBusy(false); } }}>{copy.saveSettings}</button></div></section>
  );
}
