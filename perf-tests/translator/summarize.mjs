// Measurement only: reads what the pipeline example and the test harness write.
// Runs under Bun or Node.
//
//   summarize.mjs log <run.log>                         a run's cost as JSON
//   summarize.mjs compare <a/texts.json> <b/texts.json> [changed.json]
//   summarize.mjs pages <texts.json> <pages.json>       the harness's pages file
//   summarize.mjs vram <vram.csv>                       nvidia-smi samples, in MiB

import { readFileSync, writeFileSync } from "node:fs";

const [command, ...args] = process.argv.slice(2);
const strip = (text) => text.replace(/\x1b\[[0-9;]*m/g, "");
const round = (value) => Math.round(value * 10) / 10;

function log(path) {
  const lines = strip(readFileSync(path, "utf8")).split(/\r?\n/);
  const sums = {
    replies: 0,
    prompt_tokens: 0,
    reused: 0,
    output_tokens: 0,
    passes: 0,
    batches: 0,
    drafted: 0,
    accepted: 0,
    guessed: 0,
    kept: 0,
    tokenize_ms: 0,
    prompt_ms: 0,
    reply_ms: 0,
    draft_ms: 0,
    decode_ms: 0,
    process_ms: 0,
    pick_ms: 0,
    cut_off: 0,
  };
  const contexts = [];
  const stages = {};
  const failures = [];
  let ended = null;
  let seen = new Set();
  for (const line of lines) {
    const reply = line.match(/koharu_perf: reply (.*)$/);
    if (reply) {
      // The same event can be printed twice.
      if (seen.has(reply[1])) continue;
      seen.add(reply[1]);
      const fields = Object.fromEntries(
        [...reply[1].matchAll(/(\w+)=(\S+)/g)].map(([, key, value]) => [key, value]),
      );
      sums.replies += 1;
      for (const key of Object.keys(sums)) {
        if (key in fields) sums[key] += Number(fields[key]);
      }
      if (fields.length === "true") sums.cut_off += 1;
      continue;
    }
    const context = line.match(/\bn_ctx\s+=\s+(\d+)/);
    if (context && /llama_context/.test(line)) {
      contexts.push({ n_ctx: Number(context[1]), buffers: {} });
      continue;
    }
    const buffer = line.match(/(\S+)\s+(compute|KV|RS|output|model) buffer size\s*=\s*([\d.]+) MiB/);
    if (buffer) {
      const [, device, kind, size] = buffer;
      if (kind === "model") {
        contexts.push({ model: true, buffers: { [`${device} model`]: Number(size) } });
      } else if (contexts.length) {
        const buffers = contexts[contexts.length - 1].buffers;
        const total = (buffers[`${device} ${kind}`] ?? 0) + Number(size);
        buffers[`${device} ${kind}`] = Math.round(total * 100) / 100;
      }
      continue;
    }
    const event = line.match(/^\s*([\d.]+)s page (\d+) (\w+) (started|finished)\s*$/);
    if (event) {
      const [, at, page, stage, what] = event;
      const entry = (stages[stage] ??= { first: null, last: null, busy: 0, open: {}, pages: 0 });
      if (what === "started") {
        entry.first ??= Number(at);
        entry.open[page] = Number(at);
      } else {
        entry.last = Number(at);
        if (page in entry.open) {
          entry.busy += Number(at) - entry.open[page];
          entry.pages += 1;
          delete entry.open[page];
        }
      }
      continue;
    }
    const failed = line.match(/^\s*([\d.]+)s page (\d+) (.*)$/);
    if (failed) failures.push(line.trim());
    const end = line.match(/^\s*([\d.]+)s ended: (.*)$/);
    if (end) ended = { seconds: Number(end[1]), outcome: end[2] };
  }
  for (const key of ["tokenize_ms", "prompt_ms", "reply_ms"]) sums[key] = round(sums[key]);
  const spans = Object.fromEntries(
    Object.entries(stages).map(([stage, entry]) => [
      stage,
      {
        pages: entry.pages,
        from: entry.first,
        to: entry.last,
        wall_seconds: entry.first === null || entry.last === null ? null : round(entry.last - entry.first),
        summed_seconds: round(entry.busy),
      },
    ]),
  );
  return { replies: sums, stages: spans, ended, failures, contexts };
}

function compare(first, second, out) {
  const [a, b] = [first, second].map((path) => JSON.parse(readFileSync(path, "utf8")));
  const result = {
    pages: Math.min(a.length, b.length),
    pages_a: a.length,
    pages_b: b.length,
    lines: 0,
    sources_differ: 0,
    block_counts_differ: 0,
    untranslated_a: 0,
    untranslated_b: 0,
    translations_same: 0,
    translations_changed: 0,
    pages_changed: 0,
  };
  const changed = [];
  for (let page = 0; page < result.pages; page += 1) {
    const [left, right] = [a[page].texts, b[page].texts];
    if (left.length !== right.length) result.block_counts_differ += 1;
    let differs = false;
    for (let at = 0; at < Math.min(left.length, right.length); at += 1) {
      result.lines += 1;
      if (left[at].source !== right[at].source) result.sources_differ += 1;
      if (left[at].translation == null) result.untranslated_a += 1;
      if (right[at].translation == null) result.untranslated_b += 1;
      if (left[at].translation === right[at].translation) {
        result.translations_same += 1;
      } else {
        result.translations_changed += 1;
        differs = true;
        changed.push({
          page: page + 1,
          page: a[page].page ?? a[page].file,
          text: at + 1,
          source: left[at].source,
          a: left[at].translation,
          b: right[at].translation,
        });
      }
    }
    if (differs) result.pages_changed += 1;
  }
  if (out) writeFileSync(out, JSON.stringify(changed, null, 2));
  return result;
}

function pages(texts, out) {
  const all = JSON.parse(readFileSync(texts, "utf8"))
    .map((page) => page.texts.map((text) => text.source).filter((source) => source.trim() !== ""))
    .filter((page) => page.length > 0);
  writeFileSync(out, JSON.stringify(all, null, 1));
  return { pages: all.length, texts: all.reduce((sum, page) => sum + page.length, 0) };
}

function vram(path) {
  const values = readFileSync(path, "utf8")
    .split(/\r?\n/)
    .map((line) => Number.parseFloat(line.split(",").pop()))
    .filter((value) => Number.isFinite(value))
    .sort((x, y) => x - y);
  if (!values.length) return { samples: 0 };
  return {
    samples: values.length,
    min: values[0],
    median: values[Math.floor(values.length / 2)],
    max: values[values.length - 1],
  };
}

const commands = { log, compare, pages, vram };
if (!(command in commands)) {
  console.error("usage: summarize.mjs log|compare|pages|vram <files>");
  process.exit(2);
}
console.log(JSON.stringify(commands[command](...args), null, 2));
