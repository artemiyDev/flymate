import { FormEvent, useEffect, useMemo, useState } from "react";

import type { ApiClient } from "../api";
import type { Copy } from "../i18n";
import { confirmAction, errorHaptic, successHaptic } from "../telegram";
import type {
  Currency,
  NotificationFrequency,
  PriceSnapshot,
  Subscription,
  SubscriptionPayload,
} from "../types";
import { LocationField } from "./LocationField";

interface Props {
  client: ApiClient;
  copy: Copy;
  subscription?: Subscription;
  onSaved: () => Promise<void>;
  onCancel?: () => void;
}

function localIso(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function addDays(value: string, days: number): string {
  const date = new Date(`${value}T12:00:00`);
  date.setDate(date.getDate() + days);
  return localIso(date);
}

function defaultStart(): string {
  return addDays(localIso(new Date()), 7);
}

function initialPayload(subscription?: Subscription): SubscriptionPayload {
  const start = subscription?.range_from ?? defaultStart();
  const maxTransfers = subscription?.direct ? 0 : subscription?.max_transfers ?? null;
  return {
    origin: subscription?.origin ?? "",
    destination: subscription?.destination ?? "",
    range_from: start,
    range_to: subscription?.range_to ?? addDays(start, 30),
    return_from: subscription?.return_from ?? null,
    return_to: subscription?.return_to ?? null,
    direct: maxTransfers === 0,
    max_transfers: maxTransfers,
    weekend_only: subscription?.weekend_only ?? false,
    max_price: subscription?.max_price ?? null,
    currency: subscription?.currency ?? "RUB",
    notification_frequency: subscription?.notification_frequency ?? "instant",
    min_drop_percent: subscription?.min_drop_percent ?? 5,
    min_drop_amount: subscription?.min_drop_amount ?? 0,
  };
}

export function SubscriptionForm({ client, copy, subscription, onSaved, onCancel }: Props) {
  const [form, setForm] = useState<SubscriptionPayload>(() => initialPayload(subscription));
  const [roundTrip, setRoundTrip] = useState(Boolean(subscription?.return_from));
  const [busy, setBusy] = useState(false);
  const [finding, setFinding] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [history, setHistory] = useState<PriceSnapshot[]>([]);

  useEffect(() => {
    if (!subscription) return;
    void client.priceHistory(subscription.id).then(setHistory).catch(() => setHistory([]));
  }, [client, subscription]);

  const update = <K extends keyof SubscriptionPayload>(key: K, value: SubscriptionPayload[K]) => {
    setForm((current) => ({ ...current, [key]: value }));
  };

  const swapLocations = () => {
    setForm((current) => ({
      ...current,
      origin: current.destination,
      destination: current.origin,
    }));
  };

  const applyDepartureWindow = (days: number) => {
    setForm((current) => ({
      ...current,
      range_to: addDays(current.range_from, days),
    }));
  };

  const setTripType = (isRoundTrip: boolean) => {
    setRoundTrip(isRoundTrip);
    setForm((current) => ({
      ...current,
      return_from: isRoundTrip ? current.return_from ?? addDays(current.range_to, 7) : null,
      return_to: isRoundTrip ? current.return_to ?? addDays(current.range_to, 14) : null,
    }));
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    const payload = {
      ...form,
      direct: form.max_transfers === 0,
      return_from: roundTrip ? form.return_from : null,
      return_to: roundTrip ? form.return_to : null,
    };
    try {
      const saved = subscription
        ? await client.updateSubscription(subscription.id, payload)
        : await client.createSubscription(payload);
      setFinding(true);
      try {
        await client.refreshSubscription(saved.id);
      } catch {
        setNotice(copy.savedSearchContinues);
      }
      successHaptic();
      await onSaved();
    } catch (reason) {
      errorHaptic();
      setError(reason instanceof Error ? reason.message : copy.appError);
    } finally {
      setFinding(false);
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!subscription || !(await confirmAction(copy.deleteConfirm))) return;
    setBusy(true);
    try {
      await client.deleteSubscription(subscription.id);
      successHaptic();
      await onSaved();
    } catch (reason) {
      errorHaptic();
      setError(reason instanceof Error ? reason.message : copy.appError);
      setBusy(false);
    }
  };

  return (
    <section className="page form-page">
      <header className="form-heading">
        <div className="eyebrow">{subscription ? copy.editRoute : copy.newRoute}</div>
        <h1>{copy.searchTitle}</h1>
        <p>{copy.searchHint}</p>
      </header>

      <form className="card route-form" onSubmit={submit}>
        <div className="route-fields">
          <LocationField id="origin" label={copy.origin} value={form.origin} onChange={(value) => update("origin", value)} client={client} copy={copy} />
          <button className="swap-button" type="button" aria-label={copy.swap} onClick={swapLocations}>⇄</button>
          <LocationField id="destination" label={copy.destination} value={form.destination} onChange={(value) => update("destination", value)} client={client} copy={copy} />
        </div>

        <div className="two-columns">
          <label className="field" htmlFor="range-from">
            <span>{copy.dateFrom}</span>
            <input id="range-from" type="date" min={localIso(new Date())} value={form.range_from} onChange={(event) => update("range_from", event.target.value)} required />
          </label>
          <label className="field" htmlFor="range-to">
            <span>{copy.dateTo}</span>
            <input id="range-to" type="date" min={form.range_from} max={addDays(form.range_from, 180)} value={form.range_to} onChange={(event) => update("range_to", event.target.value)} required />
          </label>
        </div>

        <div className="preset-row" aria-label={copy.dateTo}>
          <button type="button" onClick={() => applyDepartureWindow(0)}>{copy.exactDates}</button>
          <button type="button" onClick={() => applyDepartureWindow(7)}>{copy.sevenDays}</button>
          <button type="button" onClick={() => applyDepartureWindow(30)}>{copy.thirtyDays}</button>
        </div>

        <details className="advanced-panel">
          <summary>{copy.advanced}</summary>

          <div className="advanced-content">
            <div className="field-group">
              <span>{copy.tripType}</span>
              <div className="segmented">
                <button type="button" className={!roundTrip ? "selected" : ""} onClick={() => setTripType(false)}>{copy.oneWay}</button>
                <button type="button" className={roundTrip ? "selected" : ""} onClick={() => setTripType(true)}>{copy.roundTrip}</button>
              </div>
            </div>

            {roundTrip && (
              <div className="two-columns compact-gap">
                <label className="field" htmlFor="return-from"><span>{copy.returnFrom}</span><input id="return-from" type="date" min={form.range_from} value={form.return_from ?? ""} onChange={(event) => update("return_from", event.target.value)} required /></label>
                <label className="field" htmlFor="return-to"><span>{copy.returnTo}</span><input id="return-to" type="date" min={form.return_from ?? form.range_from} max={form.return_from ? addDays(form.return_from, 180) : undefined} value={form.return_to ?? ""} onChange={(event) => update("return_to", event.target.value)} required /></label>
              </div>
            )}

            <label className="field" htmlFor="stops">
              <span>{copy.stops}</span>
              <select id="stops" value={form.max_transfers ?? ""} onChange={(event) => update("max_transfers", event.target.value === "" ? null : Number(event.target.value))}>
                <option value="">{copy.anyStops}</option>
                <option value="0">{copy.directOnly}</option>
                <option value="1">{copy.upToOneStop}</option>
                <option value="2">{copy.upToTwoStops}</option>
              </select>
            </label>

            <label className="switch-row compact-switch" htmlFor="weekend-only">
              <span>{copy.weekendOnly}</span>
              <input id="weekend-only" type="checkbox" checked={form.weekend_only} onChange={(event) => update("weekend_only", event.target.checked)} />
            </label>

            <div className="budget-row">
              <label className="field budget" htmlFor="budget"><span>{copy.budget}</span><input id="budget" type="number" inputMode="decimal" min="1" placeholder={copy.noLimit} value={form.max_price ?? ""} onChange={(event) => update("max_price", event.target.value ? Number(event.target.value) : null)} /></label>
              <label className="field currency" htmlFor="currency"><span>{copy.currency}</span><select id="currency" value={form.currency} onChange={(event) => update("currency", event.target.value as Currency)}><option value="RUB">RUB</option><option value="USD">USD</option><option value="EUR">EUR</option></select></label>
            </div>

            <label className="field" htmlFor="frequency"><span>{copy.notificationFrequency}</span><select id="frequency" value={form.notification_frequency} onChange={(event) => update("notification_frequency", event.target.value as NotificationFrequency)}><option value="instant">{copy.instant}</option><option value="daily">{copy.daily}</option></select></label>

            <div className="two-columns compact-gap">
              <label className="field" htmlFor="drop-percent"><span>{copy.minDropPercent}</span><input id="drop-percent" type="number" min="0" max="100" step="0.5" value={form.min_drop_percent} onChange={(event) => update("min_drop_percent", Number(event.target.value))} /></label>
              <label className="field" htmlFor="drop-amount"><span>{copy.minDropAmount}</span><input id="drop-amount" type="number" min="0" step="1" value={form.min_drop_amount} onChange={(event) => update("min_drop_amount", Number(event.target.value))} /></label>
            </div>
          </div>
        </details>

        {finding && <div className="search-state"><span className="mini-loader" />{copy.searchingPrices}</div>}
        {notice && <div className="notice-banner">{notice}</div>}
        {error && <div className="error-banner" role="alert">{error}</div>}

        <div className="form-actions">
          <button className="button primary" type="submit" disabled={busy || !form.origin || !form.destination}>{finding ? copy.searchingPrices : copy.save}</button>
          {onCancel && <button className="button ghost" type="button" onClick={onCancel}>{copy.cancel}</button>}
        </div>
        {subscription && <button className="danger-link" type="button" disabled={busy} onClick={remove}>{copy.delete}</button>}
      </form>

      {subscription && <PriceHistory history={history} copy={copy} />}
    </section>
  );
}

function PriceHistory({ history, copy }: { history: PriceSnapshot[]; copy: Copy }) {
  const points = useMemo(() => {
    const ordered = [...history].reverse();
    if (ordered.length === 0) return "";
    const prices = ordered.map((item) => Number(item.price));
    const min = Math.min(...prices);
    const max = Math.max(...prices);
    const span = max - min || 1;
    return prices.map((price, index) => {
      const x = ordered.length === 1 ? 50 : index / (ordered.length - 1) * 100;
      const y = 34 - (price - min) / span * 28;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(" ");
  }, [history]);

  return (
    <section className="card history-card">
      <div className="history-heading"><h2>{copy.history}</h2>{history[0] && <strong>{history[0].price} {history[0].currency}</strong>}</div>
      {history.length === 0 ? <p>{copy.noHistory}</p> : (
        <svg viewBox="0 0 100 40" role="img" aria-label={copy.history} preserveAspectRatio="none">
          <polyline points={points} fill="none" vectorEffect="non-scaling-stroke" />
        </svg>
      )}
    </section>
  );
}
