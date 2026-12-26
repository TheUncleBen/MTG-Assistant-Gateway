import { ESLint } from "eslint";
import * as espree from "espree";
import { judged, toFix } from "./eslint.config.mjs";

let input = "";
for await (const chunk of process.stdin) input += chunk;

const parses = (text) => {
  try {
    espree.parse(text, { ecmaVersion: 2024, sourceType: "script", ecmaFeatures: { globalReturn: true } });
    return true;
  } catch {
    return false;
  }
};
const WRAPS = [
  ["", ""],
  ["void (", "\n)"],
  ["void (async () => {", "\n})"],
];

const eslint = new ESLint({ cwd: import.meta.dirname });
const out = { hits: [], unread: [], judged, toFix };
for (const { path, text, whole, guess } of JSON.parse(input)) {
  const wrap = whole ? WRAPS[0] : [WRAPS[1], WRAPS[2]].find(([a, b]) => parses(a + text + b));
  if (!wrap) {
    if (!guess) out.unread.push(path);
    continue;
  }
  const [result] = await eslint.lintText(wrap[0] + text + wrap[1], { filePath: `${path}.js` });
  for (const m of result.messages)
    out.hits.push({ path, line: m.line, rule: m.ruleId ?? "parse", text: m.message });
}
process.stdout.write(JSON.stringify(out));
