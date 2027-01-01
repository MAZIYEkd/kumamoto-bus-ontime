import { h } from "./dom.ts";
import { t } from "./i18n.ts";

export type Choice = { id: string; label: () => Node[]; words: string };

const SHOWN = 30;
let serial = 0;

/** A text field with the matching choices as buttons below it. Simpler for thumbs and screen
 *  readers than a select with 350 entries. */
export function picker(
  label: string,
  choices: Choice[],
  chosen: string | null,
  matches: (words: string, typed: string) => boolean,
  onChange: (id: string | null) => void,
): HTMLElement {
  const id = `pick${++serial}`;
  const current = choices.find((c) => c.id === chosen);
  if (current) {
    return h(
      "div",
      { class: "field" },
      h("span", { class: "label" }, label),
      h(
        "div",
        { class: "chosen" },
        h("span", {}, ...current.label()),
        h(
          "button",
          { type: "button", class: "plain", onclick: () => onChange(null), "aria-label": `${label}: ${t.change}` },
          t.change,
        ),
      ),
    );
  }
  const list = h("ul", { class: "choices", id: `${id}-list` });
  const status = h("p", { class: "small", role: "status" });
  const input = h("input", {
    id,
    type: "search",
    autocomplete: "off",
    placeholder: t.typeToSearch,
    "aria-controls": `${id}-list`,
    oninput: () => fill(),
  }) as HTMLInputElement;
  const fill = () => {
    const found = choices.filter((c) => matches(c.words, input.value));
    // A short list is shown at once. A long one waits for the first letter.
    const visible = input.value || choices.length <= SHOWN ? found.slice(0, SHOWN) : [];
    list.replaceChildren(
      ...visible.map((c) =>
        h("li", {}, h("button", { type: "button", onclick: () => onChange(c.id) }, ...c.label())),
      ),
    );
    status.textContent = !input.value
      ? ""
      : found.length === 0
        ? t.findNone
        : found.length > SHOWN
          ? t.findMore(found.length - SHOWN)
          : "";
  };
  fill();
  return h("div", { class: "field" }, h("label", { for: id, class: "label" }, label), input, list, status);
}
