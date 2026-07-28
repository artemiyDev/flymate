export type Language = "ru" | "en";
export type Currency = "RUB" | "USD" | "EUR";

export interface User {
  user_id: number;
  username: string | null;
  first_name: string | null;
  last_name: string | null;
  language: Language;
  is_premium: boolean;
  plan: string;
  notifications_enabled: boolean;
  subs_active_cnt: number;
}

export interface Subscription {
  id: number;
  origin: string;
  destination: string;
  range_from: string;
  range_to: string;
  direct: boolean;
  max_price: number | null;
  currency: Currency;
  active: boolean;
  last_checked_at: string | null;
  next_check_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface SubscriptionPayload {
  origin: string;
  destination: string;
  range_from: string;
  range_to: string;
  direct: boolean;
  max_price: number | null;
  currency: Currency;
  active?: boolean;
}

export interface Location {
  code: string;
  name: string;
  kind: "city" | "airport";
  country_code: string | null;
}

export interface ParsedFlightRequest {
  origin: string;
  destination: string;
  range_from: string;
  range_to: string;
  currency: Currency | null;
  max_price: number | null;
  direct: boolean | null;
}
