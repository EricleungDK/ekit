#!/usr/bin/env node
// Stand-in for Vitest (not a scenario), installed by run.sh as a repo's node_modules/vitest/vitest.mjs. It answers as the
// version its package.json names, 4.x or 5.x, and runs the test file's own tests on the checkout's src/, so a test is red
// where the code is wrong. Compared with the real 4.1.12, 5.0.0 and 5.1.2: the same tests selected, the same exit code, the
// same result lines. Not the same: times, and the code frames and tree of describe blocks around a failure (left out).
//   vitest run FILE -t PATTERN  runs FILE's tests whose name matches PATTERN, a RegExp. The name is that of each describe
//                               block and the test's own, joined with a space by Vitest 4 and with ` > ` by Vitest 5.
//                               Exit 1 when one fails or FILE does not load, else 0, also when no test matches
//   vitest list                 every test not skipped; an it.each once per row in Vitest 4, once in Vitest 5
//   vitest --version
// Any other call exits 64 and says so: teach it here what the real one answers.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";

const { version } = JSON.parse(readFileSync(new URL("package.json", import.meta.url), "utf8"));
const sep = { 4: " ", 5: " > " }[version.split(".")[0]];
const args = process.argv.slice(2);
const refuse = (why) => { console.error(`stand-in for Vitest ${version}: ${why}`); process.exit(64); };
if (!sep) refuse("never compared with the real one");

// the tests of a file in order: { names, listed, fn }, no fn when skipped. Types and imports are cut, and the modules the
// file imports from src/ put before it: enough for this scenario's files and the R0 controls
function testsOf(file) {
  const tests = [], blocks = [];
  const describe = (name, body) => { blocks.push(name); body(); blocks.pop(); };
  const it = (name, fn, listed = name) => tests.push({ names: [...blocks, name], listed: [...blocks, listed], fn });
  it.skip = (name) => it(name);
  it.each = (rows) => (name, fn) => rows.forEach((row) => it(name.replace("%s", row), () => fn(row), sep === " " ? undefined : name));
  const expect = (got) => ({ toBe(want) { if (!Object.is(got, want)) throw new Error(`expected ${got} to be ${want} // Object.is equality`); } });
  const files = [file];
  for (const [, mod] of readFileSync(file, "utf8").matchAll(/^import .* from "(\..*)";$/gm)) {
    files.unshift(join(dirname(file), `${mod}.ts`));
    if (!existsSync(files[0])) throw new Error(`Cannot find module '${mod}' imported from ${join(process.cwd(), file)}`);
  }
  const code = files.map((f) => readFileSync(f, "utf8").replace(/^import .*$|^export |: (number|boolean)\b/gm, "")).join("\n");
  new Function("describe", "it", "test", "expect", code)(describe, it, it, expect);
  return tests;
}

function run(file, pattern) {
  let tests = [], broken;
  try { tests = testsOf(file); } catch (e) { broken = e; }
  const selected = tests.filter((t) => t.fn && t.names.join(sep).match(new RegExp(pattern)));
  const failed = selected.filter((t) => { try { t.fn(); } catch (e) { t.error = e; } return t.error; });
  const n = { failed: failed.length, passed: selected.length - failed.length, skipped: tests.length - selected.length };
  const counts = (...states) => states.filter((s) => n[s]).map((s) => `${n[s]} ${s}`);
  const state = broken || n.failed ? "failed" : n.passed ? "passed" : "skipped";
  console.log(`\n RUN  v${version} ${process.cwd()}\n`);
  if (state === "failed") {
    console.log(` ❯ ${file} (${[`${tests.length} test${tests.length > 1 ? "s" : ""}`, ...counts("failed", "skipped")].join(" | ")}) 1ms`);
    for (const t of failed) console.log(`${"  ".repeat(t.names.length)} × ${t.names.at(-1)} 1ms`);
  }
  if (broken) console.error(`\n FAIL  ${file} [ ${file} ]\nError: ${broken.message}`);
  for (const t of failed) console.error(`\n FAIL  ${[file, ...t.names].join(" > ")}\nAssertionError: ${t.error.message}`);
  console.log(`\n Test Files  1 ${state} (1)`);
  console.log(`      Tests  ${broken ? "no tests" : `${counts("failed", "passed", "skipped").join(" | ")} (${tests.length})`}`);
  console.log(`   Start at  00:00:00\n   Duration  100ms\n`);
  process.exitCode = state === "failed" ? 1 : 0;
}

if (args[0] === "run" && args.length === 4 && args[2] === "-t") run(args[1], args[3]);
else if (args.join(" ") === "list") {
  const files = readdirSync("tests").filter((f) => f.endsWith(".test.ts")).map((f) => `tests/${f}`);
  console.log([...new Set(files.flatMap((f) => testsOf(f).filter((t) => t.fn).map((t) => [f, ...t.listed].join(" > "))))].join("\n"));
} else if (args.join(" ") === "--version") console.log(`vitest/${version} ${process.platform}-${process.arch} node-${process.version}`);
else refuse(`no answer for: ${args.join(" ")}`);
