const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = fs.readFileSync(path.join(__dirname, "../gallery/switch.js"), "utf8");
const gallery = "https://girard.in/tools/pokeprints/";
const local = "http://127.0.0.1:8765";
const id = "00000000-0000-4000-8000-000000000001";
const project = local + "/projects/" + id + "?gallery=1";

function tab(url, reply, touchPoints = 0) {
  const location = new URL(url);
  const editor = { hidden: true };
  const visited = [], probes = [];
  let poll;
  location.replace = target => visited.push(String(target));
  vm.runInNewContext(script, {
    location, URL, URLSearchParams, AbortSignal,
    navigator: { userAgent: "Macintosh", maxTouchPoints: touchPoints },
    document: { hidden: false, querySelector: () => editor, addEventListener() {} },
    setInterval(check) { poll = check; },
    fetch: async target => {
      probes.push(new URL(target));
      const ready = reply();
      if (ready === 503) return { ok: false, status: 503 };
      return { ok: true, json: async () => ({ ready }) };
    },
  });
  return { visited, probes, editor, poll: () => poll() };
}
const settle = () => new Promise(resolve => setImmediate(resolve));

test("entry checks the project, return checks the volume", async () => {
  const remote = tab(gallery + "projects/" + id + "/", () => true);
  const mac = tab(project, () => true);
  await settle();
  assert.equal(remote.probes[0].searchParams.get("project"), id);
  assert.deepEqual(remote.visited, [project + "#parts"]);
  assert.equal(mac.probes[0].search, "");
  assert.deepEqual(mac.visited, []);
});

test("collection members retain their stable key in both directions", async () => {
  const entry = tab(gallery + "projects/" + id + "/egg/", () => true);
  const exit = tab(project + "&member=egg", () => false);
  await settle();
  assert.equal(entry.probes[0].searchParams.get("member"), "egg");
  assert.deepEqual(entry.visited, [project + "&member=egg#parts"]);
  assert.deepEqual(exit.visited, [gallery + "#project=" + id + "/egg"]);
});

test("a transient failure or open editor keeps the tab local", async () => {
  let up = false;
  const mac = tab(project, () => {
    if (!up) throw new TypeError("Local server stopped");
    return true;
  });
  await settle();
  assert.deepEqual(mac.visited, []);
  up = true;
  await mac.poll();
  up = false;
  await mac.poll();
  assert.deepEqual(mac.visited, []);
  mac.editor.hidden = false;
  await mac.poll();
  assert.deepEqual(mac.visited, []);
  mac.editor.hidden = true;
  await mac.poll();
  assert.deepEqual(mac.visited, [gallery + "#project=" + id]);
});

test("touch devices and direct Mac visits do not probe the NAS", async () => {
  for (const [url, touch] of [[gallery, 5], [local + "/projects/" + id, 0]]) {
    const page = tab(url, () => true, touch);
    await settle();
    assert.deepEqual(page.probes, []);
    assert.deepEqual(page.visited, []);
  }
});

test("species and text filters intersect, including canonical keys and unassigned", () => {
  const cards = [
    { href: "https://example.test/projects/display/", textContent: "Display · Nidoran-F · Mr Mime · Type Null", dataset: { pokemon: '["nidoran f","mr mime","type null"]' } },
    { href: "https://example.test/projects/stand/", textContent: "Spare stand", dataset: { pokemon: '[""]' } },
  ];
  let filter;
  const search = { value: "Nidoran F", addEventListener(_, cb) { filter = cb; } };
  const pokemon = { dataset: { aliases: '{"nidoranf":"nidoran f"}' }, selectedIndex: 0, options: [
    { value: "All Pokémon", text: "All Pokémon" },
    { value: "nidoran f", text: "Nidoran-F" }, { value: "mr mime", text: "Mr Mime" },
    { value: "type null", text: "Type Null" }, { value: "", text: "Unassigned" },
  ], addEventListener() {} };
  const empty = {};
  const controls = { "#search": search, "#pokemon": pokemon, "#no-matches": empty };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../gallery/browse.js"), "utf8"), {
    URL, URLSearchParams, location: new URL("https://example.test/"),
    document: { querySelector: s => controls[s], querySelectorAll: () => cards },
    window: { addEventListener() {} },
  });
  for (const spelling of ["Nidoran F", "Nidoran♀", "NidoranF", "Nidoran - F", "Mr. Mime", "Type: Null"]) {
    search.value = spelling;
    filter();
    assert.deepEqual(cards.map(c => c.hidden), [false, true], spelling);
    assert.ok(new URL(cards[0].href).searchParams.get("pokemon"), spelling);
  }
  pokemon.selectedIndex = 4;
  pokemon.value = "";
  filter();
  assert.equal(empty.hidden, false);
  search.value = "";
  filter();
  assert.deepEqual(cards.map(c => c.hidden), [true, false]);
});

test("busy mount checks do not eject a followed tab", async () => {
  const mac = tab(project, () => 503);
  await settle();
  await mac.poll();
  assert.deepEqual(mac.visited, []);
});
