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
    const same = previous?.id === entry.id;
    for (const item of items) if (previous && !same && item.parent === previous.id) item.parent = entry.id;
    // Every check of a file is stored separately. Remember the earlier ones so
    // deleting the image can erase them all.
    const saved = [...(entry.saved || []), ...(previous?.saved || [])];
    if (previous?.key && !same) saved.push({id: previous.id, key: previous.key});
    const now = Date.now();
    const head = {
      ...entry,
      key: entry.key ?? (same ? previous.key : undefined),
      box: entry.box ?? (same ? previous.box : undefined),
      parent: entry.parent ?? (same ? previous.parent : undefined),
      saved: saved.filter((copy, i) => copy.id !== entry.id && saved.findIndex(c => c.id === copy.id) === i).slice(-20),
      root: entry.crop ? root || previous?.root || entry.id : entry.id,
      time: entry.time ?? now,
      created: previous?.created ?? previous?.time ?? entry.time ?? now,
    };
    return [head, ...items.filter(item => item !== previous && item.id !== entry.id)];
  }

  function save(entry, root) {
    if (valid(entry?.id)) write(promote(entries(), entry, root));
  }

  // An original's crops go with it.
  function family(id) {
    return entries().filter(item => item.id === id || item.root === id);
  }

  function remove(id) {
    const gone = new Set(family(id).map(item => item.id));
    write(entries().filter(item => !gone.has(item.id)));
  }

  // Every stored copy of an image and its crops, with the keys to delete them.
  function copies(id) {
    const items = family(id);
    if (!items.length) return [{id}];
    return items.flatMap(item => [{id: item.id, key: item.key, crop: item.crop && item.id !== id},
      ...(item.saved || [])]);
  }

  // Returns "" once everything is gone, or what went wrong.
  async function erase(id, token) {
    const problems = await Promise.all(copies(id).map(async ({id, key}) => {
      const body = new FormData();
      body.set("csrf_token", token);
      if (key) body.set("key", key);
      try {
        const response = await fetch("/analysis/" + id + "/delete", {method: "POST", body});
        const result = await response.json();
        return result.deleted ? "" : result.error || "We couldn’t delete that image. Try again.";
      } catch { return "We couldn’t delete that image. Check your connection and try again."; }
    }));
    const problem = problems.find(Boolean) || "";
    if (!problem) remove(id);
    return problem;
  }

  window.recentChecks = {
    save,
    entries,
    copies,
    erase,
    canDelete: id => entries().some(item => item.id === id && item.key),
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
  const dialog = document.getElementById("remove-dialog");

  function askToRemove(item, crops) {
    document.getElementById("remove-text").textContent = "You can keep the saved image and its link, or erase " +
      (crops ? "the image, its " + (crops === 1 ? "crop" : crops + " crops") + " and their reports." : "the image and its report.") +
      " A fingerprint used to recognize copies stays either way.";
    dialog.returnValue = "";
    dialog.onclose = async () => {
      if (!dialog.returnValue) return;
      let message = "";
      if (dialog.returnValue === "forget") remove(item.id);
      else message = await erase(item.id, document.getElementById("history-csrf").value) || "Image deleted.";
      render();
      note.textContent = message;
      (list.querySelector("a[href]") || document.querySelector("#history-empty a")).focus();
    };
    dialog.showModal();
  }

  function render() {
    const items = entries();
    const ids = new Set(items.map(item => item.id));
    // Crops sit under the image they came from, if it's still listed.
    const nested = items.filter(item => item.root !== item.id && ids.has(item.root));
    list.replaceChildren();
    for (const item of items.filter(entry => !nested.includes(entry))) {
      const card = document.getElementById("history-item").content.firstElementChild.cloneNode(true);
      const link = card.querySelector("a");
      const img = card.querySelector("img");
      const time = card.querySelector("time");
      const stamp = new Date(item.time);
      const crop = item.crop ?? (item.root !== item.id);
      link.href = "/analysis/" + item.id;
      card.querySelector("strong").textContent = item.finding || "Open report";
      card.querySelector(".history-facts").textContent = [
        crop ? "Crop" : item.format || "Image",
        item.width && item.height ? item.width + " × " + item.height : "",
      ].filter(Boolean).join(" · ");
      time.dateTime = stamp.toISOString();
      time.textContent = date.format(stamp);
      img.onerror = () => {
        img.replaceWith("No longer available");
        link.removeAttribute("href");
      };
      img.src = link.href + "/preview?small=card";
      const crops = nested.filter(entry => entry.root === item.id);
      const strip = card.querySelector(".history-crops");
      strip.hidden = !crops.length;
      for (const [index, entry] of crops.entries()) {
        const cropLink = document.createElement("a");
        const thumb = document.createElement("img");
        cropLink.href = "/analysis/" + entry.id;
        thumb.src = cropLink.href + "/preview?small=1";
        thumb.alt = "Crop " + (index + 1) + (entry.finding ? ": " + entry.finding : "");
        cropLink.title = entry.finding || "";
        cropLink.append(thumb);
        strip.append(cropLink);
      }
      const button = card.querySelector("button");
      button.setAttribute("aria-label", "Remove " + (item.finding || "image") + ", " + time.textContent);
      button.onclick = () => askToRemove(item, crops.length);
      list.append(card);
    }
    clear.hidden = !items.length;
    document.getElementById("history-empty").hidden = !!items.length;
    note.textContent = "";
  }

  clear.onclick = () => {
    if (!confirm("Clear this list? Saved images and their links stay, but this browser may not be able to delete them later.")) return;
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
    const legacy = entries().filter(item => !item.fingerprint || item.finding === undefined);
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
