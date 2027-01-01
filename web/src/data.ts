/** Shapes of the JSON files that busontime/publish.py writes, and how they are fetched. */

export type DayType = "weekday" | "saturday" | "holiday" | "special";
export const DAY_TYPES: DayType[] = ["weekday", "saturday", "holiday", "special"];

/** n, median s, 90th percentile s, n ≥5 min late, n ≥1 min early, n "on time or early",
 *  trips, days */
export type Cell = [number, number, number, number, number, number, number, number];

export type Period = { from: string; to: string; days: number };

export type LineEntry = {
  id: string;
  op: string;
  code: string;
  name: string;
  ends: [string, string];
  ends_en: [string, string];
  n: number;
  dirs: [id: string, ja: string, en: string][];
};

export type Timetable = {
  timetable_of: string;
  all: Cell | null;
  hours: Record<string, Cell>;
  grid: { all: Cell | null; hours: Record<string, Cell> }[];
  times: number[][];
};

export type Direction = {
  id: string;
  ja: string;
  en: string;
  stops: [id: string, visit: number, ja: string, en: string][];
  types: Partial<Record<DayType, Timetable>>;
};

export type LineFile = Omit<LineEntry, "dirs" | "n"> & { dirs: Direction[]; period: Period };

/** place, ja, en, kana, [line index, direction index][] */
export type StopEntry = [string, string, string, string, [number, number][]];

export type OperatorDay = {
  day_type: DayType;
  trips_scheduled: number;
  trips_watched: number;
  trips_not_seen: number;
  minutes_of_service: number;
  minutes_without_poll: number;
  stops_expected: number;
  stops_recorded: number;
  first_poll_at: number;
  last_poll_at: number;
};

export type Totals = {
  n: number;
  n_trips: number;
  median_s: number;
  p90_s: number;
  n_late_5min: number;
  n_early_1min: number;
  n_vehicle: number;
  n_zero: number;
};

export type DaysFile = {
  from: string;
  to: string;
  days: {
    date: string;
    note: Record<string, string> | null;
    operators: Record<string, OperatorDay>;
  }[];
  totals: Record<string, Totals>;
  checks: Record<
    string,
    { n: number; n_equal: number; n_within_5s: number; n_within_60s: number }
  >;
  display: {
    op: string;
    minutes_ahead: number;
    n: number;
    p10_s: number;
    median_s: number;
    p90_s: number;
  }[];
};

export type Transfer = {
  minutes: number;
  walk: number;
  n: number;
  missed: number;
  share: number | null;
  days: number;
  interval95: [number, number] | null;
  enough: boolean;
  next_bus_min: number | null;
  left_out: Record<string, number>;
  b_on_time_or_early: number;
  a_last_stop: number;
  by_minutes: [minutes: number, n: number, missed: number][];
  period: { from: string; to: string };
};

export class HttpError extends Error {
  missing: boolean;
  constructor(status: number) {
    super(`HTTP ${status}`);
    // S3 says 403 for a file that is not there unless the reader may list the bucket.
    this.missing = status === 404 || status === 403;
  }
}

const cache = new Map<string, Promise<unknown>>();

function get<T>(url: string): Promise<T> {
  let found = cache.get(url) as Promise<T> | undefined;
  if (!found) {
    found = fetch(url).then((r) => {
      if (!r.ok) throw new HttpError(r.status);
      return r.json() as Promise<T>;
    });
    // A failed request may be tried again.
    found.catch(() => cache.delete(url));
    cache.set(url, found);
  }
  return found;
}

export const getLines = () => get<{ period: Period; lines: LineEntry[] }>("/data/lines.json");
export const getStops = () => get<StopEntry[]>("/data/stops.json");
export const getDays = () => get<DaysFile>("/data/days.json");
export const getLine = (id: string) => get<LineFile>(`/data/line/${encodeURIComponent(id)}.json`);
export const getTransfer = (q: Record<string, string>) =>
  get<Transfer>(`/api/transfer?${new URLSearchParams(q)}`);
