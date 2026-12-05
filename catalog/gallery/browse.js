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
    for (const { card, groups, text } of cards)
      card.hidden =
        (pokemon.selectedIndex > 0 && !groups.includes(pokemon.value)) ||
        (!text.includes(query) && !(canonical && groups.includes(canonical)));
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
