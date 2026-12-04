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
    for (const card of cards)
      card.hidden = !fold(card.textContent).includes(query);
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
