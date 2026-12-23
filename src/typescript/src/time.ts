// New York time as ISO 8601, such as "2026-12-23T09:59:16-05:00".

const format = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York",
  hourCycle: "h23",
  year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit",
});

const two = (n: number): string => String(n).padStart(2, "0");

// Asking Intl is slow, and New York's offset only ever changes on the hour, so
// remember the answer for each hour.
const offsets = new Map<number, number>();

/** Minutes to add to UTC to get New York time. */
function offsetAt(unixSeconds: number): number {
  const hour = Math.floor(unixSeconds / 3600);
  let offset = offsets.get(hour);
  if (offset === undefined) {
    const part: Record<string, string> = {};
    for (const { type, value } of format.formatToParts(hour * 3_600_000)) part[type] = value;
    const { year, month, day, hour: h } = part;
    // How far New York's clock reading is from UTC.
    offset = (Date.UTC(+year!, +month! - 1, +day!, +h!) / 1000 - hour * 3600) / 60;
    offsets.set(hour, offset);
  }
  return offset;
}

export function newYorkIso(unixSeconds: number, fraction = ""): string {
  const offset = offsetAt(unixSeconds);
  const clock = new Date((unixSeconds + offset * 60) * 1000).toISOString().slice(0, 19);
  const sign = offset < 0 ? "-" : "+";
  const zone = `${sign}${two(Math.floor(Math.abs(offset) / 60))}:${two(Math.abs(offset) % 60)}`;
  return `${clock}${fraction}${zone}`;
}
