export type Language = "ru" | "en";
export type Currency = "RUB" | "USD" | "EUR";
export type NotificationFrequency = "instant" | "daily";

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
  origin_name: string | null;
  destination_name: string | null;
  range_from: string;
  range_to: string;
  return_from: string | null;
  return_to: string | null;
  direct: boolean;
  max_transfers: number | null;
  weekend_only: boolean;
  max_price: number | null;
  currency: Currency;
  notification_frequency: NotificationFrequency;
  min_drop_percent: number;
  min_drop_amount: number;
  active: boolean;
  current_price: number | null;
  current_departure_at: string | null;
  current_return_at: string | null;
  current_airline: string | null;
  current_transfers: number | null;
  current_duration_minutes: number | null;
  current_deeplink: string | null;
  last_notified_price: number | null;
  last_notified_at: string | null;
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
  return_from: string | null;
  return_to: string | null;
  direct: boolean;
  max_transfers: number | null;
  weekend_only: boolean;
  max_price: number | null;
  currency: Currency;
  notification_frequency: NotificationFrequency;
  min_drop_percent: number;
  min_drop_amount: number;
  active?: boolean;
}

export interface Location {
  code: string;
  name: string;
  kind: "city" | "airport";
  country_code: string | null;
}

export interface PriceSnapshot {
  id: number;
  price: number;
  currency: Currency;
  departure_at: string;
  return_at: string | null;
  transfers: number;
  airline: string | null;
  duration_minutes: number | null;
  deeplink: string | null;
  observed_at: string;
}
