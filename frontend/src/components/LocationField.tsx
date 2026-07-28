import { useEffect, useRef, useState } from "react";

import type { ApiClient } from "../api";
import type { Copy } from "../i18n";
import type { Location } from "../types";

interface Props {
  id: string;
  label: string;
  value: string;
  onChange: (code: string) => void;
  client: ApiClient;
  copy: Copy;
}

export function LocationField({ id, label, value, onChange, client, copy }: Props) {
  const [query, setQuery] = useState(value);
  const [results, setResults] = useState<Location[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const requestNumber = useRef(0);

  useEffect(() => setQuery(value), [value]);

  useEffect(() => {
    if (query.trim().length < 2 || query === value) {
      setResults([]);
      setOpen(false);
      setLoading(false);
      return;
    }
    const currentRequest = ++requestNumber.current;
    const timer = window.setTimeout(async () => {
      setLoading(true);
      try {
        const locations = await client.searchLocations(query.trim());
        if (currentRequest === requestNumber.current) {
          setResults(locations);
          setOpen(true);
        }
      } catch {
        if (currentRequest === requestNumber.current) {
          setResults([]);
          setOpen(true);
        }
      } finally {
        if (currentRequest === requestNumber.current) setLoading(false);
      }
    }, 220);
    return () => window.clearTimeout(timer);
  }, [client, query, value]);

  const select = (location: Location) => {
    setQuery(location.code);
    onChange(location.code);
    setOpen(false);
  };

  return (
    <label className="field location-field" htmlFor={id}>
      <span>{label}</span>
      <input
        id={id}
        value={query}
        autoComplete="off"
        placeholder={copy.locationPlaceholder}
        maxLength={80}
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={open}
        aria-controls={`${id}-suggestions`}
        onFocus={() => results.length && setOpen(true)}
        onBlur={() => window.setTimeout(() => setOpen(false), 120)}
        onChange={(event) => {
          setQuery(event.target.value);
          onChange("");
        }}
      />
      {open && (
        <div className="suggestions" role="listbox" id={`${id}-suggestions`}>
          {loading ? (
            <div className="suggestion-state">{copy.searchingLocations}</div>
          ) : results.length === 0 ? (
            <div className="suggestion-state">{copy.noLocations}</div>
          ) : results.map((location) => (
            <button
              type="button"
              className="suggestion"
              key={`${location.kind}-${location.code}`}
              onMouseDown={() => select(location)}
            >
              <strong>{location.code}</strong>
              <span>{location.name}</span>
              <small>
                {location.kind === "city" ? copy.allAirports : copy.airport}
                {location.country_code ? ` · ${location.country_code}` : ""}
              </small>
            </button>
          ))}
        </div>
      )}
    </label>
  );
}
