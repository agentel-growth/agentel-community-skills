#!/usr/bin/env node
// Regenerates receipts/MANIFEST.sha256 over the published artifact set.
// Hashes raw file bytes; run after verify.mjs so the receipts are current.
//
//   node scripts/verify.mjs --out receipts
//   node scripts/manifest.mjs

import { createHash } from "node:crypto";
import { readdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";

const roots = ["schema", "fixtures", "receipts", "scripts/verify.mjs", "scripts/manifest.mjs"];

async function walk(path) {
  const entries = await readdir(path, { withFileTypes: true }).catch(() => null);
  if (!entries) return [path];
  const out = [];
  for (const e of entries) out.push(...(await walk(join(path, e.name))));
  return out;
}

const files = [];
for (const root of roots) {
  if (root.endsWith(".mjs")) files.push(root);
  else files.push(...(await walk(root)));
}

const lines = [];
for (const file of files.sort()) {
  if (file.endsWith("MANIFEST.sha256")) continue;
  const bytes = await readFile(file);
  lines.push(`${createHash("sha256").update(bytes).digest("hex")}  ${file.replaceAll("\\", "/")}`);
}

const text = lines.join("\n") + "\n";
await writeFile("receipts/MANIFEST.sha256", text);
console.log(`wrote receipts/MANIFEST.sha256 (${lines.length} files)`);
console.log(text);
