import type { LineEntry } from "./data.ts";
import { h } from "./dom.ts";
import { fold } from "./format.ts";
import { lang, name, operatorName } from "./i18n.ts";

/** The number plate. Lines without a number get their operator's name for the line. */
export function plate(line: Pick<LineEntry, "code" | "name" | "ends" | "ends_en">): HTMLElement {
  return line.code
    ? h("span", { class: "plate" }, line.code)
    : h("span", { class: "plate unnumbered" }, line.name || lineEnds(line));
}

export const lineEnds = (line: Pick<LineEntry, "ends" | "ends_en">): string =>
  (lang === "en" ? line.ends_en : line.ends).join(" – ");

export function lineWords(line: LineEntry): string {
  return [
    line.code,
    line.name,
    ...line.ends,
    ...line.ends_en,
    ...line.dirs.flatMap(([, ja, en]) => [ja, en]),
    operatorName(line.op),
  ]
    .map(fold)
    .join("|");
}

/** Every typed word has to occur somewhere. */
export function matches(words: string, typed: string): boolean {
  return typed
    .split(/\s+/)
    .map(fold)
    .filter(Boolean)
    .every((w) => words.includes(w));
}

/** Plate, destination, operator: how a line and direction is written everywhere. */
export function lineLabel(line: LineEntry, dir: number, text: string): Node[] {
  const d = line.dirs[dir];
  return [
    plate(line),
    h("span", { class: "dest" }, d ? text : lineEnds(line)),
    h("span", { class: "op" }, operatorName(line.op)),
  ];
}

export const dirName = (line: LineEntry, dir: number): string => {
  const d = line.dirs[dir];
  return d ? name(d[1], d[2]) : "";
};
