// Local history keeps only report IDs, timestamps and crop relationships.
(() => {
  const key = "trace-machine-recent";
  const dialog = document.querySelector("#recent-dialog");
  const list = document.querySelector("#recent-list");
  const clear = document.querySelector("#clear-recent");
  const valid = id => typeof id === "string" && /^[a-f0-9]{32}$/.test(id);
  function entries() {
    try {
      return JSON.parse(localStorage.getItem(key) || "[]")
        .filter(item => valid(item.id) && Number.isFinite(item.time)).slice(0, 20);
    } catch { return []; }
  }

  window.recentChecks = {
    save(id, root) {
      if (!valid(id)) return;
      const next = [{id, root, time: Date.now()}, ...entries().filter(item => item.id !== id)];
      try { localStorage.setItem(key, JSON.stringify(next.slice(0, 20))); } catch {}
    },
    related(id) {
      const all = entries();
      const root = all.find(item => item.id === id)?.root || id;
      return all.filter(item => item.root === root).reverse();
    }
  };

  function render() {
    list.replaceChildren();
    for (const {id, root, time} of entries()) {
      const link = document.createElement("a");
      link.href = "/analysis/" + id;
      const img = document.createElement("img");
      img.alt = "";
      img.loading = "lazy";
      img.src = link.href + "/preview?small=1";
      img.onerror = () => { link.textContent = "Report unavailable"; link.removeAttribute("href"); };
      link.append(img, (id === root ? "Image" : "Crop") + " · " + new Date(time).toLocaleString());
      list.append(link);
    }
    clear.hidden = !list.childElementCount;
    if (clear.hidden) list.textContent = "No recent checks on this browser.";
  }
  document.querySelector("#recent-link").onclick = () => { render(); dialog.showModal(); };
  clear.onclick = () => {
    try { localStorage.removeItem(key); } catch {}
    render();
  };
})();
