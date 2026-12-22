import { pageUrl } from "./api";
import { useEffect, useRef, type ReactNode } from "react";
import { CalendarCheck2, CalendarDays, X } from "lucide-react";
import { dateLabel, timeLabel, type Booking } from "./api";

export function Brand() {
  return <a className="brand" href={pageUrl("")} aria-label="Slotwise home">
    <span className="brand-icon"><CalendarCheck2 size={20} strokeWidth={2.4} /></span>
    <span>slotwise<span className="brand-dot">.</span></span>
  </a>;
}

export function StatusPill({ status }: { status: string }) {
  return <span className={`status status-${status}`}><i />{status}</span>;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="empty"><span><CalendarDays size={23} /></span><strong>{title}</strong>{children}</div>;
}

export function Modal({ title, children, close }: { title: string; children: ReactNode; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
  }, []);
  return <dialog ref={ref} className="modal" onCancel={close} aria-labelledby="dialog-title">
    <div className="modal-title"><h2 id="dialog-title">{title}</h2><button className="icon-button" onClick={close} aria-label="Close"><X size={19} /></button></div>
    {children}
  </dialog>;
}

export function ErrorMessage({ message }: { message: string }) {
  return message ? <p className="error" role="alert">{message}</p> : null;
}

export function BookingDate({ booking, tz }: { booking: Booking; tz: string }) {
  const date = new Date(booking.starts_at);
  return <>{date.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: tz })} · {timeLabel(booking.starts_at, tz)}</>;
}

export function DateField({ date, change, today }: { date: string; change: (value: string) => void; today: string }) {
  return <label className="field">Date
    <input type="date" aria-label="Date" value={date} min={today} onChange={(event) => change(event.target.value)} required />
    <span className="hint">{date && dateLabel(date, { weekday: "long", month: "long", day: "numeric" })}</span>
  </label>;
}
