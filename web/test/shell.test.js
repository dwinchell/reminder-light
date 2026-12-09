import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { loginErrorText } from "../shell/login.js";

test("sign-in errors say what to do", () => {
  assert.equal(loginErrorText({ status: 401 }), "Wrong password.");
  assert.match(loginErrorText({ status: 429 }), /Wait a few minutes/);
  assert.match(loginErrorText({ status: 0 }), /Can't reach the server/);
  assert.equal(loginErrorText({ status: 500, message: "boom" }), "boom");
});

// Every app file must be in the service worker's precache list, or the app
// would fail to start offline after a file is added.
function appFiles(dir = ".") {
  const files = [];
  for (const name of readdirSync(dir)) {
    if (["node_modules", "test", "icons"].includes(name)) {
      continue;
    }
    const path = join(dir, name);
    if (statSync(path).isDirectory()) {
      files.push(...appFiles(path));
    } else if (/\.(js|css|html|webmanifest)$/.test(name) && name !== "sw.js") {
      files.push(path.replace(/^\.\//, ""));
    }
  }
  return files;
}

test("the service worker precaches every app file", () => {
  const sw = readFileSync("sw.js", "utf8");
  const listed = new Set([...sw.matchAll(/^\s+"([^"]+)",$/gm)].map((m) => m[1]));
  const missing = appFiles().filter((file) => !listed.has(file));
  assert.deepEqual(missing, []);
  for (const file of listed) {
    if (file !== "./") {
      assert.ok(statSync(file).isFile(), `${file} is listed but missing`);
    }
  }
});

test("index.html links the manifest and the manifest icons exist", () => {
  assert.match(readFileSync("index.html", "utf8"), /rel="manifest"/);
  const manifest = JSON.parse(readFileSync("manifest.webmanifest", "utf8"));
  for (const icon of manifest.icons) {
    assert.ok(statSync(icon.src).isFile());
  }
});
