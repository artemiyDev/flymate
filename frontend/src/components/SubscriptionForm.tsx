import { FormEvent, useState } from "react";

import type { ApiClient } from "../api";
import type { Copy } from "../i18n";
import { confirmAction, errorHaptic, successHaptic } from "../telegram";
import type { Currency, Subscription, SubscriptionPayload } from "../types";
import { LocationField } from "./LocationField";

interface Props {
  client: ApiClient;
  copy: Copy;
  subscription?: Subscription;
  onSaved: () => Promise<void>;
  onCancel: () => void;
}

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export function SubscriptionForm({ client, copy, subscription, onSaved, onCancel }: Props) {
  const [form, setForm] = useState<SubscriptionPayload>({
    origin: subscription?.origin ?? "",
    destination: subscription?.destination ?? "",
    range_from: subscription?.range_from ?? todayIso(),
    range_to: subscription?.range_to ?? todayIso(),
    direct: subscription?.direct ?? false,
    max_price: subscription?.max_price ?? null,
    currency: subscription?.currency ?? "RUB",
  });
  const [naturalText, setNaturalText] = useState("");
  const [busy, setBusy] = useState(false);
  const [parsing, setParsing] = useState(false);
  const [error, setError] = useState("");

  const update = <K extends keyof SubscriptionPayload>(key: K, value: SubscriptionPayload[K]) => {
    setForm((current) => ({ ...current, [key]: value }));
  };

  const parseNaturalText = async () => {
    if (naturalText.trim().length < 4) return;
    setParsing(true);
    setError("");
    try {
      const parsed = await client.parseRequest(naturalText.trim());
      setForm((current) => ({
        ...current,
        origin: parsed.origin,
        destination: parsed.destination,
        range_from: parsed.range_from,
        range_to: parsed.range_to,
        currency: parsed.currency ?? current.currency,
        max_price: parsed.max_price,
        direct: parsed.direct ?? current.direct,
      }));
      successHaptic();
    } catch (reason) {
      errorHaptic();
      setError(reason instanceof Error ? reason.message : copy.appError);
    } finally {
      setParsing(false);
    }
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (subscription) await client.updateSubscription(subscription.id, form);
      else await client.createSubscription(form);
      successHaptic();
      await onSaved();
    } catch (reason) {
      errorHaptic();
      setError(reason instanceof Error ? reason.message : copy.appError);
    } finally {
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
      {!subscription && (
        <div className="quick-fill card">
          <div className="eyebrow">AI</div>
          <h2>{copy.naturalTitle}</h2>
          <textarea
            value={naturalText}
            placeholder={copy.naturalHint}
            onChange={(event) => setNaturalText(event.target.value)}
          />
          <button className="button secondary" type="button" disabled={parsing} onClick={parseNaturalText}>
            {parsing ? copy.parsing : copy.parse}
          </button>
        </div>
      )}

      <form className="card route-form" onSubmit={submit}>
        <div className="route-fields">
          <LocationField id="origin" label={copy.origin} value={form.origin} onChange={(v) => update("origin", v)} client={client} copy={copy} />
          <div className="route-line" aria-hidden="true">→</div>
          <LocationField id="destination" label={copy.destination} value={form.destination} onChange={(v) => update("destination", v)} client={client} copy={copy} />
        </div>

        <div className="two-columns">
          <label className="field" htmlFor="range-from">
            <span>{copy.dateFrom}</span>
            <input id="range-from" type="date" min={todayIso()} value={form.range_from} onChange={(event) => update("range_from", event.target.value)} required />
          </label>
          <label className="field" htmlFor="range-to">
            <span>{copy.dateTo}</span>
            <input id="range-to" type="date" min={form.range_from || todayIso()} value={form.range_to} onChange={(event) => update("range_to", event.target.value)} required />
          </label>
        </div>

        <label className="switch-row" htmlFor="direct">
          <span>{copy.direct}</span>
          <input id="direct" type="checkbox" checked={form.direct} onChange={(event) => update("direct", event.target.checked)} />
        </label>

        <div className="budget-row">
          <label className="field budget" htmlFor="budget">
            <span>{copy.budget}</span>
            <input
              id="budget"
              type="number"
              inputMode="decimal"
              min="1"
              placeholder={copy.noLimit}
              value={form.max_price ?? ""}
              onChange={(event) => update("max_price", event.target.value ? Number(event.target.value) : null)}
            />
          </label>
          <label className="field currency" htmlFor="currency">
            <span>{copy.currency}</span>
            <select id="currency" value={form.currency} onChange={(event) => update("currency", event.target.value as Currency)}>
              <option value="RUB">RUB</option>
              <option value="USD">USD</option>
              <option value="EUR">EUR</option>
            </select>
          </label>
        </div>

        {error && <div className="error-banner" role="alert">{error}</div>}

        <div className="form-actions">
          <button className="button primary" type="submit" disabled={busy || !form.origin || !form.destination}>
            {copy.save}
          </button>
          <button className="button ghost" type="button" onClick={onCancel}>{copy.cancel}</button>
        </div>
        {subscription && (
          <button className="danger-link" type="button" disabled={busy} onClick={remove}>{copy.delete}</button>
        )}
      </form>
    </section>
  );
}
