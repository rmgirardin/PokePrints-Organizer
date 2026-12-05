// Read-only data adapter for the exported catalog. Rendering lives in app.js.
let index;
export async function browseSnapshot(group, query) {
  index ||= fetch(new URL("catalog.json", document.baseURI)).then(async response => {
    if (!response.ok) throw new Error("Could not load the published catalog.");
    return response.json();
  }).catch(error => { index = undefined; throw error; });
  const { entries, groups, aliases } = await index;
  const term = query.normalize("NFKD").toLowerCase().replace(/♀/g, " f ").replace(/♂/g, " m ")
    .replace(/\p{M}/gu, "").replace(/[’']/g, "").replace(/[^a-z0-9]+/g, " ").trim();
  const canonical = Object.hasOwn(aliases, term) ? aliases[term] : term;
  const matches = entries.filter(p => p.search.includes(term) || p.search.includes(canonical));
  if (group !== null) {
    return { name: groups.find(g => g.key === group)?.name || group || "Unassigned",
      projects: matches.filter(p => p.groups.includes(group)) };
  }
  const counts = new Map();
  for (const p of matches)
    for (const key of p.groups) counts.set(key, (counts.get(key) || 0) + 1);
  return { groups: groups.filter(g => counts.has(g.key)).map(g => ({ ...g, count: counts.get(g.key) })) };
}
