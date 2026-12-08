import fs from "node:fs";
import path from "node:path";
import process from "node:process";
import { execFileSync } from "node:child_process";
import { zip } from "./stored-zip.mjs";

// Packs the AI selector of the ViVeSec "AI" tab (ai_select/) for the ViVeSec,
// like the bootloaders: dist/ai-select/page/ (the static files + version.json)
// and dist/ai-select/ai-select-<version>.zip. Nothing is built: the page is
// plain HTML and JavaScript.
//
// The page is the same for every release channel, so it carries a version of
// its own (ai_select/VERSION), not the box's release label. Raise it with
// every change sent to the ViVeSec. It is packed only from committed files, so
// the commit in version.json names exactly what was shipped.

const source = path.resolve("ai_select");
const outDir = path.resolve("dist/ai-select");
const pageDir = path.join(outDir, "page");
const SHIPPED = ["index.html", "ai-select.js", "README.md", "img"];

const fail = (message) => {
  console.error(`[ai-select] ${message}`);
  process.exit(1);
};

function git(...args) {
  try {
    return execFileSync("git", args, { encoding: "utf-8" }).trim();
  } catch {
    return null;
  }
}

for (const name of SHIPPED) {
  if (!fs.existsSync(path.join(source, name))) fail(`ai_select/${name} not found`);
}
const version = fs.readFileSync(path.join(source, "VERSION"), "utf-8").trim();
if (!/^\d+\.\d+\.\d+$/.test(version)) fail(`ai_select/VERSION must be X.Y.Z, got "${version}"`);

const html = fs.readFileSync(path.join(source, "index.html"), "utf-8");
// The ViVeSec page refuses inline scripts; everything else comes from this folder.
if (/<script(?![^>]*\bsrc=)[^>]*>/i.test(html)) fail("index.html has an inline script");
const references = [...html.matchAll(/\s(?:src|href)="([^"#][^"]*)"/gi)].map((m) => m[1]);
for (const ref of references) {
  if (!/^\.\/(?:ai-select\.js|img\/[a-z0-9-]+\.webp)$/.test(ref)) {
    fail(`index.html references ${ref}: only ./ai-select.js and ./img/*.webp are shipped`);
  }
  if (!fs.existsSync(path.join(source, ref))) fail(`index.html references a missing ${ref}`);
}

const commit = git("rev-parse", "HEAD");
if (!commit) fail("no git commit: the package must name the commit it comes from");
if (git("status", "--porcelain", "--", "ai_select")) {
  fail("ai_select/ has uncommitted changes: commit them first");
}

fs.rmSync(outDir, { recursive: true, force: true });
fs.mkdirSync(pageDir, { recursive: true });
for (const name of SHIPPED) {
  fs.cpSync(path.join(source, name), path.join(pageDir, name), { recursive: true });
}
const record = {
  kind: "vivesec-ai-select",
  version,
  protocol: 1,
  commit,
  built_at: new Date().toISOString().replace(/\.\d+Z$/, "Z"),
};
fs.writeFileSync(path.join(pageDir, "version.json"), `${JSON.stringify(record, null, 2)}\n`);

const zipName = `ai-select-${version}.zip`;
const files = zip(pageDir, path.join(outDir, zipName));
console.log(`[ai-select] ${version} (${commit.slice(0, 7)}): ${zipName} (${files} files)`);
