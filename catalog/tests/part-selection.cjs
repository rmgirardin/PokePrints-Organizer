// Run with Playwright available to Node: node tests/part-selection.cjs
const assert = require("node:assert/strict");
const { execFileSync, spawn } = require("node:child_process");
const { once } = require("node:events");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const { chromium } = require("playwright");

async function run() {
  const home = await fs.mkdtemp(path.join(os.tmpdir(), "pokeprints-part-"));
  const server = spawn("python3", ["-u", "app.py", "--data-dir", home, "demo", "--port", "0"], {
    cwd: path.resolve(__dirname, ".."), stdio: ["ignore", "pipe", "inherit"],
  });
  const stopped = once(server, "exit");
  let browser;
  try {
    let output = "";
    for await (const chunk of server.stdout.iterator({ destroyOnReturn: false })) {
      output += chunk;
      if (/http:\/\/127\.0\.0\.1:\d+\//.test(output)) break;
    }
    const origin = output.match(/http:\/\/127\.0\.0\.1:\d+/)[0];
    const { projects } = await (await fetch(origin + "/api/browse?pokemon=togepi")).json();
    const project = projects[0];
    browser = await chromium.launch({
      executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE,
      args: ["--enable-unsafe-swiftshader", "--use-angle=swiftshader"],
    });
    const page = await browser.newPage();
    let modelRequests = 0;
    page.on("request", (r) => { if (r.url().endsWith("/stl")) modelRequests++; });
    await page.goto(origin + "/projects/" + project.id + "#parts");
    await page.waitForFunction(() => document.querySelector("#mesh-info").textContent.includes("triangles"));
    const options = await page.locator("#part option").allTextContents();

    await page.click("#edit");
    await page.locator("[name=title]").fill("Unsaved title");
    await page.click("#reload-metadata");
    assert.equal(await page.locator("#editor").isVisible(), true);
    assert.equal(await page.locator("[name=title]").inputValue(), "Unsaved title");
    assert.match(await page.locator("#notice").textContent(), /Save or cancel/);
    await page.click("#cancel");

    for (const duringLoad of [false, true]) {
      const target = options[duringLoad ? 0 : 1];
      const title = duringLoad ? "Save during load" : "Save after load";
      await page.evaluate((delayModel) => {
        const fetchOriginal = window.fetch.bind(window);
        window.releaseDetail = window.releaseModel = null;
        window.fetch = async (url, options) => {
          const response = await fetchOriginal(url, options);
          if (String(url).endsWith("?cached=1"))
            await new Promise(resolve => { window.releaseDetail = resolve; });
          if (delayModel && String(url).endsWith("/stl"))
            await new Promise(resolve => { window.releaseModel = resolve; });
          return response;
        };
        window.restoreFetch = () => { window.fetch = fetchOriginal; };
      }, duringLoad);
      const count = modelRequests;
      await page.click("#edit");
      await page.locator("[name=title]").fill(title);
      await page.click('#editor button[type="submit"]');
      await page.waitForFunction(() => !!window.releaseDetail);
      await page.selectOption("#part", target);
      if (duringLoad) await page.waitForFunction(() => !!window.releaseModel);
      else await page.waitForFunction(() => document.querySelector("#mesh-info").textContent.includes("triangles"));
      await page.evaluate(() => window.releaseDetail());
      await page.waitForFunction((title) => document.querySelector("#title").textContent === title, title);
      await page.evaluate(() => { window.releaseModel?.(); window.restoreFetch(); });
      await page.waitForFunction(() => document.querySelector("#mesh-info").textContent.includes("triangles"));
      assert.equal(await page.locator("#part").inputValue(), target);
      assert.equal(await page.locator("#part-path").textContent(), target);
      assert.equal(await page.locator("canvas").count(), 1);
      assert.equal(await page.locator("#mesh-info").textContent(),
        duringLoad ? "5,616 triangles" : "1,728 triangles");
      assert.equal(modelRequests, count + 1);
    }
    const count = modelRequests;
    await page.locator("canvas").evaluate((canvas) => { canvas.dataset.original = "yes"; });
    for (const missing of [1, 0]) {
      // Simulate a scan changing availability in this disposable catalog.
      execFileSync("python3", ["-c", [
        "import sqlite3, sys",
        "with sqlite3.connect(sys.argv[1]) as db:",
        "    db.execute('UPDATE projects SET missing=? WHERE id=?', (int(sys.argv[2]), sys.argv[3]))",
      ].join("\n"), path.join(home, "catalog.sqlite3"), String(missing), project.id]);
      const title = missing ? "Missing original" : "Original restored";
      await page.click("#edit");
      await page.locator("[name=title]").fill(title);
      await page.click('#editor button[type="submit"]');
      await page.waitForFunction((title) => document.querySelector("#title").textContent === title, title);
      assert.equal(await page.locator("#part-actions button").count(), 2);
      assert.equal(await page.locator("#part-actions button:disabled").count(), missing ? 2 : 0);
      assert.equal(await page.locator("canvas[data-original=yes]").count(), 1);
      assert.equal(modelRequests, count);
    }
    execFileSync("python3", ["-c", [
      "import sqlite3, sys",
      "with sqlite3.connect(sys.argv[1]) as db:",
      "    db.execute('UPDATE projects SET metadata=? WHERE id=?', (sys.argv[2], sys.argv[3]))",
    ].join("\n"), path.join(home, "catalog.sqlite3"), JSON.stringify({title: "Egg\nStand"}), project.id]);
    await page.reload();
    await page.click("#edit");
    assert.equal(await page.locator("[name=title]").isDisabled(), true);
    assert.equal(await page.evaluate(() => document.activeElement.name), "tags");
    await page.locator("[name=tags]").fill("Pikachu");
    const saved = page.waitForResponse(r => r.url().endsWith("/edit"));
    await page.click('#editor button[type="submit"]');
    assert.equal((await saved).status(), 200);
    await page.waitForFunction(() => document.querySelector("#project-meta").textContent.includes("Pikachu"));
    assert.equal(await page.locator("#title").textContent(), "Egg\nStand");
    console.log("Delayed saves preserved the selected preview and refreshed original-file actions.");
  } finally {
    if (browser) await browser.close();
    server.kill();
    await stopped;
    await fs.rm(home, { recursive: true, force: true });
  }
}

run().catch((error) => { console.error(error); process.exitCode = 1; });
