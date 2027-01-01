import type { Cell } from "./data.ts";

/** Fewer observations than this are shown as a count, without a figure or a colour. */
export const MIN_N = 5;

/** Seconds to whole minutes, away from surprises such as "-0". */
export function minutes(seconds: number): number {
  const m = Math.round(Math.abs(seconds) / 60);
  return seconds < 0 && m > 0 ? -m : m;
}

/** +3, 0, −1 */
export function signed(seconds: number): string {
  const m = minutes(seconds);
  return m > 0 ? `+${m}` : m < 0 ? `\u2212${-m}` : "0";
}

/** Shade of a cell: how late the middle bus is. */
export function shade(cell: Cell | null | undefined): string {
  if (!cell || cell[0] < MIN_N) return "few";
  const m = minutes(cell[1]);
  if (m < 0) return "early";
  return m < 1 ? "s0" : m < 3 ? "s1" : m < 5 ? "s2" : m < 10 ? "s3" : "s4";
}

export function percent(part: number, whole: number): string {
  if (!whole) return "–";
  const p = (100 * part) / whole;
  // Never round "almost all" to all or "hardly any" to none.
  if (p > 99 && p < 100) return `${Math.min(99.9, p).toFixed(1)}%`;
  return p > 0 && p < 1 ? `${Math.max(0.1, p).toFixed(1)}%` : `${Math.round(p)}%`;
}

/** For comparing what people type with names: width, case, and hiragana to katakana. */
export function fold(text: string): string {
  return text
    .normalize("NFKC")
    .toLowerCase()
    .replace(/[\u3041-\u3096]/g, (c) => String.fromCharCode(c.charCodeAt(0) + 0x60))
    .replace(/[\s・\-ー_/]/g, "");
}

/** Hours after midnight belong to the evening before: 25 is shown as 1. */
export const clockHour = (hour: number): string => String(hour % 24);

export const two = (n: number): string => String(n).padStart(2, "0");

/** Epoch seconds to HH:MM in Japan, wherever the reader is. */
export function clock(epoch: number): string {
  const d = new Date((epoch + 9 * 3600) * 1000);
  return `${two(d.getUTCHours())}:${two(d.getUTCMinutes())}`;
}
