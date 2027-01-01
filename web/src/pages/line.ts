import {
  DAY_TYPES,
  getLine,
  HttpError,
  type Cell,
  type DayType,
  type Direction,
  type LineFile,
  type Timetable,
} from "../data.ts";
import { h } from "../dom.ts";
import { clockHour, MIN_N, minutes, shade, signed, two } from "../format.ts";
import { name, operatorName, t } from "../i18n.ts";
import { lineEnds, plate } from "../parts.ts";

const stopKey = (s: Direction["stops"][number]) => `${s[0]}.${s[1]}`;

export async function linePage(id: string, query: URLSearchParams): Promise<Node[]> {
  let line: LineFile;
  try {
    line = await getLine(id);
  } catch (e) {
    if (e instanceof HttpError && e.missing) return [h("h1", {}, t.findTitle), h("p", {}, t.notFound)];
    throw e;
  }
  const dir = line.dirs.find((d) => d.id === query.get("d")) ?? line.dirs[0]!;
  const kinds = DAY_TYPES.filter((k) => dir.types[k]);
  const asked = query.get("t") as DayType | null;
  const kind =
    kinds.find((k) => k === asked) ??
    // The one with the most records, or the first if there are none yet.
    [...kinds].sort((a, b) => (dir.types[b]!.all?.[0] ?? 0) - (dir.types[a]!.all?.[0] ?? 0))[0]!;
  const table = dir.types[kind]!;
  // `s` is either an exact pole and visit, or just a stop number from the search page.
  const s = query.get("s") ?? "";
  const at = Math.max(
    0,
    dir.stops.findIndex((x) => stopKey(x) === s || x[0].split("_")[0] === s),
  );
  const href = (change: Record<string, string>) =>
    `#/line/${line.id}?${new URLSearchParams({
      d: dir.id,
      t: kind,
      s: stopKey(dir.stops[at]!),
      ...change,
    })}`;

  return [
    h("h1", { class: "lineHead" },
      plate(line),
      h("span", {}, h("span", { class: "headDest" }, t.bound(name(dir.ja, dir.en))),
        h("span", { class: "op" }, `${operatorName(line.op)}  ${line.code ? line.name : lineEnds(line)}`))),
    h("nav", { class: "switch", "aria-label": t.direction },
      ...line.dirs.map((d) =>
        h("a", {
          href: `#/line/${line.id}?${new URLSearchParams({ d: d.id, t: kind })}`,
          "aria-current": d.id === dir.id ? "true" : null,
        }, t.bound(name(d.ja, d.en))))),
    h("nav", { class: "tabs", "aria-label": t.timetableKind },
      ...kinds.map((k) =>
        h("a", { href: href({ t: k }), "aria-current": k === kind ? "true" : null }, t.dayTypes[k]))),
    kind === "special" ? h("p", { class: "small" }, t.specialNote) : null,
    stopBoard(line, dir, table, at, href),
    h("p", { class: "small" },
      t.period(line.period.from, line.period.to, line.period.days), h("br", {}),
      t.timetableOf(table.timetable_of)),
    grid(dir, table, at, href),
  ].filter((n): n is HTMLElement => n !== null);
}

function usual(cell: Cell | undefined | null): Node[] {
  if (!cell) return [h("span", { class: "muted" }, t.none)];
  if (cell[0] < MIN_N) return [h("span", { class: "muted" }, t.few(cell[0]))];
  const m = minutes(cell[1]);
  return [
    h("strong", {}, m > 0 ? t.lateBy(m) : m < 0 ? t.earlyBy(-m) : t.onTime),
    h("span", { class: "small" }, `${t.upTo(signed(cell[2]))} / ${t.observations(cell[0])}`),
  ];
}

/** One stop, in the form of the timetable that hangs at it: the hour in the left column, the
 *  minutes to the right, and in between what that hour is usually like. */
function stopBoard(
  line: LineFile,
  dir: Direction,
  table: Timetable,
  at: number,
  href: (change: Record<string, string>) => string,
): HTMLElement {
  const stop = dir.stops[at]!;
  const row = table.grid[at]!;
  const byHour = new Map<number, number[]>();
  for (const m of table.times[at]!) {
    const hour = Math.floor(m / 60);
    byHour.set(hour, [...(byHour.get(hour) ?? []), m % 60]);
  }
  const hours = [...new Set([...byHour.keys(), ...Object.keys(row.hours).map(Number)])].sort((a, b) => a - b);
  const last = at === dir.stops.length - 1;
  const early = row.all && row.all[4] > 0 ? t.earlySeen(row.all[4], row.all[0]) : "";
  const select = h("select", {
    id: "stop",
    onchange: (e) => {
      location.hash = href({ s: (e.target as HTMLSelectElement).value }).slice(1);
    },
  }, ...dir.stops.map((x, i) =>
    h("option", { value: stopKey(x), selected: i === at }, `${i + 1}. ${name(x[2], x[3])}`)));
  return h("section", { class: "board" },
    h("div", { class: "field" }, h("label", { for: "stop", class: "label" }, t.stop), select),
    h("h2", { class: "stopName" }, name(stop[2], stop[3])),
    last ? h("p", {}, t.lastStop) : null,
    h("table", { class: "stopTable" },
      h("thead", {}, h("tr", {},
        h("th", { scope: "col", class: "hour" }, t.hour),
        h("th", { scope: "col" }, t.usual, h("span", { class: "small" }, t.usualHint)),
        h("th", { scope: "col" }, t.departures))),
      h("tbody", {},
        ...hours.map((hour) => {
          const cell = row.hours[hour];
          return h("tr", {},
            h("th", { scope: "row", class: "hour" }, clockHour(hour)),
            h("td", { class: `usual ${cell ? shade(cell) : ""}` }, ...usual(cell)),
            h("td", { class: "mins" }, ...(byHour.get(hour) ?? []).map((m) => h("span", {}, two(m)))));
        }),
        row.all
          ? h("tr", { class: "sum" },
              h("th", { scope: "row", class: "hour" }, t.gridAllDay),
              h("td", { class: `usual ${shade(row.all)}` }, ...usual(row.all)),
              h("td", {}, early))
          : null)),
    h("p", {}, h("a", {
      href: `#/transfer?${new URLSearchParams({ stop: stop[0].split("_")[0]!, from: `${line.id}:${dir.id}` })}`,
    }, t.checkTransfer)));
}

function grid(
  dir: Direction,
  table: Timetable,
  at: number,
  href: (change: Record<string, string>) => string,
): HTMLElement {
  const served = new Set<number>(Object.keys(table.hours).map(Number));
  for (const times of table.times) for (const m of times) served.add(Math.floor(m / 60));
  const hours = [...served].sort((a, b) => a - b);
  const box = (cell: Cell | null | undefined, runs: boolean) => {
    if (!cell) return h("td", runs ? { class: "none" } : {}, runs ? "–" : "");
    const few = cell[0] < MIN_N;
    return h("td", {
      class: shade(cell),
      title: few ? t.few(cell[0]) : `${t.upTo(signed(cell[2]))} / ${t.observations(cell[0])}`,
    }, few ? `n=${cell[0]}` : signed(cell[1]));
  };
  const runs = (i: number, hour: number) => table.times[i]!.some((m) => Math.floor(m / 60) === hour);
  return h("section", { class: "board" },
    h("h2", {}, t.gridTitle),
    h("p", { class: "small" }, t.gridCaption),
    key(),
    h("div", { class: "scroll", tabindex: 0, role: "region", "aria-label": t.gridTitle },
      h("table", { class: "grid" },
        h("thead", {}, h("tr", {},
          h("th", { scope: "col", class: "corner" }, `${t.stop} ＼ ${t.hour}`),
          ...hours.map((x) => h("th", { scope: "col", class: "hour" }, clockHour(x))),
          h("th", { scope: "col", class: "hour" }, t.gridAllDay))),
        h("tbody", {},
          h("tr", { class: "sum" },
            h("th", { scope: "row" }, t.gridAllStops),
            ...hours.map((x) => box(table.hours[x], true)),
            box(table.all, true)),
          ...dir.stops.map((stop, i) =>
            h("tr", i === at ? { class: "here" } : {},
              h("th", { scope: "row" }, h("a", { href: href({ s: stopKey(stop) }) }, name(stop[2], stop[3]))),
              ...hours.map((x) => box(table.grid[i]!.hours[x], runs(i, x))),
              box(table.grid[i]!.all, true)))))));
}

function key(): HTMLElement {
  const item = (cls: string, sample: string, text: string) =>
    h("li", {}, h("span", { class: `swatch ${cls}` }, sample), text);
  return h("ul", { class: "key", "aria-label": t.legend },
    item("early", "−1", t.legendEarly),
    item("s0", "0", `0 ${t.legendMin}`),
    item("s1", "+2", `1–2 ${t.legendMin}`),
    item("s2", "+4", `3–4 ${t.legendMin}`),
    item("s3", "+7", `5–9 ${t.legendMin}`),
    item("s4", "+12", `10+ ${t.legendMin}`),
    item("few", "n=2", t.legendFew(MIN_N)));
}
