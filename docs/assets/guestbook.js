(() => {
  const board = document.querySelector("#guestbook");
  if (!board) return;

  const thread = board.querySelector("[data-guestbook-thread]");
  const status = board.querySelector("[data-guestbook-status]");
  const list = board.querySelector("[data-guestbook-list]");
  const action = board.querySelector("[data-guestbook-action]");
  const repository = board.dataset.repository;
  const [owner, repo] = repository.split("/");
  let issue = Number(board.dataset.issue);
  const configured = Number.isSafeInteger(issue) && issue > 0;
  const hosted = location.protocol === "https:" && location.hostname.toLowerCase() === repo.toLowerCase();
  if (!configured && !hosted) return;
  const issuesUrl = `https://github.com/${repository}/issues`;
  const query = new URLSearchParams({q: `repo:${repository} is:issue is:open author:${owner} in:title "留言板"`});
  thread.href = configured ? `${issuesUrl}/${issue}` : `${issuesUrl}?${query}`;
  if (!configured) thread.textContent = "在 GitHub 查看";
  thread.hidden = false;

  const dates = new Intl.DateTimeFormat("zh-CN", { dateStyle: "long" });
  const seen = new Set();
  let page = 1;

  function renderEntry(comment) {
    const entry = document.createElement("li");
    entry.className = "guestbook-entry";
    const meta = document.createElement("div");
    meta.className = "guestbook-entry-meta";
    const author = document.createElement("bdi");
    author.className = "guestbook-author";
    author.textContent = comment.user?.login || "GitHub 用户";
    meta.append(author);

    const created = new Date(comment.created_at);
    if (comment.created_at && !Number.isNaN(created.getTime())) {
      const date = document.createElement("time");
      date.dateTime = created.toISOString();
      date.textContent = dates.format(created);
      meta.append(date);
    }

    const message = document.createElement("p");
    message.className = "guestbook-message";
    message.dir = "auto";
    message.textContent = comment.body_text ?? comment.body ?? "";
    entry.append(meta, message);
    return entry;
  }

  async function loadPage() {
    if (action.disabled || !page) return;
    action.disabled = true;
    status.textContent = "正在读取留言…";
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      if (!issue) {
        const lookup = await fetch(`https://api.github.com/search/issues?${query}&per_page=100`, {signal: controller.signal});
        if (!lookup.ok) throw new Error("Guestbook lookup failed");
        const result = await lookup.json();
        const matches = result.items.filter(item => item.title === "留言板"
          && item.user?.login.toLowerCase() === owner.toLowerCase() && !item.pull_request);
        if (matches.length !== 1) {
          status.textContent = "留言板正在准备中，开放后可以在这里读到大家的留言。";
          thread.hidden = true;
          action.hidden = true;
          return;
        }
        issue = matches[0].number;
        thread.href = `${issuesUrl}/${issue}`;
        thread.textContent = "去 GitHub 留言";
        thread.hidden = false;
      }
      const endpoint = `https://api.github.com/repos/${repository}/issues/${issue}/comments`;
      const response = await fetch(`${endpoint}?per_page=10&page=${page}`, {
        headers: { Accept: "application/vnd.github.text+json" },
        signal: controller.signal
      });
      if (!response.ok) throw new Error("GitHub request failed");
      const comments = await response.json();
      if (!Array.isArray(comments)) throw new Error("Unexpected comment data");

      for (const comment of comments) {
        if (!comment?.id || comment.minimized || seen.has(comment.id)) continue;
        list.append(renderEntry(comment));
        seen.add(comment.id);
      }
      const hasNext = /\brel="next"/.test(response.headers.get("link") || "");
      page = hasNext ? page + 1 : 0;
      status.textContent = seen.size || hasNext
        ? `已显示 ${seen.size} 条留言。`
        : "这里还没有留言，欢迎来写第一条。";
      action.textContent = "查看更多留言";
      action.hidden = !hasNext;
    } catch {
      status.textContent = navigator.onLine === false
        ? "当前处于离线状态，联网后可以重新读取留言。"
        : "暂时无法读取留言。你可以重试，或到 GitHub 查看和回复。";
      action.textContent = "重新读取";
      action.hidden = false;
    } finally {
      clearTimeout(timeout);
      action.disabled = false;
    }
  }

  action.addEventListener("click", loadPage);
  loadPage();
})();
