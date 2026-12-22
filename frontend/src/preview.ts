import { calendarDate, localDay, shiftDate, type Booking, type Job, type Service, type Metrics } from "./api";
import sample from "./sample.json";

const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
const today = localDay(new Date().toISOString(), zone);
const key = "slotwise.preview.v1";
const minute = 60000;
type Store = { services: Service[]; bookings: Booking[]; jobs: Job[] };

function schedule(state: Store, row: Booking) {
  const now = Date.now();
  for (const job of state.jobs) {
    if (job.booking_id === row.id && job.status === "queued") {
      job.status = "skipped";
      job.detail = "Booking changed";
    }
  }
  function add(kind: string, channel: string, due: number) {
    state.jobs.unshift({
      id: (state.jobs[0]?.id || 0) + 1, booking_id: row.id, kind, channel,
      due_at: new Date(due).toISOString(), status: "queued", attempts: 0, sent_at: null, detail: null,
    });
  }
  add("calendar", "google", now);
  if (row.status === "cancelled") return;
  const channels = [];
  if (row.telegram_opt_in) channels.push("telegram");
  if (row.whatsapp_opt_in) channels.push("whatsapp");
  for (const channel of channels) {
    if (row.status === "completed") add("review", channel, now + 30 * minute);
    else for (const hours of [24, 1]) {
      const due = Date.parse(row.starts_at) - hours * 60 * minute;
      if (due >= now) add("reminder_" + hours + "h", channel, due);
    }
  }
}

function seed(): Store {
  const state: Store = { services: structuredClone(sample.services), bookings: [], jobs: [] };
  for (let offset = -179; offset <= 14; offset++) {
    const day = shiftDate(today, offset);
    if (calendarDate(day).getUTCDay() === 0) continue;
    for (let i = 0; i < 3 + Math.abs(offset % 3); i++) {
      const service = state.services[(offset + 180 + i) % state.services.length];
      const name = sample.clients[Math.abs(offset * 7 + i * 3) % sample.clients.length];
      const start = new Date(day + "T09:30:00").getTime() + i * 75 * minute;
      const end = start + service.duration * minute;
      const row: Booking = {
        id: crypto.randomUUID(), service_id: service.id, service_name: service.name,
        customer_name: name, email: name.toLowerCase().replace(" ", ".") + "@example.com", phone: null,
        resource: service.resource, price_cents: service.price_cents,
        starts_at: new Date(start).toISOString(), ends_at: new Date(end).toISOString(),
        status: (offset + i * 3) % 13 === 0 ? "cancelled" : end <= Date.now() ? "completed" :
          (offset + i) % 4 === 0 ? "pending" : "confirmed",
        telegram_opt_in: i % 2 === 0, whatsapp_opt_in: i % 2 === 1,
      };
      state.bookings.push(row);
      if (offset >= 0 && row.status !== "completed") schedule(state, row);
    }
  }
  return state;
}

function slots(state: Store, service: Service, day: string, exclude?: string) {
  const available: string[] = [];
  if (day < today || day > shiftDate(today, 90) || !calendarDate(day).getUTCDay()) return available;
  const opening = Date.parse(day + "T09:00:00");
  const busy = state.bookings.filter(row => row.id !== exclude && row.status !== "cancelled" && row.resource === service.resource);
  for (let minutes = 0; minutes + service.duration <= 540; minutes += 15) {
    const start = opening + minutes * minute;
    const end = start + service.duration * minute;
    if (start > Date.now() && !busy.some(row => Date.parse(row.starts_at) < end && Date.parse(row.ends_at) > start)) {
      available.push(new Date(start).toISOString());
    }
  }
  return available;
}

function report(rows: Booking[], days: number): Metrics {
  const first = shiftDate(today, 1 - days);
  const previous = shiftDate(first, -days);
  const series = Array.from({length: days}, (_, i) => ({
    day: shiftDate(first, i), bookings: 0, revenue_cents: 0,
  }));
  const status: Metrics["status"] = {};
  const customers = new Set<string>();
  let previous_bookings = 0;
  for (const row of rows) {
    const day = localDay(row.starts_at, zone);
    if (day >= previous && day < first) previous_bookings++;
    const point = series.find(item => item.day === day);
    if (!point) continue;
    point.bookings++;
    if (row.status === "completed") point.revenue_cents += row.price_cents;
    status[row.status] = (status[row.status] || 0) + 1;
    customers.add(row.email.toLowerCase());
  }
  return {
    series, status, previous_bookings, customers: customers.size, cancellations: status.cancelled || 0,
    bookings: series.reduce((sum, item) => sum + item.bookings, 0),
    revenue_cents: series.reduce((sum, item) => sum + item.revenue_cents, 0),
  };
}

export function simulate(path: string, options: RequestInit) {
  const { pathname, searchParams: query } = new URL(path, location.origin);
  const saved = localStorage.getItem(key);
  const state: Store = saved ? JSON.parse(saved) : seed();
  const body = options.body ? JSON.parse(String(options.body)) : null;
  const day = query.get("day") || today;
  const days = Number(query.get("days") || 30);
  function save() {
    for (const job of state.jobs) {
      if (job.status === "queued" && Date.parse(job.due_at) <= Date.now()) {
        job.status = "sent";
        job.attempts = 1;
        job.sent_at = new Date().toISOString();
        job.detail = "Simulated delivery";
      }
    }
    localStorage.setItem(key, JSON.stringify(state));
  }
  if (!saved || state.jobs.some(job => job.status === "queued" && Date.parse(job.due_at) <= Date.now())) save();
  switch (pathname) {
    case "/config": return { business_name: "Bloom Studio", timezone: zone, today, demo: true,
      demo_admin_access: true, telegram: true, whatsapp: true, google: true };
    case "/services": return state.services.filter(item => item.active);
    case "/admin/jobs": return state.jobs.slice(0, 50);
    case "/admin/dispatch": save(); return { accepted: true };
    case "/admin/analytics": return report(state.bookings, days);
    case "/admin/bookings": {
      const end = shiftDate(day, days);
      const offset = Number(query.get("offset"));
      const status = query.get("status");
      const rows = state.bookings.filter(row => {
        const date = localDay(row.starts_at, zone);
        return date >= day && date < end && (!status || row.status === status);
      }).sort((a, b) => a.starts_at.localeCompare(b.starts_at));
      return { items: rows.slice(offset, offset + Number(query.get("limit") || 50)), total: rows.length };
    }
    case "/admin/services":
      if (!body) return state.services;
      if (state.services.some(item => item.id === body.id)) throw Error("Choose a unique identifier.");
      state.services.push(body);
      save();
      return body;
  }

  const id = pathname.split("/")[3];
  if (pathname.startsWith("/admin/services/")) {
    const service = state.services.find(item => item.id === id);
    if (!service) throw Error("Service unavailable.");
    Object.assign(service, body);
    save();
    return service;
  }

  const token = new Headers(options.headers).get("X-Booking-Token");
  const existing = state.bookings.find(row => token ? row.token === token : row.id === id);
  const serviceId = existing?.service_id || query.get("service_id") || body?.service_id;
  const service = state.services.find(item => item.id === serviceId);
  if (!service || (!existing && !service.active)) throw Error("This booking or service is unavailable in this browser.");
  if (pathname.endsWith("/slots")) return { slots: slots(state, service, day, existing?.id) };
  if (pathname === "/bookings" || body?.action === "reschedule") {
    const start = body.starts_at;
    if (!slots(state, service, localDay(start, zone), existing?.id).includes(start)) throw Error("Choose an available time.");
    const booking: Booking = existing || {
      ...body, id: crypto.randomUUID(), token: crypto.randomUUID(), service_name: service.name,
      resource: service.resource, price_cents: service.price_cents,
    };
    booking.status = "pending";
    booking.starts_at = start;
    booking.ends_at = new Date(Date.parse(start) + service.duration * minute).toISOString();
    if (!existing) state.bookings.push(booking);
    schedule(state, booking);
    save();
    return booking;
  }
  if (!existing) throw Error("Open this demo link in the browser where you booked.");
  if (body) {
    if (body.action === "confirm") existing.status = "confirmed";
    else {
      existing.status = body.action === "complete" ? "completed" : "cancelled";
      schedule(state, existing);
    }
    save();
  }
  return existing;
}
