import { pageUrl } from "./api";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  ArrowLeft, ArrowRight, Bell, CalendarDays, Clock3,
  ExternalLink, LayoutDashboard, ListChecks, LogOut, Plus, Radio, RefreshCw, Settings2, Sparkles,
} from "lucide-react";
import {
  api, authorized, calendarDate, currency, dateLabel, initials, localDay, shiftDate, timeLabel,
  type Booking, type BookingList, type Config, type Job, type Metrics, type Service,
} from "./api";
import { BookingTable, Overview } from "./overview";
import { AppointmentModal } from "./public";
import { Brand, Empty, ErrorMessage, Modal, StatusPill } from "./ui";

type Page = "Overview" | "Calendar" | "Appointments" | "Reminders" | "Settings";
const navigation = [
  { name: "Overview", icon: LayoutDashboard }, { name: "Calendar", icon: CalendarDays },
  { name: "Appointments", icon: ListChecks }, { name: "Reminders", icon: Bell }, { name: "Settings", icon: Settings2 },
] as const;
const message = (error: unknown) => error instanceof Error ? error.message : "Something went wrong.";

export function Admin({ config }: { config: Config }) {
  const [token, setToken] = useState(config.demo_admin_access ? "demo-admin" : "");
  const [loginError, setLoginError] = useState("");
  const [page, setPage] = useState<Page>("Overview");
  const [selected, setSelected] = useState<Booking | null>(null);
  const [revision, setRevision] = useState(0);
  async function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoginError("");
    const entered = String(new FormData(event.currentTarget).get("token") || "");
    try {
      await api("/admin/analytics?days=7", authorized(entered));
      setToken(entered);
    } catch (error) { setLoginError(message(error)); }
  }
  if (!token) return <main className="login"><div className="card booking-panel"><Brand /><h1>Admin access</h1>
    <form onSubmit={login}><label className="field">Access token<input type="password" name="token" autoComplete="current-password" required /></label>
      <ErrorMessage message={loginError} /><button className="button primary">Sign in <ArrowRight size={16} /></button></form>
    <a className="text-link" href={pageUrl("book")}>Open booking page</a></div></main>;
  return <div className="dashboard">
    <aside className="sidebar"><Brand /><div className="workspace"><span className="workspace-avatar">{initials(config.business_name)}</span>
      <div><strong>{config.business_name}</strong><small>Business workspace</small></div></div>
      <nav aria-label="Dashboard navigation">{navigation.map(({ name, icon: Icon }) => <button key={name}
        aria-current={page === name ? "page" : undefined} className={page === name ? "nav-link current" : "nav-link"}
        aria-label={name} onClick={() => setPage(name)}><Icon size={19} /><span>{name}</span></button>)}</nav>
      <div className="sidebar-bottom">
        <a className="nav-link" href={pageUrl("book")} aria-label="Public booking page"><ExternalLink size={18} /><span>Public booking page</span></a>
        {!config.demo && <button className="nav-link" aria-label="Sign out" onClick={() => setToken("")}><LogOut size={18} /><span>Sign out</span></button>}
        <div className="account"><span className="avatar avatar-0"><Settings2 size={17} /></span>
          <div><strong>Studio admin</strong><small>Workspace owner</small></div></div>
      </div>
    </aside>
    <div className="workspace-main">
      <header className="topbar"><strong>{page}</strong><div className="topbar-actions">
        {config.demo && <span className="mode-pill"><i />Demo mode</span>}
        <a className="button primary" href={pageUrl("book")}><Plus size={17} /><span>New booking</span></a>
      </div></header>
      <main className="main-content">
        {page === "Overview" && <OverviewPage config={config} token={token} revision={revision} open={setSelected} showBookings={() => setPage("Appointments")} />}
        {page === "Calendar" && <CalendarPage config={config} token={token} revision={revision} open={setSelected} />}
        {page === "Appointments" && <AppointmentsPage config={config} token={token} revision={revision} open={setSelected} />}
        {page === "Reminders" && <RemindersPage token={token} config={config} />}
        {page === "Settings" && <SettingsPage token={token} config={config} />}
      </main>
    </div>
    {selected && <AppointmentModal key={selected.id} booking={selected} config={config} token={token}
      close={() => setSelected(null)} refresh={() => setRevision((value) => value + 1)} />}
  </div>;
}

type CalendarProps = { config: Config; token: string; revision: number; open: (booking: Booking) => void };

function OverviewPage({ config, token, revision, open, showBookings }: CalendarProps & { showBookings: () => void }) {
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [upcoming, setUpcoming] = useState<Booking[]>([]);
  const [days, setDays] = useState(30);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    const options = authorized(token, { signal: controller.signal });
    setError("");
    Promise.all([
      api<Metrics>(`/admin/analytics?days=${days}`, options),
      api<BookingList>(`/admin/bookings?day=${config.today}&days=14&limit=70`, options),
    ]).then(([summary, list]) => {
      setMetrics(summary);
      setUpcoming(list.items.filter((item) => ["confirmed", "pending"].includes(item.status) && new Date(item.starts_at).getTime() > Date.now()).slice(0, 5));
    }).catch((failure) => { if (!controller.signal.aborted) setError(message(failure)); });
    return () => controller.abort();
  }, [config.today, token, days, revision]);
  return <>
    <section className="hero">
      <div className="hero-graphic" aria-hidden="true"><div className="orbit orbit-one" /><div className="orbit orbit-two" />
        <div className="orbit orbit-three" /><CalendarDays className="hero-calendar" size={100} strokeWidth={1.05} />
        <Sparkles className="hero-sparkle" size={28} strokeWidth={1.3} /></div>
      <div className="hero-copy"><span className="hero-label"><CalendarDays size={14} />{dateLabel(config.today, { weekday: "long", month: "long", day: "numeric" })}</span>
        <h1>Welcome to {config.business_name}</h1>
        <p>Manage your appointments and keep clients in the loop.</p></div>
      <a className="button hero-button" href={pageUrl("book")}>Open booking page <ExternalLink size={15} /></a>
    </section>
    <ErrorMessage message={error} />
    {metrics ? <Overview metrics={metrics} upcoming={upcoming} config={config} days={days} setDays={setDays}
      open={open} showBookings={showBookings} /> : !error && <p className="muted" role="status">Loading the dashboard…</p>}
  </>;
}

function CalendarPage({ config, token, revision, open }: CalendarProps) {
  const weekday = (calendarDate(config.today).getUTCDay() + 6) % 7;
  const [week, setWeek] = useState(shiftDate(config.today, -weekday));
  const [rows, setRows] = useState<Booking[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    const options = authorized(token, { signal: controller.signal });
    const load = async () => {
      const endpoint = `/admin/bookings?day=${week}&days=7&limit=100`;
      const first = await api<BookingList>(endpoint, options);
      const items = [...first.items];
      for (let offset = 100; offset < first.total; offset += 100) {
        items.push(...(await api<BookingList>(`${endpoint}&offset=${offset}`, options)).items);
      }
      setRows(items);
    };
    setError("");
    load().catch((failure) => { if (!controller.signal.aborted) setError(message(failure)); });
    return () => controller.abort();
  }, [token, revision, week]);
  return <>
    <div className="section-heading page-title"><div><h1>Calendar</h1><p>Weekly schedule · {config.timezone.replaceAll("_", " ")}</p></div>
      <div className="action-row">
        <button className="button subtle" onClick={() => setWeek(shiftDate(config.today, -weekday))}>Today</button>
        <button className="button subtle" aria-label="Previous week" onClick={() => setWeek(shiftDate(week, -7))}><ArrowLeft size={17} /></button>
        <button className="button subtle" aria-label="Next week" onClick={() => setWeek(shiftDate(week, 7))}><ArrowRight size={17} /></button>
      </div></div>
    <ErrorMessage message={error} />
    <section className="card">
      <div className="card-heading"><div><h3>{dateLabel(week, { month: "long", day: "numeric" })} – {dateLabel(shiftDate(week, 6), { month: "long", day: "numeric", year: "numeric" })}</h3>
        <p>Open an appointment to manage it.</p></div><CalendarDays size={19} /></div>
      <div className="calendar-scroll"><div className="calendar-columns">
        {Array.from({ length: 7 }, (_, index) => shiftDate(week, index)).map((day) => <div className="calendar-day" key={day}>
          <div className={`calendar-day-head ${day === config.today ? "today" : ""}`}><span>{dateLabel(day, { weekday: "short" })}</span><strong>{Number(day.slice(-2))}</strong></div>
          {rows.filter((booking) => localDay(booking.starts_at, config.timezone) === day).map((booking) =>
            <button key={booking.id} className={`calendar-event event-${booking.status}`} onClick={() => open(booking)}>
              <span>{timeLabel(booking.starts_at, config.timezone)}</span><strong>{booking.customer_name}</strong>
              <small>{booking.service_name}</small></button>)}
        </div>)}
      </div></div>
    </section>
  </>;
}

function AppointmentsPage({ config, token, revision, open }: CalendarProps) {
  const [range, setRange] = useState("upcoming");
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const [rows, setRows] = useState<BookingList>({ items: [], total: 0 });
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    const day = range === "history" ? shiftDate(config.today, -89) : config.today;
    api<BookingList>(`/admin/bookings?day=${day}&days=90&limit=15&offset=${offset}${status ? `&status=${status}` : ""}`,
      authorized(token, { signal: controller.signal })).then(setRows).catch((failure) => {
      if (!controller.signal.aborted) setError(message(failure));
    });
    return () => controller.abort();
  }, [range, status, config.today, token, revision, offset]);
  return <>
    <div className="section-heading page-title"><div><h1>Appointments</h1><p>Confirm bookings, move appointments and record outcomes.</p></div>
      <div className="action-row">
        <select aria-label="Appointment date range" value={range} onChange={(event) => { setRange(event.target.value); setOffset(0); }}>
          <option value="upcoming">Next 90 days</option><option value="history">Past 90 days</option></select>
        <select aria-label="Appointment status" value={status} onChange={(event) => { setStatus(event.target.value); setOffset(0); }}>
          <option value="">All statuses</option><option value="pending">Pending</option><option value="confirmed">Confirmed</option>
          <option value="completed">Completed</option><option value="cancelled">Cancelled</option></select>
      </div></div>
    <ErrorMessage message={error} />
    <div className="card table-card"><BookingTable rows={rows.items} config={config} open={open} />
      <div className="table-pagination"><span>{rows.total ? `${offset + 1}–${Math.min(rows.total, offset + 15)} of ${rows.total}` : "0 appointments"}</span><div className="action-row">
        <button className="button subtle" disabled={!offset} onClick={() => setOffset(offset - 15)}>Previous</button>
        <button className="button subtle" disabled={offset + 15 >= rows.total} onClick={() => setOffset(offset + 15)}>Next</button>
      </div></div>
    </div>
  </>;
}

const deliveryNames: Record<string, string> = { reminder_24h: "24-hour reminder", reminder_1h: "1-hour reminder", review: "Review request", calendar: "Calendar sync" };

function RemindersPage({ token, config }: { token: string; config: Config }) {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [working, setWorking] = useState(false);
  const refresh = useCallback(async () => {
    setError("");
    try { setJobs(await api<Job[]>("/admin/jobs", authorized(token))); }
    catch (failure) { setError(message(failure)); }
  }, [token]);
  useEffect(() => { void refresh(); }, [refresh]);
  async function dispatch() {
    setWorking(true); setError(""); setNotice("");
    try {
      await api("/admin/dispatch", authorized(token, { method: "POST" }));
      setNotice("Due jobs were queued for processing. Refresh to see delivery results.");
    } catch (failure) { setError(message(failure)); }
    finally { setWorking(false); }
  }
  return <>
    <div className="section-heading page-title"><div><h1>Reminders</h1><p>Track Telegram, WhatsApp and Google Calendar jobs.</p></div>
      <div className="action-row"><button className="button subtle" onClick={refresh}><RefreshCw size={16} />Refresh</button>
        <button className="button primary" onClick={dispatch} disabled={working}><Radio size={16} />Run due jobs</button></div>
    </div>
    {config.demo && <div className="info-banner"><Radio size={17} />Provider calls are simulated in demo mode.</div>}
    <ErrorMessage message={error} />{notice && <p role="status" className="info-banner">{notice}</p>}
    <div className="card table-card">{jobs.length ? <div className="table-wrap"><table><thead><tr>
      <th>Job</th><th>Channel</th><th>Due</th><th>Status</th><th>Attempts</th><th>Detail</th>
    </tr></thead><tbody>{jobs.map((job) => <tr key={job.id}>
      <td><strong>{deliveryNames[job.kind]}</strong></td><td className="capitalize">{job.channel}</td>
      <td>{dateLabel(localDay(job.due_at, config.timezone), { month: "short", day: "numeric" })} {timeLabel(job.due_at, config.timezone)}</td>
      <td><StatusPill status={job.status} /></td><td>{job.attempts}</td><td>{job.detail || "—"}</td></tr>)}</tbody></table></div>
      : <Empty title="No delivery jobs yet" />}</div>
  </>;
}

function SettingsPage({ token, config }: { token: string; config: Config }) {
  const [services, setServices] = useState<Service[]>([]);
  const [edit, setEdit] = useState<Service | "new" | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Service[]>("/admin/services", authorized(token)).then(setServices).catch((failure) => setError(message(failure)));
  }, [token]);
  const integrations = [
    { name: "Telegram", connected: config.telegram, description: "Customers connect the bot from their private appointment link." },
    { name: "WhatsApp", connected: config.whatsapp, description: "Approved message templates are sent to opted-in customers." },
    { name: "Google Calendar", connected: config.google, description: "Appointment changes sync to your shared business calendar." },
  ];
  return <>
    <div className="section-heading page-title"><div><h1>Settings</h1><p>Manage your services and check integration status.</p></div></div>
    <ErrorMessage message={error} />
    <div className="settings-grid">
      <section className="card settings-card"><h3>Business hours</h3><p><Clock3 size={17} /> Monday–Saturday · 9:00 AM–6:00 PM</p>
        <p><CalendarDays size={17} /> {config.timezone.replaceAll("_", " ")}</p></section>
      <section className="card settings-card"><h3>Integrations</h3>{integrations.map((item) => <div className="integration-row" key={item.name}>
        <div><strong>{item.name}</strong><small>{item.description}</small></div>
        <StatusPill status={item.connected ? config.demo ? "simulated" : "connected" : "disabled"} /></div>)}</section>
    </div>
    <section className="card table-card"><div className="card-heading"><div><h3>Service catalogue</h3><p>Publish services, set prices and assign providers.</p></div>
      <button className="button primary" onClick={() => setEdit("new")}><Plus size={16} />Add service</button></div>
      {services.length ? <div className="table-wrap"><table><thead><tr><th>Service</th><th>Provider</th><th>Duration</th><th>Price</th><th>Status</th><th>Actions</th></tr></thead>
        <tbody>{services.map((service) => <tr key={service.id}><td><strong>{service.name}</strong></td><td>{service.resource}</td>
          <td>{service.duration} min</td><td>{currency(service.price_cents)}</td><td><StatusPill status={service.active ? "active" : "disabled"} /></td>
          <td><button className="button subtle" onClick={() => setEdit(service)}>Edit</button></td></tr>)}</tbody></table></div>
        : <Empty title="Add a service to accept bookings" />}
    </section>
    {edit && <ServiceEditor token={token} edit={edit} close={() => setEdit(null)} save={(service) => {
      setServices((current) => [...current.filter((item) => item.id !== service.id), service].sort((a, b) => a.name.localeCompare(b.name)));
      setEdit(null);
    }} />}
  </>;
}

function ServiceEditor({ token, edit, close, save }: {
  token: string; edit: Service | "new"; close: () => void; save: (service: Service) => void;
}) {
  const service = edit === "new" ? null : edit;
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const values = { active: form.get("active") === "on", price_cents: Math.round(Number(form.get("price")) * 100) };
    const body = service ? values : {
      ...values, id: form.get("id"), name: form.get("name"), description: form.get("description"),
      resource: form.get("resource"), category: form.get("category"), duration: Number(form.get("duration")), color: "lavender",
    };
    setBusy(true); setError("");
    try { save(await api<Service>(`/admin/services${service ? `/${service.id}` : ""}`, authorized(token, {
      method: service ? "PATCH" : "POST", body: JSON.stringify(body),
    }))); } catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }
  return <Modal title={service ? "Edit service" : "Add service"} close={close}>
    <form className="booking-form" onSubmit={submit}>
      {!service && <>
        <label className="field">Name<input name="name" required minLength={2} maxLength={100} /></label>
        <label className="field">Identifier<input name="id" placeholder="first-consultation" required pattern={"[a-z0-9][a-z0-9\\-]{1,39}"} /></label>
        <label className="field">Description<input name="description" required minLength={2} maxLength={240} /></label>
        <label className="field">Category<input name="category" required minLength={2} maxLength={50} /></label>
        <label className="field">Provider or resource<input name="resource" required maxLength={60} />
          <span className="hint">Use the same exact name for services that share a calendar.</span></label>
        <label className="field">Duration<select name="duration" defaultValue="60">{Array.from({ length: 12 }, (_, i) => 15 * (i + 1)).map((duration) =>
          <option key={duration} value={duration}>{duration} minutes</option>)}</select></label>
      </>}
      <label className="field">Price (USD)<input name="price" type="number" required step="0.01" min={0} max={100000} defaultValue={(service?.price_cents || 0) / 100} /></label>
      <label className="checkbox"><input type="checkbox" name="active" defaultChecked={service?.active ?? true} />Accept bookings for this service</label>
      <ErrorMessage message={error} /><button className="button primary" disabled={busy}>Save service</button>
    </form>
  </Modal>;
}
