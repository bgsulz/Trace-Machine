// Browser-local report references. No filenames, source URLs or image bytes.
(() => {
  const key = "trace-machine-recent";
  const valid = id => typeof id === "string" && /^[a-f0-9]{32}$/.test(id);
  const list = document.getElementById("recent-list");

  function entries() {
    try {
      const saved = JSON.parse(localStorage.getItem(key) || "[]");
      return saved.filter(item => valid(item?.id) && Number.isFinite(item.time) &&
        Number.isFinite(new Date(item.time).getTime())).slice(0, 20);
    } catch { return []; }
  }

  function write(items) {
    try {
      if (items.length) localStorage.setItem(key, JSON.stringify(items.slice(0, 20)));
      else localStorage.removeItem(key);
    } catch {}
  }

  // Rechecking a file gives it a new report ID. Keep its crop family together
  // even as the original moves to the top of the list.
  function promote(items, entry, root) {
    const previous = items.find(item => item.id === entry.id ||
      (entry.fingerprint && item.fingerprint === entry.fingerprint));
    if (previous && previous.id !== entry.id) {
      for (const item of items) if (item.root === previous.id) item.root = entry.id;
    }
    const now = Date.now();
    const head = {
      ...entry,
      root: entry.crop ? root || previous?.root || entry.id : entry.id,
      time: entry.time ?? now,
      created: previous?.created ?? previous?.time ?? entry.time ?? now,
    };
    return [head, ...items.filter(item => item !== previous && item.id !== entry.id)];
  }

  function save(entry, root) {
    if (valid(entry?.id)) write(promote(entries(), entry, root));
  }

  window.recentChecks = {
    save,
    entries,
    related(id) {
      const all = entries();
      const root = all.find(item => item.id === id)?.root || id;
      return all.filter(item => item.root === root)
        .sort((a, b) => Number(b.id === root) - Number(a.id === root) ||
          (a.created ?? a.time) - (b.created ?? b.time));
    },
  };

  document.querySelectorAll("[data-recent]").forEach(el => save(JSON.parse(el.dataset.recent)));
  if (!list) return;

  const clear = document.getElementById("clear-recent");
  const note = document.getElementById("history-note");
  const date = new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeStyle: "short"});
  function render() {
    const items = entries();
    list.replaceChildren();
    for (const [index, item] of items.entries()) {
      const card = document.getElementById("history-item").content.firstElementChild.cloneNode(true);
      const link = card.querySelector("a");
      const img = card.querySelector("img");
      const time = card.querySelector("time");
      const stamp = new Date(item.time);
      const crop = item.crop ?? (item.root !== item.id);
      link.href = "/analysis/" + item.id;
      card.querySelector("strong").textContent = [
        crop ? "Crop" : item.format || "Image",
        item.width && item.height ? item.width + " × " + item.height : "",
      ].filter(Boolean).join(" · ");
      time.dateTime = stamp.toISOString();
      time.textContent = date.format(stamp);
      img.onerror = () => {
        img.replaceWith("Report unavailable");
        link.removeAttribute("href");
        card.querySelector(".history-open").replaceChildren();
      };
      img.src = link.href + "/preview?small=1";
      const remove = card.querySelector("button");
      remove.setAttribute("aria-label", "Remove " + time.textContent + " from history");
      remove.onclick = () => {
        write(entries().filter(other => other.id !== item.id));
        render();
        const next = list.children[index] || list.lastElementChild;
        (next?.querySelector("a[href], button") || document.querySelector("#history-empty a")).focus();
      };
      list.append(card);
    }
    clear.hidden = !items.length;
    document.getElementById("history-empty").hidden = !!items.length;
    note.textContent = items.length ? "Removing a link here leaves the shared report available." : "";
  }

  clear.onclick = () => {
    if (!confirm("Clear history on this browser? Shared reports will still be available.")) return;
    write([]);
    render();
    document.querySelector("#history-empty a").focus();
  };
  window.addEventListener("storage", event => { if (!event.key || event.key === key) render(); });
  window.addEventListener("pageshow", event => { if (event.persisted) render(); });
  render();

  // Upgrade legacy links only when history is opened. Re-read the list after
  // fetching so clearing it while summaries are loading can't restore entries.
  async function upgrade() {
    const legacy = entries().filter(item => !item.fingerprint);
    if (!legacy.length) return;
    const summaries = new Map();
    await Promise.all(legacy.map(async ({id}) => {
      try {
        const response = await fetch("/analysis/" + id + "/summary");
        if (response.ok) summaries.set(id, await response.json());
      } catch {}
    }));
    if (!summaries.size) return;
    let updated = [];
    for (const item of entries().reverse()) {
      updated = promote(updated, {...item, ...summaries.get(item.id)}, item.root);
    }
    write(updated);
    render();
  }
  upgrade();
})();
