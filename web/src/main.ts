import { HttpError } from "./data.ts";
import { h } from "./dom.ts";
import { lang, LANGS, setLang, t } from "./i18n.ts";
import { aboutPage } from "./pages/about.ts";
import { findPage } from "./pages/find.ts";
import { linePage } from "./pages/line.ts";
import { transferPage } from "./pages/transfer.ts";

const app = document.getElementById("app")!;
let serial = 0;

/** Addresses live after the '#', so the site is plain files and needs no rewrite rules. */
function route(): { section: string; id: string; query: URLSearchParams } {
  const [path = "", query = ""] = location.hash.replace(/^#\/?/, "").split("?");
  const [section = "", id = ""] = path.split("/");
  return { section, id: decodeURIComponent(id), query: new URLSearchParams(query) };
}

function page(): Promise<Node[]> {
  const { section, id, query } = route();
  if (section === "line" && id) return linePage(id, query);
  if (section === "transfer") return transferPage(query);
  if (section === "about") return aboutPage();
  return findPage(query);
}

function header(section: string): HTMLElement {
  const tab = (to: string, text: string, here: boolean) =>
    h("a", { href: to, "aria-current": here ? "page" : null }, text);
  return h("header", {},
    h("div", { class: "top" },
      h("a", { href: "#/", class: "site" }, t.title),
      h("label", { class: "lang" }, h("span", { class: "hidden" }, t.language),
        h("select", {
          onchange: (e) => {
            setLang((e.target as HTMLSelectElement).value as typeof lang);
            void render(false);
          },
        }, ...LANGS.map(([code, text]) => h("option", { value: code, lang: code, selected: code === lang }, text))))),
    h("nav", {},
      tab("#/", t.navFind, section === "" || section === "line"),
      tab("#/transfer", t.navTransfer, section === "transfer"),
      tab("#/about", t.navAbout, section === "about")));
}

/** A phone shows six hours of the grid. Start at the present one. */
function hourOffset(box: Element): number {
  const hour = String(new Date(Date.now() + 9 * 3600_000).getUTCHours());
  const heads = [...box.querySelectorAll<HTMLElement>("thead .hour")];
  const now = heads.find((x) => x.textContent === hour);
  return now && heads[0] ? now.offsetLeft - heads[0].offsetLeft : 0;
}

let shown = "";

async function render(moved: boolean): Promise<void> {
  const mine = ++serial;
  const { section, id } = route();
  document.documentElement.lang = lang;
  document.title = t.title;
  const main = h("main", { id: "main" });
  let nodes: Node[];
  if (!app.hasChildNodes()) app.replaceChildren(header(section), h("main", {}, h("p", {}, t.loading)));
  try {
    nodes = await page();
  } catch (e) {
    const empty = e instanceof HttpError && e.missing;
    nodes = [h("h1", {}, t.title), h("p", {}, empty ? t.noData : t.failed)];
  }
  // A newer navigation may have overtaken this one.
  if (mine !== serial) return;
  main.append(...nodes);
  const keep = document.querySelector(".grid")?.parentElement?.scrollLeft ?? null;
  app.replaceChildren(header(section), main);
  const grid = document.querySelector(".grid")?.parentElement;
  if (grid) grid.scrollLeft = keep ?? hourOffset(grid);
  const title = main.querySelector("h1")?.textContent;
  if (title && section) document.title = `${title} | ${t.title}`;
  // Choices within a page keep the scroll position. Another page starts at the top.
  const now = `${section}/${id}`;
  if (moved && now !== shown) scrollTo(0, 0);
  shown = now;
}

addEventListener("hashchange", () => void render(true));
void render(false);
