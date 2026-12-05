// Run alongside part-selection.cjs with Playwright available to Node.
const assert = require("node:assert/strict");
const { execFileSync, spawn } = require("node:child_process");
const { once } = require("node:events");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const { chromium } = require("playwright");

async function run() {
  const catalog = path.resolve(__dirname, "..");
  const home = await fs.mkdtemp(path.join(os.tmpdir(), "pokeprints-parity-"));
  const python = process.env.PYTHON || "python3";
  const cli = ["-B", "app.py", "--data-dir", home];
  const local = spawn(python, [...cli, "demo", "--port", "0"], { cwd: catalog });
  const stopped = once(local, "exit");
  let browser;
  try {
    let output = "";
    for await (const chunk of local.stdout.iterator({ destroyOnReturn: false })) {
      output += chunk;
      if (/http:\/\/127\.0\.0\.1:\d+\//.test(output)) break;
    }
    const origin = output.match(/http:\/\/127\.0\.0\.1:\d+/)[0];
    const snapshot = execFileSync(python, [...cli, "export-gallery"], { cwd: catalog, encoding: "utf8" }).trim();
    const publicDir = path.join(snapshot, "public");
    const headers = await fs.readFile(path.join(publicDir, "_headers"), "utf8");
    const csp = headers.match(/Content-Security-Policy: (.+)/)[1];
    browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE });
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, hasTouch: true });
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    await page.route("https://girard.in/tools/pokeprints/**", async route => {
      const url = new URL(route.request().url());
      const file = path.join(publicDir, url.pathname, url.pathname.endsWith("/") ? "index.html" : "");
      await route.fulfill({ path: file, headers: {
        "Content-Security-Policy": csp,
        "Content-Type": { ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
          ".json": "application/json", ".webp": "image/webp", ".jpg": "image/jpeg" }[path.extname(file)],
      } });
    });
    const results = [];
    for (const [url, remote] of [[origin, false], ["https://girard.in/tools/pokeprints/", true]]) {
      await page.goto(url);
      const species = page.locator(".species-card").filter({ hasText: "Togepi" });
      await species.waitFor();
      const sprite = await species.locator(".sprite").evaluate(el => getComputedStyle(el).backgroundPosition);
      await page.locator("#search").fill("Togepi");
      await page.waitForFunction(() => new URL(location.href).searchParams.get("q") === "Togepi");
      await species.click();
      const card = page.locator("#cards a").first();
      await card.waitFor();
      const title = await card.locator("strong").innerText();
      await card.click();
      await page.waitForFunction(() => document.querySelector("#photos .hero-photo")?.naturalWidth > 0);
      const photo = await page.locator(".hero-photo").getAttribute("alt");
      assert.equal(await page.locator('[data-tab="parts"]').isVisible(), !remote);
      assert.equal(await page.locator("#edit").isVisible(), !remote);
      await page.locator('[data-tab="files"]').click();
      await page.locator("#files .file").first().waitFor();
      const files = await page.locator("#files .file > span:first-child").allTextContents();
      assert.equal(await page.getByText("Show in Finder", { exact: true }).count() > 0, !remote);
      await page.locator("#project-back").click();
      await page.locator("#cards a").first().waitFor();
      assert.equal(new URL(page.url()).searchParams.get("pokemon"), "togepi");
      assert.equal(await page.locator("#search").inputValue(), "Togepi");
      results.push({ sprite, title, photo, files });
    }
    assert.deepEqual(results[0], results[1]);
    // Exercise the actual manual handoff and return without a real NAS or personal catalog.
    const hostedCover = await page.locator("#cards a").first().getAttribute("href");
    await page.addInitScript(() => {
      Object.defineProperty(navigator, "userAgent", { get: () => "Macintosh" });
      Object.defineProperty(navigator, "maxTouchPoints", { get: () => 0 });
    });
    let connected = false;
    let blockRemoteProbe = true;
    let localDetailReads = 0;
    await page.route("http://127.0.0.1:8765/**", async route => {
      const url = new URL(route.request().url());
      if (url.pathname === "/api/gallery-ready") {
        if (blockRemoteProbe && route.request().frame().url().startsWith("https:")) return route.abort();
        return route.fulfill({ json: { ready: connected }, headers: {
          "Access-Control-Allow-Origin": "https://girard.in", "Access-Control-Allow-Private-Network": "true",
        } });
      }
      if (url.pathname.startsWith("/api/projects/")) localDetailReads++;
      const response = await page.request.get(origin + url.pathname + url.search);
      return route.fulfill({ response });
    });
    await page.goto(hostedCover);
    await page.locator("#handoff").click();
    await page.waitForURL(hostedCover);
    await page.locator("#photos .hero-photo").waitFor();
    assert.equal(localDetailReads, 0);
    connected = true;
    await page.locator("#handoff").click();
    await page.waitForURL(url => url.searchParams.get("gallery") === "1");
    await page.locator("#parts").waitFor();
    assert.ok(localDetailReads > 0);
    connected = false;
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await page.waitForURL(hostedCover);
    await page.locator("#photos .hero-photo").waitFor();
    blockRemoteProbe = false;
    connected = true;
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await page.waitForURL(url => url.searchParams.get("gallery") === "1");
    await page.locator("#parts").waitFor();
    assert.equal(new URL(page.url()).searchParams.get("pokemon"), "togepi");
    assert.deepEqual(errors, []);
    console.log("Shared sprite, search, project, photo, inventory, back navigation and local-only controls passed.");
  } finally {
    if (browser) await browser.close();
    local.kill();
    await stopped;
    await fs.rm(home, { recursive: true, force: true });
  }
}
run().catch(err => { console.error(err); process.exitCode = 1; });
