import { DAY_TYPES, getLines, getStops, getTransfer, HttpError, type Transfer } from "../data.ts";
import { h } from "../dom.ts";
import { picker, type Choice } from "../combo.ts";
import { fold, percent } from "../format.ts";
import { name, t } from "../i18n.ts";
import { dirName, lineLabel, lineWords, matches } from "../parts.ts";

const MINUTES = [0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 15, 20, 30];
const WALK = [0, 1, 2, 3, 4, 5, 7, 10];

export async function transferPage(query: URLSearchParams): Promise<Node[]> {
  const [{ lines }, stops] = await Promise.all([getLines(), getStops()]);
  const go = (change: Record<string, string | null>) => {
    const next = new URLSearchParams(query);
    for (const [k, v] of Object.entries(change)) {
      if (v === null) next.delete(k);
      else next.set(k, v);
    }
    location.hash = `/transfer?${next}`;
  };

  // Only where there is something to change to.
  const stopChoices: Choice[] = stops
    .filter((s) => s[4].length > 1)
    .sort((a, b) => b[4].length - a[4].length)
    .map((s) => ({
      id: s[0],
      label: () => [h("span", { class: "dest" }, name(s[1], s[2]))],
      words: `${fold(s[1])}|${fold(s[2])}|${fold(s[3])}`,
    }));
  const stop = stops.find((s) => s[0] === query.get("stop"));
  const here: Choice[] = (stop?.[4] ?? []).map(([l, d]) => {
    const line = lines[l]!;
    return {
      id: `${line.id}:${line.dirs[d]![0]}`,
      label: () => lineLabel(line, d, t.bound(dirName(line, d))),
      words: lineWords({ ...line, dirs: [line.dirs[d]!] }),
    };
  });
  const from = query.get("from");
  const to = query.get("to");
  const number = (id: string, label: string, values: number[], fallback: number) => {
    const now = query.get(id) ?? String(fallback);
    return h("div", { class: "field" },
      h("label", { for: id, class: "label" }, label),
      h("select", { id, onchange: (e) => go({ [id]: (e.target as HTMLSelectElement).value }) },
        ...values.map((v) => h("option", { value: v, selected: String(v) === now }, t.min(String(v))))));
  };
  const day = query.get("day") ?? "";
  const out = h("div", { "aria-live": "polite" });
  if (stop && from && to) {
    out.append(h("p", {}, t.loading));
    const q = {
      stop: stop[0],
      from,
      to,
      minutes: query.get("minutes") ?? "5",
      walk: query.get("walk") ?? "1",
      ...(day ? { day } : {}),
    };
    getTransfer(q).then(
      (r) => out.replaceChildren(answer(r)),
      (e) =>
        out.replaceChildren(
          h("p", {}, e instanceof HttpError && e.missing ? t.transferUnknown : t.failed),
        ),
    );
  }
  return [
    h("h1", {}, t.transferTitle),
    h("p", {}, t.transferLead),
    h("section", { class: "board" },
      picker(t.transferStop, stopChoices, stop?.[0] ?? null, matches, (id) =>
        go({ stop: id, from: null, to: null })),
      stop ? picker(t.transferFrom, here, from, matches, (id) => go({ from: id })) : null,
      stop && from
        ? picker(t.transferTo, here.filter((c) => c.id !== from), to, matches, (id) => go({ to: id }))
        : null,
      h("div", { class: "row" },
        number("minutes", t.transferMinutes, MINUTES, 5),
        number("walk", t.transferWalk, WALK, 1),
        h("div", { class: "field" },
          h("label", { for: "day", class: "label" }, t.transferDay),
          h("select", { id: "day", onchange: (e) => go({ day: (e.target as HTMLSelectElement).value || null }) },
            h("option", { value: "" }, t.allDays),
            ...DAY_TYPES.map((k) => h("option", { value: k, selected: k === day }, t.dayTypes[k])))))),
    out,
  ];
}

function answer(r: Transfer): HTMLElement {
  const line = (label: string, value: string) =>
    h("tr", {}, h("th", { scope: "row" }, label), h("td", {}, value));
  const left = Object.entries(r.left_out).filter(([, n]) => n > 0);
  return h("section", { class: "board" },
    h("h2", {}, t.transferResult),
    h("p", { class: "answer" },
      r.n === 0
        ? t.transferNone
        : r.enough
          ? t.transferSentence(r.minutes, r.n, r.missed, percent(r.missed, r.n))
          : t.transferFew(r.n)),
    h("table", { class: "plain facts" }, h("tbody", {},
      line(t.transferPairs, t.times(r.n)),
      line(t.transferDays, t.daysN(r.days)),
      r.n ? line(t.transferInterval, r.interval95
        ? r.interval95.map((x) => percent(x, 1)).join(" – ")
        : t.transferIntervalNone(r.days)) : null,
      r.next_bus_min ? line(t.transferNext, t.transferNextMin(Math.round(r.next_bus_min))) : null)),
    r.enough ? h("h3", {}, t.transferTable) : null,
    r.enough
      ? h("table", { class: "plain facts" },
          h("thead", {}, h("tr", {},
            h("th", { scope: "col" }, t.transferMinutesCol),
            h("th", { scope: "col" }, t.transferMissedCol))),
          h("tbody", {}, ...r.by_minutes.map(([m, n, missed]) =>
            h("tr", m === r.minutes ? { class: "here" } : {},
              h("th", { scope: "row" }, t.min(String(m))),
              h("td", {}, `${percent(missed, n)}  (${missed}/${n})`)))))
      : null,
    r.b_on_time_or_early ? h("p", { class: "small" }, t.transferZero(r.b_on_time_or_early)) : null,
    r.a_last_stop ? h("p", { class: "small" }, t.transferCarried(r.a_last_stop)) : null,
    left.length
      ? h("div", { class: "small" }, h("p", {}, t.transferLeftOut),
          h("ul", {}, ...left.map(([k, n]) => h("li", {}, `${t.leftOut[k] ?? k}: ${t.times(n)}`))))
      : null,
    h("p", { class: "small" }, r.period.from === r.period.to ? r.period.from : `${r.period.from} – ${r.period.to}`));
}
