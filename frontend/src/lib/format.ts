const TZ = "Africa/Tripoli";

/** تاريخ ISO (yyyy-mm-dd) يُعرض كما هو: لا تحويل منطقة زمنية للتواريخ المجردة. */
export function fmtDate(d: string | null | undefined): string {
  return d ? d.slice(0, 10) : "—";
}

/** وقت بتوقيت طرابلس، بأرقام لاتينية لتطابق المستندات. */
export function fmtDateTime(d: string | null | undefined): string {
  if (!d) return "—";
  const dt = new Date(d);
  if (Number.isNaN(dt.getTime())) return d;
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
  }).formatToParts(dt);
  const g = (t: string) => parts.find((p) => p.type === t)?.value ?? "";
  return `${g("year")}-${g("month")}-${g("day")} ${g("hour")}:${g("minute")}`;
}

export function fmtSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} بايت`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} ك.ب`;
  return `${(bytes / 1024 / 1024).toFixed(1)} م.ب`;
}

export function daysLabel(days: number | null | undefined): string {
  if (days === null || days === undefined) return "—";
  if (days < 0) return `منتهٍ منذ ${-days} يوم`;
  if (days === 0) return "ينتهي اليوم";
  return `${days} يوم`;
}

export function dash(v: unknown): string {
  return v === null || v === undefined || v === "" ? "—" : String(v);
}
