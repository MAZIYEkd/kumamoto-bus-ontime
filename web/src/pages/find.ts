import { getDays, getLines, getStops, type DaysFile, type LineEntry, type StopEntry } from "../data.ts";
import { h } from "../dom.ts";
import { fold, percent, signed } from "../format.ts";
import { lang, name, OPERATORS, operatorName, t } from "../i18n.ts";
import { dirName, lineLabel, lineWords, matches } from "../parts.ts";

const MAX_LINES = 20;
const MAX_STOPS = 8;

export async function findPage(query: URLSearchParams): Promise<Node[]> {
  const [{ lines, period }, stops, days] = await Promise.all([getLines(), getStops(), getDays()]);
  const words = lines.map(lineWords);
  const stopWords = stops.map((s) => `${fold(s[1])}|${fold(s[2])}|${fold(s[3])}`);
  const out = h("div", { class: "results", "aria-live": "polite" });
  const input = h("input", {
    id: "q",
    type: "search",
    autocomplete: "off",
    value: query.get("q") ?? "",
    "aria-describedby": "q-hint",
    oninput: () => show(),
  }) as HTMLInputElement;

  const show = () => {
    const typed = input.value.trim();
    // Kept in the address so that Back returns to the same results.
    history.replaceState(null, "", typed ? `#/?${new URLSearchParams({ q: typed })}` : "#/");
    out.replaceChildren(...(typed ? results(typed, lines, words, stops, stopWords) : []));
  };
  show();

  return [
    h("h1", {}, t.findTitle),
    h("div", { class: "field big" },
      h("label", { for: "q", class: "label" }, t.findLabel),
      input,
      h("p", { id: "q-hint", class: "small" }, t.findHint),
    ),
    out,
    record(days, t.period(period.from, period.to, period.days)),
  ];
}

function results(
  typed: string,
  lines: LineEntry[],
  words: string[],
  stops: StopEntry[],
  stopWords: string[],
): Node[] {
  const code = fold(typed);
  const found = lines
    .map((line, i) => ({ line, i, first: line.code !== "" && fold(line.code).startsWith(code) }))
    .filter(({ i, first }) => first || matches(words[i]!, typed))
    .sort((a, b) => Number(b.first) - Number(a.first) || a.i - b.i);
  const foundStops = stops
    .map((stop, i) => ({ stop, exact: stopWords[i]!.split("|").includes(code), i }))
    .filter(({ i }) => matches(stopWords[i]!, typed))
    // Busy stops first: they are the likelier target.
    .sort((a, b) => Number(b.exact) - Number(a.exact) || b.stop[4].length - a.stop[4].length);
  if (!found.length && !foundStops.length) return [h("p", {}, t.findNone)];
  const more = (n: number) => (n > 0 ? h("p", { class: "small" }, t.findMore(n)) : null);
  const out: (Node | null)[] = [];
  if (found.length) {
    out.push(
      h("h2", {}, t.lines),
      h("ul", { class: "choices" },
        ...found.slice(0, MAX_LINES).flatMap(({ line }) =>
          line.dirs.map((d, j) =>
            h("li", {}, h("a", { href: `#/line/${line.id}?d=${d[0]}` },
              ...lineLabel(line, j, t.bound(dirName(line, j))))),
          ),
        ),
      ),
      more(found.length - MAX_LINES),
    );
  }
  if (foundStops.length) {
    out.push(
      h("h2", {}, t.stops),
      ...foundStops.slice(0, MAX_STOPS).map(({ stop }, i) =>
        h("details", i === 0 && !found.length ? { open: true, class: "stop" } : { class: "stop" },
          h("summary", {}, name(stop[1], stop[2])),
          h("p", {}, h("a", { href: `#/transfer?stop=${stop[0]}` }, t.checkTransfer)),
          h("ul", { class: "choices" },
            ...stop[4].map(([l, d]) => {
              const line = lines[l]!;
              const href = `#/line/${line.id}?d=${line.dirs[d]![0]}&s=${stop[0]}`;
              return h("li", {}, h("a", { href }, ...lineLabel(line, d, t.bound(dirName(line, d)))));
            }),
          ),
        ),
      ),
      more(foundStops.length - MAX_STOPS),
    );
  }
  return out.filter((n): n is Node => n !== null);
}

/** What has been measured so far, by operator. */
function record(days: DaysFile, period: string): HTMLElement {
  const unseen = (op: string | null) => {
    let missing = 0;
    let watched = 0;
    for (const d of days.days) {
      for (const [id, o] of Object.entries(d.operators)) {
        if (op === null || op === id) {
          missing += o.trips_not_seen;
          watched += o.trips_watched;
        }
      }
    }
    return watched ? `${t.ofTrips(missing, watched)}` : "–";
  };
  const row = (id: string, label: string, op: string | null) => {
    const r = days.totals[id];
    if (!r) return null;
    return h("tr", op === null ? { class: "sum" } : {},
      h("th", { scope: "row" }, label),
      h("td", {}, r.n.toLocaleString(lang)),
      h("td", {}, t.min(signed(r.median_s))),
      h("td", {}, percent(r.n_late_5min, r.n)),
      h("td", {}, percent(r.n_early_1min, r.n)),
      h("td", {}, unseen(op)),
    );
  };
  return h("section", { class: "board" },
    h("h2", {}, t.recordTitle),
    h("p", {}, period),
    ...days.days.filter((d) => d.note).map((d) =>
      h("p", { class: "note" }, `${d.date}  ${d.note![lang] ?? d.note!["ja"]}`)),
    h("div", { class: "scroll", tabindex: 0, role: "region", "aria-label": t.recordTitle },
      h("table", { class: "plain" },
        h("thead", {}, h("tr", {},
          ...[t.operator, t.passings, t.median, t.late5, t.early1, t.notSeen].map((c) =>
            h("th", { scope: "col" }, c)))),
        h("tbody", {},
          ...Object.keys(OPERATORS).map((op) => row(op, operatorName(op), op)),
          row("all", t.allOperators, null)),
      ),
    ),
    h("p", { class: "small" }, t.earlyNote),
  );
}
