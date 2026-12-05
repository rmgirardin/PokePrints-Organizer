const search = document.querySelector("#search");
if (search) {
  const pokemon = document.querySelector("#pokemon");
  const fold = (s) =>
    s
      .normalize("NFKD")
      .replace(/♀/g, " f ")
      .replace(/♂/g, " m ")
      .replace(/\p{M}/gu, "")
      .replace(/[’']/g, "")
      .toLowerCase()
      .replace(/[^\p{L}\p{N}]+/gu, " ")
      .trim();
  const aliases = new Map(Object.entries(JSON.parse(pokemon.dataset.aliases || "{}")));
  const labels = new Map(Array.from(pokemon.options, (opt) => [opt.value, opt.text]));
  const cards = Array.from(document.querySelectorAll(".card"), (card) => {
    const groups = JSON.parse(card.dataset.pokemon);
    const text = fold([card.textContent, ...groups, ...groups.map((key) => labels.get(key))].join(" "));
    return { card, groups, text };
  });
  function filter() {
    const query = fold(search.value.trim());
    const canonical = aliases.get(query);
    for (const { card, groups, text } of cards) {
      card.hidden =
        (pokemon.selectedIndex > 0 && !groups.includes(pokemon.value)) ||
        (!text.includes(query) && !(canonical && groups.includes(canonical)));
      const url = new URL(card.href);
      const focus = pokemon.selectedIndex > 0 ? pokemon.value : (canonical || query);
      if (focus && groups.includes(focus)) url.searchParams.set("pokemon", focus);
      else url.searchParams.delete("pokemon");
      card.href = url;
    }
    document.querySelector("#no-matches").hidden =
      !cards.length || cards.some(({ card }) => !card.hidden);
  }
  search.addEventListener("input", filter);
  pokemon.addEventListener("change", filter);
  window.addEventListener("pageshow", filter);
}
const handoff = document.querySelector("#handoff");
if (
  handoff &&
  /Macintosh/.test(navigator.userAgent) &&
  navigator.maxTouchPoints === 0
) {
  handoff.hidden = false;
}

const focusSpecies = new URLSearchParams(location.search).get("pokemon");
if (focusSpecies) {
  const standalone = document.querySelector("#standalones");
  const related = document.querySelector("#related-standalones");
  if (standalone && related) {
    for (const item of standalone.querySelectorAll("li")) {
      if (!JSON.parse(item.dataset.species).includes(focusSpecies))
        related.querySelector("ul").append(item);
    }
    standalone.hidden = !standalone.querySelector("li");
    related.hidden = !related.querySelector("li");
  }
  for (const link of document.querySelectorAll('a[href*="/projects/"]')) {
    const url = new URL(link.href);
    url.searchParams.set("pokemon", focusSpecies);
    link.href = url;
  }
}
