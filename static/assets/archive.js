(() => {
  const search = document.querySelector("#search");
  const buttons = [...document.querySelectorAll("[data-filter]")];
  const items = [...document.querySelectorAll("[data-entry]")];
  const sections = document.querySelectorAll("[data-year]");
  const status = document.querySelector("#results");
  let category = "";

  function render() {
    const text = search.value.trim().toLocaleLowerCase();
    let count = 0;
    for (const item of items) {
      item.hidden = Boolean(category && item.dataset.category !== category)
        || !item.textContent.toLocaleLowerCase().includes(text);
      if (!item.hidden) count++;
    }
    for (const section of sections) {
      section.hidden = !section.querySelector("[data-entry]:not([hidden])");
    }
    for (const button of buttons) {
      button.setAttribute("aria-pressed", String(button.dataset.filter === category));
    }
    status.textContent = count ? `共 ${count} 篇文章` : "没有找到匹配的文章，可以换个关键词或选择其他分类。";
  }

  function readLocation() {
    const params = new URL(location.href).searchParams;
    search.value = params.get("q") || "";
    const requested = params.get("category");
    category = buttons.some(button => button.dataset.filter === requested) ? requested : "";
    render();
  }

  function apply() {
    render();
    if (location.protocol === "file:") return;
    const url = new URL(location.href);
    for (const [name, value] of [["q", search.value.trim()], ["category", category]]) {
      if (value) url.searchParams.set(name, value);
      else url.searchParams.delete(name);
    }
    history.replaceState(null, "", url);
  }

  search.addEventListener("input", apply);
  for (const button of buttons) {
    button.addEventListener("click", () => {
      category = button.dataset.filter;
      apply();
    });
  }
  readLocation();
  document.querySelector("#archive-tools").hidden = false;
  if (location.hash === "#search") search.focus();
  window.addEventListener("popstate", readLocation);
})();
