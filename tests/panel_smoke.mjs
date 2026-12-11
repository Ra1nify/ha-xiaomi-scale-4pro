// Smoke tests for the pure-logic prefix of the data panel (panel.js):
// STRINGS completeness across languages and langOf() language mapping.
// The HTMLElement class itself needs a browser DOM and is not exercised here.

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const panelPath = path.join(
  here, "..", "custom_components", "xiaomi_scale_4pro", "panel.js"
);
const source = fs.readFileSync(panelPath, "utf8");
const cut = source.indexOf("class XiaomiScalePanel");
if (cut <= 0) {
  throw new Error("panel class marker not found in panel.js");
}
const prefix = source.slice(0, cut).replace(/^export \{[^}]*\};$/m, "");
const { STRINGS, langOf, esc } = new Function(
  `${prefix}\nreturn { STRINGS, langOf, esc };`
)();

function assertEqual(actual, expected, label) {
  if (actual !== expected) {
    throw new Error(`${label}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

// 1. All seven languages present with identical key sets.
const langs = Object.keys(STRINGS).sort();
assertEqual(
  JSON.stringify(langs),
  JSON.stringify(["en", "es", "fr", "ja", "ko", "zh-Hans", "zh-Hant"]),
  "language list",
);
const enKeys = Object.keys(STRINGS.en).sort();
for (const lang of langs) {
  const keys = Object.keys(STRINGS[lang]).sort();
  assertEqual(JSON.stringify(keys), JSON.stringify(enKeys), `keys of ${lang}`);
  for (const key of enKeys) {
    if (!STRINGS[lang][key]) {
      throw new Error(`${lang}.${key} is empty`);
    }
  }
}

// 2. langOf mapping rules.
assertEqual(langOf({ language: "zh-CN" }), "zh-Hans", "zh-CN");
assertEqual(langOf({ language: "zh-TW" }), "zh-Hant", "zh-TW");
assertEqual(langOf({ language: "zh-HK" }), "zh-Hant", "zh-HK");
assertEqual(langOf({ language: "zh-Hant" }), "zh-Hant", "zh-Hant");
assertEqual(langOf({ language: "fr-FR" }), "fr", "fr-FR");
assertEqual(langOf({ language: "ja-JP" }), "ja", "ja-JP");
assertEqual(langOf({ language: "ko-KR" }), "ko", "ko-KR");
assertEqual(langOf({ language: "es-ES" }), "es", "es-ES");
assertEqual(langOf({ language: "de-DE" }), "en", "de fallback");
assertEqual(langOf({}), "en", "missing language");
assertEqual(langOf(null), "en", "null hass");

// 3. esc() escapes HTML-sensitive characters.
assertEqual(esc('<a href="x">&'), "&lt;a href=&quot;x&quot;&gt;&amp;", "esc");

// 4. Operations modal / members tab / merge step elements exist in markup.
for (const id of [
  "settingsBtn",
  "opsModal",
  "opsAssignSelect",
  "opsAssignBtn",
  "opsDeleteBtn",
  "opsExportBtn",
  "opsCancelBtn",
  "membersView",
  "memberModal",
  "memberFormTitle",
  "addMemberBtn",
  "step-inactive",
]) {
  if (!source.includes(`id="${id}"`) && !source.includes(`.${id}`) && !source.includes(id)) {
    throw new Error(`panel.js is missing element/class: ${id}`);
  }
}

// 5. Trend panel module exists, imports shared helpers, defines its element
//    and covers every body metric.
const trendSource = fs.readFileSync(
  path.join(here, "..", "custom_components", "xiaomi_scale_4pro", "trend.js"),
  "utf8",
);
for (const marker of [
  'from "/xiaomi-scale-4pro-panel/panel.js"',
  'customElements.define("xiaomi-scale-4pro-trend"',
  "lean_body_mass",
  "visceral_fat",
  "body_score",
  "bone_mass",
  "protein",
]) {
  if (!trendSource.includes(marker)) {
    throw new Error(`trend.js is missing marker: ${marker}`);
  }
}

console.log("panel_smoke: all assertions passed");
