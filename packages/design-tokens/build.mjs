// Generates CSS custom properties from tokens.json.
// Output: tokens.css (light default, dark via prefers-color-scheme and [data-theme="dark"]).
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const tokens = JSON.parse(readFileSync(join(here, "tokens.json"), "utf8"));

const vars = (prefix, group) =>
  Object.entries(group)
    .map(([key, value]) => `  --${prefix}-${key}: ${value};`)
    .join("\n");

const themeless = [
  vars("font", tokens.font),
  vars("space", tokens.space),
  vars("radius", tokens.radius),
  vars("border", tokens.border),
  vars("shadow", tokens.shadow),
  vars("layout", tokens.layout),
].join("\n");

const css = `/* AUTO-GENERATED from tokens.json - do not edit. Run: npm run tokens */
:root {
${themeless}
${vars("color", tokens.color.light)}
  color-scheme: light;
}

@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
${vars("color", tokens.color.dark).replace(/^ {2}/gm, "    ")}
    color-scheme: dark;
  }
}

:root[data-theme="dark"] {
${vars("color", tokens.color.dark)}
  color-scheme: dark;
}
`;

writeFileSync(join(here, "tokens.css"), css);
console.log("tokens.css written");
