import { useState } from "react";
import { ArrowDownRight, ArrowRight, ArrowUpRight, CalendarDays, CircleDollarSign, CircleX, Users } from "lucide-react";
import { currency, dateLabel, initials, localDay, timeLabel, type Booking, type Config, type Metrics, type Status } from "./api";
import { Empty, StatusPill } from "./ui";

const statusColors: Record<Status, string> = {
  completed: "#6f52ed", confirmed: "#aa96fa", pending: "#f5c778", cancelled: "#f1a4b5",
};

export function Overview({ metrics, upcoming, config, days, setDays, open, showBookings }: {
  metrics: Metrics; upcoming: Booking[]; config: Config; days: number; setDays: (days: number) => void;
  open: (booking: Booking) => void; showBookings: () => void;
}) {
  const comparison = metrics.previous_bookings
    ? Math.round(100 * (metrics.bookings - metrics.previous_bookings) / metrics.previous_bookings) : null;
  const stats = [
    { title: "Total bookings", value: metrics.bookings, icon: CalendarDays, tone: "violet", footer: "vs. previous period" },
    { title: "Revenue", value: currency(metrics.revenue_cents), icon: CircleDollarSign, tone: "green", footer: "From completed appointments" },
    { title: "Customers", value: metrics.customers, icon: Users, tone: "blue", footer: "Unique customers in this period" },
    { title: "Cancellations", value: metrics.cancellations, icon: CircleX, tone: "rose", footer: `${metrics.bookings ? Math.round(100 * metrics.cancellations / metrics.bookings) : 0}% of all bookings` },
  ];
  return <>
    <div className="section-heading">
      <div><h2>Business overview</h2><p>Bookings, revenue and customer activity.</p></div>
      <select aria-label="Reporting period" value={days} onChange={(event) => setDays(Number(event.target.value))}>
        <option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option>
      </select>
    </div>
    <div className="stat-grid">
      {stats.map(({ title, value, icon: Icon, tone, footer }, index) => <div className="card stat" key={title}>
        <div className="stat-head"><span>{title}</span><span className={`stat-icon ${tone}`}><Icon size={17} /></span></div>
        <strong>{value}</strong>
        <div className="stat-foot">{index === 0 && comparison !== null && <span className={comparison >= 0 ? "positive" : "negative"}>
          {comparison >= 0 ? <ArrowUpRight size={14} /> : <ArrowDownRight size={14} />}{Math.abs(comparison)}%
        </span>}{index === 0 && comparison === null ? "In the selected period" : footer}</div>
      </div>)}
    </div>
    <div className="chart-grid">
      <RevenueChart metrics={metrics} />
      <StatusChart metrics={metrics} />
    </div>
    <section className="card table-card">
      <div className="card-heading"><div><h3>Upcoming appointments</h3><p>Your next bookings in the schedule</p></div>
        <button className="button subtle" onClick={showBookings}>View all <ArrowRight size={15} /></button></div>
      <BookingTable rows={upcoming} config={config} open={open} />
    </section>
  </>;
}

function RevenueChart({ metrics }: { metrics: Metrics }) {
  const [measure, setMeasure] = useState<"revenue_cents" | "bookings">("revenue_cents");
  const size = Math.ceil(metrics.series.length / 14);
  const data = metrics.series.reduce<{ label: string; value: number }[]>((items, point, index) => {
    if (index % size === 0) items.push({ label: dateLabel(point.day, { month: "short", day: "numeric" }), value: 0 });
    items[items.length - 1].value += point[measure];
    return items;
  }, []);
  const isMoney = measure === "revenue_cents";
  const step = isMoney ? 20000 : 4;
  const max = Math.max(step, Math.ceil(Math.max(0, ...data.map(({ value }) => value)) / step) * step);
  const format = (value: number) => isMoney ? currency(value) : Math.round(value).toString();
  return <section className="card revenue-card">
    <div className="card-heading"><div><h3>Appointment activity</h3><p>{isMoney ? "Revenue from completed appointments" : "All appointments by scheduled date"}</p></div>
      <div className="segmented" aria-label="Chart metric">
        <button aria-pressed={isMoney} onClick={() => setMeasure("revenue_cents")}>Revenue</button>
        <button aria-pressed={!isMoney} onClick={() => setMeasure("bookings")}>Bookings</button>
      </div>
    </div>
    <div className="bar-chart" aria-label={isMoney ? "Revenue over time" : "Bookings over time"}>
      <div className="chart-axis">{[1, .75, .5, .25, 0].map((part) => <span key={part}>{format(max * part)}</span>)}</div>
      <div className="plot"><div className="chart-gridlines" aria-hidden="true" />
        {data.map(({ label, value }, index) => <div className="bar-column" key={label}>
          <div className="chart-bar" tabIndex={0} aria-label={`${label}: ${format(value)}`}
            title={`${label}: ${format(value)}`} style={{ height: `max(2px, ${100 * value / max}%)` }} />
          <span className="bar-label">{index % Math.max(1, Math.ceil(data.length / 6)) === 0 ? label : ""}</span>
        </div>)}
      </div>
    </div>
  </section>;
}

function StatusChart({ metrics }: { metrics: Metrics }) {
  let cursor = 0;
  const segments = (Object.keys(statusColors) as Status[]).map((status) => {
    const start = cursor;
    const value = metrics.status[status] || 0;
    cursor += value / (metrics.bookings || 1) * 100;
    return { status, value, color: statusColors[status], stops: `${statusColors[status]} ${start}% ${cursor}%` };
  });
  const background = metrics.bookings ? `conic-gradient(${segments.map((segment) => segment.stops).join(",")})` : "#eeebf9";
  return <section className="card status-card"><div className="card-heading"><div><h3>Booking status</h3><p>Appointments by outcome</p></div></div>
    <div className="status-chart"><div className="donut" style={{ background }}>
      <div><strong>{metrics.bookings}</strong><span>Total bookings</span></div>
    </div>
    <div className="legend">{segments.map(({ status, value, color }) => <div key={status}>
      <span><i style={{ background: color }} />{status}</span><strong>{value}</strong>
    </div>)}</div></div>
  </section>;
}

export function BookingTable({ rows, config, open }: { rows: Booking[]; config: Config; open: (booking: Booking) => void }) {
  if (!rows.length) return <Empty title="No appointments found" />;
  return <div className="table-wrap"><table><thead><tr>
    <th scope="col">Customer</th><th scope="col">Service</th><th scope="col">Date &amp; time</th>
    <th scope="col">Status</th><th scope="col">Price</th><th scope="col"><span className="sr-only">Actions</span></th>
  </tr></thead><tbody>{rows.map((booking, index) => <tr key={booking.id}>
    <td><div className="customer"><span className={`avatar avatar-${index % 5}`}>{initials(booking.customer_name)}</span>
      <div><strong>{booking.customer_name}</strong><small>{booking.email}</small></div></div></td>
    <td>{booking.service_name}</td>
    <td>{dateLabel(localDay(booking.starts_at, config.timezone), { month: "short", day: "numeric" })} <span className="cell-time">{timeLabel(booking.starts_at, config.timezone)}</span></td>
    <td><StatusPill status={booking.status} /></td><td className="price">{currency(booking.price_cents)}</td>
    <td><button className="icon-button" onClick={() => open(booking)} aria-label={`Open ${booking.customer_name}'s appointment`}><ArrowRight size={16} /></button></td>
  </tr>)}</tbody></table></div>;
}
