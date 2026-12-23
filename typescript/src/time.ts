// New York time as ISO 8601, such as "2026-12-23T09:59:16-05:00".

const format = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York",
  hourCycle: "h23",
  year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit",
});

const two = (n: number): string => String(n).padStart(2, "0");

export function newYorkIso(unixSeconds: number, fraction = ""): string {
  const part: Record<string, string> = {};
  for (const { type, value } of format.formatToParts(unixSeconds * 1000)) part[type] = value;
  const { year, month, day, hour, minute, second } = part;
  // The offset is how far New York's clock reading is from UTC.
  const asUtc = Date.UTC(+year!, +month! - 1, +day!, +hour!, +minute!, +second!);
  const offset = Math.round((asUtc / 1000 - unixSeconds) / 60);
  const sign = offset < 0 ? "-" : "+";
  const zone = `${sign}${two(Math.floor(Math.abs(offset) / 60))}:${two(Math.abs(offset) % 60)}`;
  return `${year}-${month}-${day}T${hour}:${minute}:${second}${fraction}${zone}`;
}
