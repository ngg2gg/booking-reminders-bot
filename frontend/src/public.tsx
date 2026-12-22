import { pageUrl, preview, calendarDate } from "./api";
import { useEffect, useState, type FormEvent } from "react";
import { ArrowLeft, ArrowRight, CalendarDays, Check, Clock3, Globe2, Send } from "lucide-react";
import { api, authorized, currency, shiftDate, timeLabel, type Booking, type Config, type Service } from "./api";
import { BookingDate, Brand, DateField, Empty, ErrorMessage, Modal, StatusPill } from "./ui";

const readError = (error: unknown) => error instanceof Error ? error.message : "Something went wrong. Try again.";

export function SlotPicker({ config, day, changeDay, start, changeStart, endpoint, headers }: {
  config: Config; day: string; changeDay: (value: string) => void; start: string;
  changeStart: (value: string) => void; endpoint: string; headers?: Record<string, string>;
}) {
  const [slots, setSlots] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const headerKey = JSON.stringify(headers || {});
  useEffect(() => {
    setSlots([]);
    setError("");
    if (!day || !endpoint) return;
    const controller = new AbortController();
    setLoading(true);
    api<{ slots: string[] }>(`${endpoint}${endpoint.includes("?") ? "&" : "?"}day=${day}`, {
      headers: JSON.parse(headerKey), signal: controller.signal,
    }).then((result) => setSlots(result.slots)).catch((failure) => {
      if (!controller.signal.aborted) setError(readError(failure));
    }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [day, endpoint, headerKey]);
  return <div className="slot-picker">
    <div className="slot-heading"><DateField date={day} change={(value) => { changeStart(""); changeDay(value); }} today={config.today} />
      <span className="timezone"><Globe2 size={14} />{config.timezone.replaceAll("_", " ")}</span></div>
    <ErrorMessage message={error} />
    {loading ? <p className="muted" role="status">Checking availability…</p> : slots.length
      ? <div className="slot-grid" aria-label="Available times">{slots.map((value) => <button type="button" key={value}
        aria-pressed={start === value} className={start === value ? "slot selected" : "slot"}
        onClick={() => changeStart(value)}>{timeLabel(value, config.timezone)}</button>)}</div>
      : <p className="muted">{day && !error ? "No times available. Try another date." : "Choose a date to see available times."}</p>}
  </div>;
}

export function PublicShell({ config, children }: { config: Config; children: React.ReactNode }) {
  return <div className="public-shell"><header className="public-header"><Brand />
    <div className="flex items-center gap-4">{config.demo && <span className="mode-pill"><i />Demo mode</span>}
      <a className="button subtle" href={pageUrl("")}><ArrowLeft size={15} /> Admin dashboard</a></div>
  </header>{children}</div>;
}

export function Book({ config }: { config: Config }) {
  const [services, setServices] = useState<Service[]>([]);
  const [selected, setSelected] = useState<Service | null>(null);
  const [day, setDay] = useState(() => {
    if (!preview) return config.today;
    const day = shiftDate(config.today, 2);
    return calendarDate(day).getUTCDay() === 0 ? shiftDate(day, 1) : day;
  });
  const [start, setStart] = useState("");
  const [whatsapp, setWhatsapp] = useState(false);
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Service[]>("/services").then(setServices).catch((failure) => setError(readError(failure))).finally(() => setReady(true));
  }, []);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected || !start || busy) return;
    const form = new FormData(event.currentTarget);
    setBusy(true); setError("");
    try {
      const booking = await api<Booking>("/bookings", { method: "POST", body: JSON.stringify({
        service_id: selected.id, starts_at: start, customer_name: form.get("name"), email: form.get("email"),
        phone: form.get("phone") || null, whatsapp_opt_in: whatsapp, telegram_opt_in: form.get("telegram") === "on",
      }) });
      window.location.assign(pageUrl("manage") + "#" + booking.token);
    } catch (failure) {
      setError(readError(failure)); setBusy(false);
    }
  }
  return <PublicShell config={config}><main className="public-main">
    <section className="public-hero">
      <span className="hero-label"><CalendarDays size={15} />{config.business_name}</span>
      <h1>Book an appointment</h1>
      <p>{preview ? "Use sample details. Bookings stay in this browser and messages are simulated." : "Choose a service and time that work for you."}</p>
    </section>
    <ErrorMessage message={!selected ? error : ""} />
    <div className="public-grid">
      <section className="card booking-panel">
        <h2>Choose a service</h2>
        {!ready && <p className="muted" role="status">Loading services…</p>}
        {ready && !services.length && !error && <Empty title="No services are available yet" />}
        <div className="service-list">{services.map((service) => <button type="button" key={service.id}
          className={`service-option ${selected?.id === service.id ? "selected" : ""}`} aria-pressed={selected?.id === service.id}
          onClick={() => { setSelected(service); setStart(""); setError(""); }}>
          <span className={`service-dot ${service.color}`} />
          <span><strong>{service.name}</strong><small>{service.description}</small><span className="service-meta"><Clock3 size={13} /> {service.duration} min</span></span>
          <b>{currency(service.price_cents)}</b>
        </button>)}</div>
      </section>
      <section className="card booking-panel">
        <h2>Choose a time</h2>
        {selected ? <form onSubmit={submit}>
          <SlotPicker config={config} day={day} changeDay={setDay} start={start} changeStart={setStart}
            endpoint={`/slots?service_id=${selected.id}`} />
          {start && <div className="booking-form"><h2>Your details</h2>
            <label className="field">Full name<input name="name" autoComplete="name" minLength={2} maxLength={100} required /></label>
            <label className="field">Email<input name="email" type="email" autoComplete="email" maxLength={254} required /></label>
            {config.telegram && <label className="checkbox"><input type="checkbox" name="telegram" /> Send me reminders and a review request on Telegram</label>}
            {config.whatsapp && <label className="checkbox"><input type="checkbox" checked={whatsapp}
              onChange={(event) => setWhatsapp(event.target.checked)} /> Send me reminders and a review request on WhatsApp</label>}
            {whatsapp && <label className="field">WhatsApp number<input name="phone" type="tel" autoComplete="tel" placeholder="+12025550123"
              title="International number beginning with +" pattern={"\\+[1-9][0-9]{7,14}"} required /></label>}
            <ErrorMessage message={error} />
            <button type="submit" className="button primary" disabled={busy}>{busy ? "Booking…" : "Book appointment"}<ArrowRight size={16} /></button>
          </div>}
        </form> : <Empty title="Select a service to see available times" />}
      </section>
    </div>
  </main></PublicShell>;
}

export function BookingActions({ config, booking, adminToken, onChange }: {
  config: Config; booking: Booking; adminToken?: string; onChange: (booking: Booking) => void;
}) {
  const [mode, setMode] = useState<"reschedule" | "cancel" | null>(null);
  const [day, setDay] = useState(config.today);
  const [start, setStart] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const manageHeaders = { "X-Booking-Token": booking.token || "" };
  const open = ["pending", "confirmed"].includes(booking.status);
  const future = new Date(booking.starts_at).getTime() > Date.now();
  const endpoint = adminToken ? `/admin/bookings/${booking.id}` : "/manage";
  async function action(actionName: string) {
    setBusy(true); setError("");
    const options = { method: "POST", body: JSON.stringify({ action: actionName, starts_at: start || null }) };
    try {
      onChange(await api<Booking>(endpoint, adminToken ? authorized(adminToken, options) : { ...options, headers: manageHeaders }));
      setMode(null); setStart("");
    } catch (failure) { setError(readError(failure)); }
    finally { setBusy(false); }
  }
  if (!open) return null;
  return <div className="booking-actions">
    <ErrorMessage message={error} />
    {mode === "reschedule" && <SlotPicker config={config} day={day} changeDay={setDay} start={start} changeStart={setStart}
      endpoint={`${endpoint}/slots`} headers={adminToken ? { Authorization: `Bearer ${adminToken}` } : manageHeaders} />}
    {mode === "cancel" && <p className="muted">Cancel this appointment? The time will become available for someone else.</p>}
    <div className="action-row">
      {mode === "reschedule" && <button className="button primary" disabled={busy || !start} onClick={() => action("reschedule")}>Save new time</button>}
      {mode === "cancel" && <button className="button danger" disabled={busy} onClick={() => action("cancel")}>Cancel appointment</button>}
      {mode && <button className="button subtle" disabled={busy} onClick={() => { setMode(null); setError(""); }}>Back</button>}
      {!mode && <>
        {future && booking.status === "pending" && <button className="button primary" disabled={busy} onClick={() => action("confirm")}><Check size={16} />Confirm</button>}
        {adminToken && new Date(booking.ends_at).getTime() <= Date.now() && <button className="button primary" disabled={busy}
          onClick={() => action("complete")}><Check size={16} />Mark completed</button>}
        {future && <button className="button subtle" disabled={busy} onClick={() => { setDay(shiftDate(config.today, 1)); setMode("reschedule"); }}>Reschedule</button>}
        {(future || adminToken) && <button className="button subtle" disabled={busy} onClick={() => setMode("cancel")}>Cancel</button>}
      </>}
    </div>
  </div>;
}

export function BookingDetails({ config, booking }: { config: Config; booking: Booking }) {
  return <><div className="detail-title"><h3>{booking.service_name}</h3><StatusPill status={booking.status} /></div>
    <dl className="details"><div><dt>Customer</dt><dd>{booking.customer_name}</dd></div><div><dt>Email</dt><dd>{booking.email}</dd></div>
      <div><dt>Appointment</dt><dd><BookingDate booking={booking} tz={config.timezone} /></dd></div>
      <div><dt>Provider</dt><dd>{booking.resource}</dd></div><div><dt>Price</dt><dd>{currency(booking.price_cents)}</dd></div>
      <div><dt>Reminders</dt><dd>{[booking.telegram_opt_in && "Telegram", booking.whatsapp_opt_in && "WhatsApp"].filter(Boolean).join(", ") || "No channels selected"}</dd></div>
    </dl></>;
}

export function Manage({ config }: { config: Config }) {
  const [booking, setBooking] = useState<Booking | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  const token = window.location.hash.slice(1);
  useEffect(() => {
    if (!token) { setError("Open the private link provided when you booked."); return; }
    api<Booking>("/manage", { headers: { "X-Booking-Token": token } }).then(setBooking).catch((failure) => setError(readError(failure)));
  }, [token]);
  return <PublicShell config={config}><main className="manage-main">
    <div className="public-hero"><span className="hero-label"><CalendarDays size={15} />{config.business_name}</span>
      <h1>Your appointment</h1><p>{preview ? "This demo link works in this browser only." : "Keep this private link to manage your booking."}</p></div>
    <section className="card booking-panel"><ErrorMessage message={error} />
      {booking ? <>
        <BookingDetails booking={booking} config={config} />
        <BookingActions booking={booking} config={config} onChange={setBooking} />
        <div className="action-row manage-links">
          {booking.telegram_link && <a className="button subtle" href={booking.telegram_link} target="_blank" rel="noreferrer"><Send size={15} /> Connect Telegram</a>}
          <button className="button subtle" onClick={async () => {
            try { await navigator.clipboard.writeText(window.location.href); setCopied(true); }
            catch { setError("Copy the private link from your browser address bar."); }
          }}>{copied ? "Link copied" : "Copy private link"}</button>
          <a className="button subtle" href={pageUrl("book")}>Book another</a>
        </div>
      </> : !error && <p className="muted" role="status">Loading your appointment…</p>}
    </section>
  </main></PublicShell>;
}

export function AppointmentModal({ booking, config, token, close, refresh }: {
  booking: Booking; config: Config; token: string; close: () => void; refresh: () => void;
}) {
  const [current, setCurrent] = useState(booking);
  return <Modal title="Appointment details" close={close}>
    <BookingDetails config={config} booking={current} />
    <BookingActions config={config} booking={current} adminToken={token} onChange={(changed) => { setCurrent(changed); refresh(); }} />
  </Modal>;
}
