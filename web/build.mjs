// Bundles src/ into dist/. Script and style get a content hash in their names, so CloudFront
// and browsers can keep them for a year while index.html stays fresh.
import { build } from "esbuild";
import { mkdir, readFile, rm, writeFile, copyFile } from "node:fs/promises";
import { basename } from "node:path";

await rm("dist", { recursive: true, force: true });
await mkdir("dist/assets", { recursive: true });
const result = await build({
  entryPoints: ["src/main.ts", "src/style.css"],
  outdir: "dist/assets",
  entryNames: "[name]-[hash]",
  bundle: true,
  minify: true,
  format: "esm",
  target: "es2022",
  metafile: true,
});
const files = Object.keys(result.metafile.outputs).map((f) => basename(f));
let html = await readFile("src/index.html", "utf8");
for (const ext of ["js", "css"]) {
  html = html.replace(`{{${ext}}}`, `/assets/${files.find((f) => f.endsWith(ext))}`);
}
await writeFile("dist/index.html", html);
await copyFile("src/favicon.svg", "dist/favicon.svg");
for (const [file, out] of Object.entries(result.metafile.outputs)) console.log(file, out.bytes);
