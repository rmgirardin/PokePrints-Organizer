const $ = (id) => document.getElementById(id);
const node = (tag, text, cls) => {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
};
let project,
  viewer,
  activePart,
  modelDownload,
  requestedPart,
  loadNumber = 0;
const base = new URL(document.baseURI);
const published = base.pathname !== "/";
const route = location.pathname.slice(base.pathname.length).split("/");
const projectId = route[0] === "projects" ? route[1] : null;
const member = (published && route[2]) || new URLSearchParams(location.search).get("member");
function projectUrl(id, key, query) {
  const url = new URL("projects/" + encodeURIComponent(id), base);
  url.search = query;
  url.searchParams.delete("member");
  if (published) url.pathname += key ? "/" + encodeURIComponent(key) + "/" : "/";
  else if (key) url.searchParams.set("member", key);
  return url;
}
const endpoint = (id) => "/api/projects/" + encodeURIComponent(id);
const asset = (f) =>
  published ? new URL("photos/" + f.asset + ".jpg", base).href : "/assets/" + f.asset + "/" + f.path.split(".").pop().toLowerCase();
const format = new Intl.NumberFormat();
function notice(message = "") {
  $("notice").textContent = message;
  $("notice").hidden = !message;
}
async function request(url, data, signal) {
  const options =
    data === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(data),
        };
  const res = await fetch(url, { ...options, signal });
  const json = await res.json();
  if (!res.ok) throw new Error(json.error || "Request failed.");
  return json;
}
const params = new URLSearchParams(location.search);
const group = params.get("pokemon");
function browseUrl(pokemon, query) {
  const url = new URL(base);
  if (params.get("gallery") === "1") url.searchParams.set("gallery", "1");
  if (pokemon !== null) url.searchParams.set("pokemon", pokemon);
  if (query) url.searchParams.set("q", query);
  return url;
}
function countLabel(count, noun) {
  return format.format(count) + " " + noun + (count === 1 ? "" : "s");
}
function thumbnail(img, file) {
  img.loading = "lazy";
  img.decoding = "async";
  if (published) { img.src = asset(file); return; }
  img.onerror = () => {
    img.onerror = null;
    img.src = asset(file);
  };
  img.src = "/thumbnails/" + file.asset + ".jpg";
}
function speciesCard(g, query) {
  const card = node("a", undefined, "card species-card");
  card.href = browseUrl(g.key, query);
  const icon = node("span", undefined, g.number ? "sprite" : "unknown-sprite");
  icon.setAttribute("aria-hidden", "true");
  if (g.number) {
    icon.style.backgroundPosition =
      -80 * (g.number % 12) + "px " + -60 * Math.floor(g.number / 12) + "px";
  } else icon.textContent = "?";
  const body = node("div");
  body.append(
    node("strong", g.name),
    node("p", countLabel(g.count, "project"), "meta"),
  );
  card.append(icon, body);
  return card;
}
function projectCard(p, query) {
  const card = node("a", undefined, "card");
  card.href = projectUrl(p.id, p.member, browseUrl(group, query).search);
  if (p.cover) {
    const img = node("img");
    img.alt = "";
    thumbnail(img, { asset: p.cover, path: "cover." + p.coverExt });
    card.append(img);
  } else card.append(node("span", "No cover photo", "empty-cover"));
  const body = node("div", undefined, "card-body");
  body.append(
    node("strong", p.title),
    node(
      "p",
      [
        p.collection || p.folder,
        countLabel(p.fileCount, "file"),
        countLabel(p.stlCount, "STL file"),
        p.missing ? "Missing from last scan" : "",
      ]
        .filter(Boolean)
        .join(" · "),
      "meta",
    ),
  );
  card.append(body);
  return card;
}
async function library() {
  let pending, timer;
  const search = $("search"),
    cards = $("cards");
  search.value = params.get("q") || "";
  cards.classList.toggle("species-grid", group === null);
  $("library").hidden = false;
  $("browse-back").hidden = group === null;
  $("browse-back").href = browseUrl(null, search.value);
  $("library-title").textContent = group === null ? "Pokémon" : "Projects";
  async function refresh() {
    const controller = (pending = new AbortController());
    const query = search.value.trim();
    const url = browseUrl(group, query);
    if (published && location.hash.startsWith("#project=")) url.hash = location.hash;
    history.replaceState(null, "", url);
    try {
      const data = published
        ? await (await import("./snapshot-data.js")).browseSnapshot(group, query)
        : await request("/api/browse" + url.search, undefined, controller.signal);
      if (controller.signal.aborted) return;
      const entries = data.groups || data.projects;
      if (group !== null) {
        $("library-title").textContent = data.name;
        document.title = data.name + " · PokePrints";
      }
      cards.replaceChildren(
        ...entries.map((entry) =>
          group === null
            ? speciesCard(entry, query)
            : projectCard(entry, query),
        ),
      );
      if (!entries.length) cards.append(node("p", "No matches."));
      const status = countLabel(
        entries.length,
        group === null ? "group" : "project",
      );
      $("source-state").textContent = [
        status,
        ...(data.sources || []).map(
          (s) =>
            s.root.split("/").pop() +
            " · Last scan " +
            new Date(s.scanned).toLocaleString(),
        ),
      ].join(" · ");
      const warnings = (data.sources || []).flatMap((s) => s.warnings);
      $("warnings").hidden = !warnings.length;
      $("warnings")
        .querySelector("ul")
        .replaceChildren(...warnings.map((w) => node("li", w)));
      notice();
    } catch (e) {
      if (!controller.signal.aborted) notice(e.message);
    }
  }
  search.oninput = () => {
    pending?.abort();
    clearTimeout(timer);
    timer = setTimeout(refresh, 100);
  };
  await refresh();
}
function photos() {
  const wrap = $("photos");
  wrap.replaceChildren();
  const images = project.files.concat(project.sharedPhotos).filter(
    (f) => f.mime?.startsWith("image/") && f.asset,
  );
  if (!images.length) return wrap.append(node("p", "No cached photos."));
  const large = node("img", undefined, "hero-photo"),
    caption = node("p", undefined, "meta");
  const filters = node("div", undefined, "thumbs");
  filters.setAttribute("aria-label", "Photo categories");
  const thumbs = node("div", undefined, "thumbs");
  const category = (f) => project.photos?.[f.path]?.category || "Other";
  const categorized = Object.keys(project.photos || {}).length > 0;
  function select(f) {
    large.src = asset(f);
    large.alt = project.title + " — " + f.path;
    caption.textContent = [project.member && project.sharedPaths.includes(f.path) ? "Collection photo" : "", f.path, ...(project.photos?.[f.path]?.pokemon || []),
      f.stale ? "Last saved preview" : ""].filter(Boolean).join(" · ");
    for (const b of thumbs.children)
      b.setAttribute("aria-pressed", String(b.dataset.path === f.path));
  }
  const species = node("select");
  const pictured = (f) => project.photos?.[f.path]?.pokemon || [];
  const matching = () => images.filter((f) => !species.value || pictured(f).includes(species.value));
  function showCategory(first) {
    const list = matching().filter((f) => category(f) === category(first));
    thumbs.replaceChildren();
    for (const f of list.length > 1 ? list : []) {
      const b = node("button"), img = node("img");
      thumbnail(img, f);
      img.alt = f.path;
      b.dataset.path = f.path;
      b.onclick = () => select(f);
      b.append(img);
      thumbs.append(b);
    }
    for (const b of filters.children)
      b.setAttribute("aria-pressed", String(b.dataset.category === category(first)));
    select(first);
  }
  function refreshAlbum() {
    const available = matching();
    filters.replaceChildren();
    if (categorized) {
      for (const name of ["Full renders", "Clay", "Other"]) {
        const list = available.filter((f) => category(f) === name);
        if (!list.length) continue;
        const b = node("button", name + " (" + list.length + ")");
        b.dataset.category = name;
        b.onclick = () => showCategory(list[0]);
        filters.append(b);
      }
    }
    const first = available.find((f) => f.path === project.coverPath) ||
      available.find((f) => category(f) === "Full renders") || available[0];
    showCategory(first);
  }
  const names = [...new Set(images.flatMap(pictured))].sort();
  if (names.length > 1 && names.some((name) => images.some((f) => !pictured(f).includes(name)))) {
    const label = node("label", "Pokémon in photo");
    species.append(new Option("All Pokémon", ""), ...names.map((n) => new Option(n, n)));
    species.onchange = refreshAlbum;
    label.append(species);
    wrap.append(label);
  }
  if (categorized) wrap.append(filters);
  wrap.append(large, caption, thumbs);
  refreshAlbum();
}
function disposePart() {
  loadNumber++;
  activePart = null;
  modelDownload?.abort();
  viewer?.dispose();
  viewer = null;
}
async function partChanged(explicit = false) {
  disposePart();
  const token = loadNumber,
    f = project.files.find((f) => f.path === $("part").value);
  activePart = f;
  $("part-path").textContent = f?.path || "";
  $("part-actions").replaceChildren(...(f ? fileActions(f) : []));
  $("mesh-info").textContent = "";
  $("reset").disabled = true;
  const load = $("load-part");
  load.hidden = true;
  if (!f?.asset) {
    $("viewer-state").textContent = f
      ? "Preview unavailable offline."
      : "No STL files in this project.";
    return;
  }
  if (!explicit && (f.size > 25 * 1024 * 1024 || f.stale)) {
    $("viewer-state").textContent = "";
    load.textContent = "Load preview" + (f.stale ? " (last saved)" : " (" + Math.ceil(f.size / 1048576) + " MiB)");
    load.hidden = false;
    load.onclick = () => partChanged(true);
    return;
  }
  $("viewer-state").textContent = "Loading part…";
  modelDownload = new AbortController();
  try {
    const [module, res] = await Promise.all([
      import("/viewer.js"),
      fetch(asset(f), { signal: modelDownload.signal }),
    ]);
    if (!res.ok) throw new Error("Cached preview unavailable.");
    const bytes = await res.arrayBuffer();
    if (token !== loadNumber) return;
    viewer = module.inspect($("canvas-wrap"), bytes, () => {
      if (token !== loadNumber) return;
      disposePart();
      $("mesh-info").textContent = "";
      $("reset").disabled = true;
      $("viewer-state").textContent = "3D preview interrupted.";
      load.textContent = "Reload preview";
      load.hidden = false;
      load.onclick = () => partChanged(true);
    });
    $("mesh-info").textContent = format.format(viewer.triangles) + " triangles";
    $("viewer-state").textContent = f.stale ? "Last saved preview" : "";
    $("reset").disabled = false;
  } catch (e) {
    if (token === loadNumber)
      $("viewer-state").textContent =
        "Could not display this STL. " + e.message;
  }
}
function fileActions(f) {
  if (published) return [];
  const buttons = [];
  for (const [action, title] of [
    ["open", "Open file"],
    ["reveal", "Show in Finder"],
  ]) {
    if (action === "open" && !f.canOpen) continue;
    const b = node("button", title);
    b.disabled = project.missing;
    b.onclick = async () => {
      try {
        await request(endpoint(project.id) + "/" + action, { path: f.path });
        notice();
      } catch (e) {
        notice(e.message);
      }
    };
    buttons.push(b);
  }
  return buttons;
}
function showFiles() {
  const el = $("files");
  el.replaceChildren();
  const shared = new Set(project.member ? [] : project.sharedPaths);
  const sharedFiles = node("details", undefined, "folder");
  if (shared.size) {
    sharedFiles.open = true;
    sharedFiles.append(node("summary", "Shared collection files (" + shared.size + ")"));
    el.append(sharedFiles);
  }
  const dirs = new Map();
  for (const f of project.files) {
    const hierarchy = f.path.split("/"),
      name = hierarchy.pop();
    let key = shared.has(f.path) ? "shared" : "project",
      parent = shared.has(f.path) ? sharedFiles : el;
    for (const sub of hierarchy) {
      key += "/" + sub;
      if (!dirs.has(key)) {
        const dir = node("details", undefined, "folder");
        dir.open = true;
        dir.append(node("summary", sub));
        parent.append(dir);
        dirs.set(key, dir);
      }
      parent = dirs.get(key);
    }
    const row = node("div", undefined, "file"),
      label = node("span", name);
    label.append(
      node(
        "small",
        format.format(f.size) +
          " bytes" +
          (f.stale
            ? " · Last saved preview"
            : !published && f.mime && !f.asset
              ? " · Preview unavailable offline"
              : ""),
      ),
    );
    const actions = node("span", undefined, "file-actions");
    if (f.mime === "model/stl" && f.asset) {
      const inspect = node("button", "Inspect part");
      inspect.onclick = () => {
        requestedPart = f.path;
        $("part").value = f.path;
        location.hash = "parts";
      };
      actions.append(inspect);
    }
    actions.append(...fileActions(f));
    row.append(label, actions);
    parent.append(row);
  }
  if (!project.files.length) el.append(node("p", "No files in this project."));
}
function tab(name) {
  for (const button of $("tabs").children) {
    const active = button.dataset.tab === name;
    button.setAttribute("aria-pressed", String(active));
    $(button.dataset.tab).hidden = !active;
  }
  if (name === "parts") {
    const explicit = requestedPart === $("part").value;
    requestedPart = undefined;
    partChanged(explicit);
  } else {
    disposePart();
    if (name === "photos" && !$("photos").childElementCount) photos();
    if (name === "files" && !$("files").childElementCount) showFiles();
  }
}
async function detail(id) {
  const refreshed = published
    ? await request(new URL("project.json", projectUrl(id, member, "")))
    : await request(endpoint(id) + "?cached=1" + (member ? "&member=" + encodeURIComponent(member) : ""));
  const previousPart = project?.id === id ? $("part").value : "";
  project = refreshed;
  $("project-back").href = browseUrl(group, params.get("q"));
  $("project-back").textContent = group === null ? "← Pokémon" : "← Projects";
  document.title = project.title + " · PokePrints";
  $("title").textContent = project.title;
  const stls = project.files.filter((f) => f.mime === "model/stl");
  $("project-meta").textContent = [
    project.collection,
    ...project.tags,
    ...(project.keywords || []),
    project.fileCount + " files",
    stls.length + " STL files",
  ].filter(Boolean).join(" · ");
  $("location").hidden = published;
  if (!published) $("location").textContent =
    (project.missing ? "Missing from last scan" : "Cached inventory") +
    " · " +
    project.root +
    "/" +
    project.folder;
  $("part").replaceChildren(...stls.map((f) => new Option(f.path, f.path)));
  $("part").disabled = !stls.length;
  if (stls.some(f => f.path === previousPart)) $("part").value = previousPart;
  $("part").onchange = () => partChanged(true);
  $("reset").onclick = () => viewer?.reset();
  $("project").hidden = false;
  $("files").replaceChildren();
  $("photos").replaceChildren();
  const related = $("related");
  related.hidden = !project.members.length;
  related.replaceChildren();
  $("edit").hidden = published || Boolean(member);
  document.querySelector('[data-tab="parts"]').hidden = published;
  if (published && /Macintosh/.test(navigator.userAgent) && !navigator.maxTouchPoints) {
    const target = new URL("/projects/" + id, "http://127.0.0.1:8765");
    target.search = browseUrl(group, params.get("q")).search;
    target.searchParams.set("gallery", "check");
    if (member) target.searchParams.set("member", member);
    target.hash = "parts";
    $("handoff").href = target;
    $("handoff").hidden = false;
  }
  if (project.members.length) {
    const urlFor = key => projectUrl(id, key, location.search);
    const siblings = project.members.filter((m) => m.key !== member);
    function addSection(title, entries) {
      if (!entries.length) return;
      const list = node("ul");
      for (const entry of entries) {
        const item = node("li"), link = node("a", entry.title);
        link.href = urlFor(entry.key);
        item.append(link);
        list.append(item);
      }
      related.append(node("h2", title), list);
    }
    if ((project.joint && !member) || (member && project.tags.length > 1)) {
      const focus = group?.normalize("NFKD").toLowerCase()
        .replace(/♀/g, " f ").replace(/♂/g, " m ").replace(/\p{M}/gu, "")
        .replace(/[’']/g, "").replace(/[^a-z0-9]+/g, " ").trim();
      const matches = (m) => !focus || m.speciesKeys.includes(focus);
      addSection("Standalone", siblings.filter(matches));
      addSection("Related", siblings.filter((m) => !matches(m)));
    } else {
      addSection(member ? "Related" : "In this collection", siblings);
    }
    if (member) {
      const link = node("a", (project.joint ? "View joint model · " : "View full collection · ") + project.collection);
      link.href = urlFor(null);
      related.append(link);
      if (project.sharedPaths.length) {
        const files = node("a", "Shared files (" + project.sharedPaths.length + ")");
        const url = urlFor(null);
        url.hash = "files";
        files.href = url;
        related.append(document.createTextNode(" · "), files);
      }
    }
  }
  if (!published) configureEditor();
  for (const b of $("tabs").children)
    b.onclick = () => {
      location.hash = b.dataset.tab;
    };
  const currentTab = () =>
    tab(
      (location.hash === "#files" || (!published && location.hash === "#parts"))
        ? location.hash.slice(1)
        : "photos",
    );
  window.onhashchange = currentTab;
  const selected = stls.find(f => f.path === $("part").value);
  const samePreview = location.hash === "#parts" && selected && activePart &&
    selected.path === activePart.path && selected.asset === activePart.asset &&
    selected.size === activePart.size && selected.stale === activePart.stale;
  if (samePreview) {
    $("part-actions").replaceChildren(...fileActions(selected));
  } else {
    currentTab();
  }
}
function configureEditor() {
  const id = project.id;
  const form = $("editor");
  $("project-notes").textContent = project.notes || "";
  $("project-notes").hidden = !project.notes;
  $("cover-status").hidden = !project.chosenCover || project.chosenCover === project.coverPath;
  $("metadata-location").textContent = "Metadata file: " + project.root + "/" + project.folder + "/pokeprints.json";
  function editorChanges() {
    const changes = {};
    if (!form.elements.title.disabled && form.elements.title.value !== project.title)
      changes.title = form.elements.title.value;
    if (!form.elements.tags.disabled && form.elements.tags.value !== project.tags.join(", "))
      changes.tags = form.elements.tags.value.split(",");
    if (!form.elements.cover.disabled && form.elements.cover.value !== (project.chosenCover || ""))
      changes.cover = form.elements.cover.value;
    return changes;
  }
  $("reload-metadata").onclick = async () => {
    if (Object.keys(editorChanges()).length) {
      notice("Save or cancel your Mac edits before reloading the file.");
      return;
    }
    form.inert = true;
    $("edit").disabled = true;
    try {
      await request(endpoint(id) + "/metadata", {});
      form.hidden = true;
      await detail(id);
      notice("Metadata reloaded.");
    } catch (e) {
      notice(e.message);
    } finally {
      form.inert = false;
      $("edit").disabled = false;
    }
  };
  $("edit").onclick = () => {
    for (const [name, field] of [["title", "title"], ["tags", "pokemon"], ["cover", "cover"]]) {
      form.elements[name].disabled = project.metadataFields.includes(field);
      form.elements[name].title = form.elements[name].disabled ? "Set in pokeprints.json" : "";
    }
    form.elements.title.value = project.title;
    form.elements.tags.value = project.tags.join(", ");
    form.elements.cover.replaceChildren(
      new Option("Automatic", ""),
      ...project.files
        .filter((f) => f.mime?.startsWith("image/") && f.asset)
        .map((f) => new Option(f.path, f.path)),
    );
    form.elements.cover.value = project.chosenCover || "";
    if (project.chosenCover && form.elements.cover.selectedIndex === -1) {
      form.elements.cover.add(
        new Option(
          project.chosenCover + " (unavailable)",
          project.chosenCover,
          false,
          true,
        ),
      );
    }
    form.hidden = false;
    const firstEditable = form.querySelector("input:enabled, select:enabled");
    form.querySelector('button[type="submit"]').disabled = !firstEditable;
    (firstEditable || $("reload-metadata")).focus();
  };
  $("cancel").onclick = () => {
    form.hidden = true;
  };
  form.onsubmit = async (event) => {
    event.preventDefault();
    try {
      const changes = editorChanges();
      await request(endpoint(id) + "/edit", changes);
      form.hidden = true;
      await detail(id);
      notice("Project saved.");
    } catch (e) {
      notice(e.message);
    }
  };
}
$("catalog-mode").textContent = published ? "Photo catalog" : "Local catalog";
document.querySelector(".brand").href = browseUrl(null, "");
async function start() {
  // Safari can check the Mac server after a user-initiated navigation to loopback.
  if (!published && params.get("gallery") === "check" && projectId) {
    const check = new URL("/api/gallery-ready", base);
    check.searchParams.set("project", projectId);
    if (member) check.searchParams.set("member", member);
    let ready = false;
    try {
      ready = (await request(check, undefined, AbortSignal.timeout(5000))).ready === true;
    } catch { /* The published copy stays available while the source is busy. */ }
    if (ready) {
      const target = new URL(location.href);
      target.searchParams.set("gallery", "1");
      location.replace(target);
    } else {
      const target = new URL("https://girard.in/tools/pokeprints/");
      for (const key of ["pokemon", "q"]) {
        if (params.has(key)) target.searchParams.set(key, params.get(key));
      }
      target.hash = "project=" + projectId + (member ? "/" + member : "");
      location.replace(target);
    }
    return;
  }
  return projectId ? detail(projectId) : library();
}
start().catch((e) => notice(e.message));
