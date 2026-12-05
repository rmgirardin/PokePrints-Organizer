const search = document.querySelector("#search");
if (search) {
  const cards = Array.from(document.querySelectorAll(".card"));
  const fold = (s) =>
    s
      .normalize("NFD")
      .replace(/\p{M}/gu, "")
      .replace(/[’']/g, "")
      .toLowerCase();
  function filter() {
    const query = fold(search.value.trim());
    for (const card of cards) {
      card.hidden = !fold(card.textContent).includes(query);
      const url = new URL(card.href);
      const keys = JSON.parse(card.dataset.species || "[]");
      if (keys.includes(query)) url.searchParams.set("pokemon", query);
      else url.searchParams.delete("pokemon");
      card.href = url;
    }
    document.querySelector("#no-matches").hidden =
      !cards.length || cards.some((card) => !card.hidden);
  }
  search.addEventListener("input", filter);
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
