/// <reference types="vite/client" />
export const preview = import.meta.env.MODE === "pages";
export function pageUrl(page: string) {
  if (!preview) return "/" + page;
  return import.meta.env.BASE_URL + (page ? "?page=" + page : "");
}

export type Status = "pending" | "confirmed" | "completed" | "cancelled";
export type Config = {
  business_name: string;
  timezone: string;
  today: string;
  demo: boolean;
  demo_admin_access: boolean;
  telegram: boolean;
  whatsapp: boolean;
  google: boolean;
};
export type Service = {
  id: string;
  name: string;
  description: string;
  category: string;
  resource: string;
  duration: number;
  price_cents: number;
  color: string;
  active: boolean;
};
export type Booking = {
  id: string;
  service_id: string;
  service_name: string;
  resource: string;
  customer_name: string;
  email: string;
  phone: string | null;
  starts_at: string;
  ends_at: string;
  status: Status;
  price_cents: number;
  token?: string;
  telegram_opt_in: boolean;
  whatsapp_opt_in: boolean;
  telegram_link?: string;
  telegram_connected?: boolean;
};
export type Metrics = {
  bookings: number;
  revenue_cents: number;
  cancellations: number;
  customers: number;
  previous_bookings: number;
  status: Partial<Record<Status, number>>;
  series: { day: string; revenue_cents: number; bookings: number }[];
};
export type Job = {
  id: number;
  booking_id: string;
  kind: string;
  channel: string;
  status: string;
  due_at: string;
  attempts: number;
  sent_at: string | null;
  detail: string | null;
};
export type BookingList = { items: Booking[]; total: number };

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  if (preview) {
    const { simulate } = await import("./preview");
    return simulate(path, options) as T;
  }
  const response = await fetch(`/api${path}`, {
    ...options,
    headers: { "Content-Type": "application/json", ...options.headers },
    cache: "no-store",
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof body.detail === "string" ? body.detail : body.detail?.[0]?.msg;
    throw new Error(detail || (response.status === 429 ? "Too many requests. Try again shortly." : "Unable to complete this request."));
  }
  return body as T;
}

export function authorized(token: string, options: RequestInit = {}): RequestInit {
  return { ...options, headers: { ...options.headers, Authorization: `Bearer ${token}` } };
}

export const currency = (cents: number) => new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", maximumFractionDigits: cents % 100 ? 2 : 0,
}).format(cents / 100);
export const calendarDate = (day: string) => new Date(`${day}T12:00:00Z`);
export const dayKey = (day: Date) => day.toISOString().slice(0, 10);
export function shiftDate(day: string, offset: number) {
  const result = calendarDate(day);
  result.setUTCDate(result.getUTCDate() + offset);
  return dayKey(result);
}
export function localDay(timestamp: string, tz: string) {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(new Date(timestamp));
  const find = (type: string) => parts.find((part) => part.type === type)?.value;
  return `${find("year")}-${find("month")}-${find("day")}`;
}
export const dateLabel = (day: string, options: Intl.DateTimeFormatOptions) =>
  calendarDate(day).toLocaleDateString("en-US", { ...options, timeZone: "UTC" });
export const timeLabel = (utc: string, timeZone: string) => new Date(utc).toLocaleTimeString(
  "en-US", { hour: "numeric", minute: "2-digit", timeZone },
);
export const initials = (name: string) => name.split(/\s+/).slice(0, 2).map((item) => item[0]).join("").toUpperCase();
