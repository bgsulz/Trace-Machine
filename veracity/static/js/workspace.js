import { enableViewer } from "./viewer.js";

const $ = id => document.getElementById(id);
const workspace = $("workspace");
const image = $("result-image");
const form = $("analyze-form");
const reportTitle = $("report-title");
const completedTitle = reportTitle.textContent;
const progress = $("check-status");
const count = $("check-count");
const privacy = $("private");
const views = [];
const slots = ["regions", "image-details", "file-checks", "slot-human", "slot-synthid", "matches", "report-actions", "overview"];
let current;
let pending;
let queuedCrop;
const viewer = enableViewer(() => views);

function error(message) {
  $("check-error").hidden = !message;
  $("check-error").textContent = message;
}

function setImage(src) {
  $("preview-note").textContent = "Opening image…";
  $("preview-note").hidden = false;
  $("crop-stage").hidden = true;
  $("crop-idle").inert = true;
  if (!src) { image.removeAttribute("src"); return; }
  image.src = src;
  if (image.complete && image.naturalWidth) image.onload();
}

image.onload = () => {
  $("crop-stage").hidden = false;
  $("preview-note").hidden = true;
  $("crop-idle").inert = false;
};
image.onerror = () => {
  $("preview-note").textContent = pending ? "Preparing a preview…" : "This image couldn't be displayed.";
};

function drawTrail() {
  const trail = $("trail");
  trail.replaceChildren();
  trail.hidden = Boolean(pending) || views.length < 2;
  if (trail.hidden) return;
  views.forEach((view, i) => {
    const item = document.createElement("button");
    item.className = "btn btn--sm";
    const thumb = document.createElement("img");
    thumb.alt = "";
    thumb.src = view.content ? view.src : view.link + "/preview?small=1";
    item.append(thumb, view.crop ? "Crop " + (views[0].crop ? i + 1 : i) : "Original");
    if (view === current) item.setAttribute("aria-current", "true");
    item.onclick = () => {
      if (view === current || pending) return;
      if (!view.content) { location.assign(view.link); return; }
      saveView();
      showView(view);
      if (view.id) history.pushState(null, "", view.link);
    };
    trail.append(item);
  });
}

// Keep the current investigation in this tab. Switching crops restores the
// actual elements, including expanded sections, votes and technical details.
function saveView() {
  if (!current) return;
  current.content = new Map(slots.map(id => [id, Array.from($(id).childNodes)]));
}

function updateReportHeader() {
  reportTitle.textContent = !pending ? completedTitle : current.crop ? "Checking selection…" : "Checking image…";
  $("file-checks").setAttribute("aria-busy", Boolean(pending));
  $("check-progress").hidden = !pending;
  count.hidden = true;
  progress.textContent = "";
  if (!pending) return;
  progress.textContent = current.crop ? "Preparing the crop…" : current.src ? "Reading the file…" : "Fetching the image…";
}

function updateCount() {
  if (queuedCrop) progress.textContent = "Selection queued. Finishing the original check first.";
  else if (count.hidden) progress.textContent = "Checking the original image…";
  else if (count.value === count.max) progress.textContent = "Preparing results…";
  else progress.textContent = count.value + " of " + count.max + " checks complete";
}

function showView(view) {
  current = view;
  viewer.reset();
  for (const id of slots) $(id).replaceChildren(...(view.content?.get(id) || []));
  $("start").hidden = true;
  workspace.hidden = false;
  $("private-label").hidden = $("private-note").hidden = !view.private;
  $("crop-note").hidden = !view.crop;
  $("other-sources").hidden = view.private || !view.content;
  $("no-clues").hidden = true;
  $("trail").hidden = true;
  updateReportHeader();
  setImage(view.src);
  error("");
  updateHints();
}

function updateHints() {
  $("overview").parentElement.hidden = !$("overview").childElementCount;
  const suggestion = $("region-suggested");
  $("suggestion-label").textContent = suggestion ? "Use suggested crop" : "";
  $("suggestion-label").parentElement.hidden = !suggestion;
  const checks = $("file-checks");
  $("no-clues").hidden = Boolean(current.crop || pending || !checks.children.length ||
    checks.querySelector('[data-state]:not([data-state="none"])'));
  drawTrail();
}

function reset() {
  pending?.abort();
  pending = queuedCrop = null;
  for (const view of new Set([...views, current])) {
    if (view?.src?.startsWith("blob:")) URL.revokeObjectURL(view.src);
  }
  current = null;
  views.length = 0;
  viewer.reset();
  image.removeAttribute("src");
  for (const id of slots) $(id).replaceChildren();
  $("trail").replaceChildren();
  workspace.hidden = true;
  $("start").hidden = false;
  $("file").value = $("image_url").value = "";
  $("overview").parentElement.open = false;
  error("");
  document.title = "Trace Machine · Check an image";
}

$("new-check").onclick = () => {
  reset();
  if (location.pathname !== "/") history.pushState(null, "", "/");
  form.querySelector("[data-file-trigger]").focus({preventScroll: true});
};

window.addEventListener("popstate", () => {
  if (current && location.pathname === (current.link || "/")) return;
  if (location.pathname === "/") return reset();
  const view = views.find(v => v.link === location.pathname);
  if (pending || !view?.content) return location.reload();
  saveView();
  showView(view);
});

function insert(id, html, append = false) {
  const slot = $(id);
  if (!append) slot.replaceChildren();
  slot.insertAdjacentHTML("beforeend", html);
  window.htmx?.process(slot);
}

async function* readEvents(response) {
  if (!response.ok || !response.headers.get("content-type")?.includes("application/x-ndjson")) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.error || (response.status === 413 ? "This file is too large. Try one under 20 MB." :
      "The check couldn't start. Reload the page and try again."));
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const {done, value} = await reader.read();
    if (done) return;
    buffer += decoder.decode(value, {stream: true});
    const lines = buffer.split("\n");
    buffer = lines.pop();
    for (const line of lines) yield JSON.parse(line);
  }
}

async function run(data, view) {
  const previous = current;
  const task = pending = new AbortController();
  saveView();
  showView(view);
  reportTitle.focus({preventScroll: true});
  window.scrollTo(0, 0);
  try {
    const response = await fetch(form.dataset.stream, {method: "POST", body: data, signal: task.signal});
    for await (const event of readEvents(response)) {
      if (task !== pending) return;
      if (event.kind === "image") {
        count.max = event.total;
        count.value = 0;
        count.hidden = false;
        updateCount();
        if (view.private && event.preview) {
          const preview = await (await fetch(event.preview)).blob();
          if (task !== pending) return;
          // Keep original upload bytes for cropping even when display needs a JPEG.
          view.blob ??= preview;
          event.preview = URL.createObjectURL(preview);
        }
        if (event.preview && (!view.src || view.private || event.upgraded || image.naturalWidth === 0)) {
          if (view.src?.startsWith("blob:")) URL.revokeObjectURL(view.src);
          view.src = event.preview;
          setImage(view.src);
        }
        if (event.upgraded) window.showToast("Opened the full-size image.");
      } else if (event.kind === "check") {
        const shared = ["human", "synthid"].includes(event.slug);
        insert(shared ? "slot-" + event.slug : "file-checks", event.html, !shared);
        if (shared) $("other-sources").hidden = false;
        count.value++;
        updateCount();
      } else if (event.kind === "done") {
        insert("regions", event.regions);
        insert("image-details", event.details);
        insert("matches", event.matches);
        insert("report-actions", event.actions);
        insert("overview", event.overview || "");
        view.id = event.id;
        view.link = event.link;
        views.push(view);
        if (view.id) {
          history.pushState(null, "", view.link);
          window.recentChecks.save(view.id, views[0].id);
        }
        document.title = view.private ? "Private check · Trace Machine" : "Provenance Report · Trace Machine";
        pending = null;
        updateReportHeader();
        saveView();
        updateHints();
        if (queuedCrop) {
          const crop = queuedCrop;
          queuedCrop = null;
          submitCrop(crop);
        }
        return;
      }
    }
    throw new Error("The connection ended before all checks finished. Please try again.");
  } catch (err) {
    if (task !== pending) return;
    pending = queuedCrop = null;
    if (previous) showView(previous);
    else reset();
    error(err instanceof TypeError ? "The connection was interrupted. Try again." : err.message);
  }
}

function submitCrop(data) {
  if (pending) {
    queuedCrop = data;
    updateCount();
    return;
  }
  if (current.private) {
    data.set("private", "1");
    // No server-side parent exists for a private check.
    data.set("file", current.blob, "private-image");
    run(data, {private: true, crop: true});
  } else {
    data.set("parent", current.id);
    run(data, {crop: true});
  }
}

$("crop-form").addEventListener("submit", event => {
  if (event.defaultPrevented) return;
  event.preventDefault();
  submitCrop(new FormData(event.currentTarget));
});
$("crop-stage").addEventListener("crop-change", () => {
  if (queuedCrop) {
    queuedCrop = null;
    updateCount();
  }
});

function start(file, link, preview) {
  if (current) {
    reset();
    if (location.pathname !== "/") history.pushState(null, "", "/");
  }
  const data = new FormData(form);
  data.delete("file");
  data.delete("image_url");
  if (file) data.set("file", file);
  else data.set("image_url", link);
  run(data, {private: privacy.checked, blob: file, src: file ? URL.createObjectURL(file) : preview});
}

form.addEventListener("submit", event => {
  event.preventDefault();
  const link = $("image_url");
  if (!link.value.trim()) {
    error("Paste a link to an image first.");
    return link.focus();
  }
  start(null, link.value.trim());
});
form.querySelector("[data-file-trigger]").onclick = () => $("file").click();
$("file").onchange = () => { if ($("file").files[0]) start($("file").files[0]); };
document.querySelectorAll("[data-sample]").forEach(button => {
  button.onclick = () => start(null, new URL(button.dataset.sample, location.href).href, button.dataset.sample);
});
const standard = $("privacy-note").textContent;
privacy.onchange = () => {
  $("privacy-note").textContent = privacy.checked ?
    "Our server checks the file without saving a report or adding it to matching or history. Links still contact the image host." : standard;
};
privacy.onchange();

let depth = 0;
const external = event => event.dataTransfer.types.includes("Files") && !event.dataTransfer.types.includes("application/x-trace-machine");
document.addEventListener("dragover", event => { if (event.dataTransfer.types.includes("Files")) event.preventDefault(); });
document.addEventListener("dragenter", event => {
  if (external(event) && ++depth === 1) $("drop-overlay").hidden = false;
});
document.addEventListener("dragleave", event => {
  if (external(event) && --depth <= 0) $("drop-overlay").hidden = true;
});
document.addEventListener("drop", event => {
  depth = 0;
  $("drop-overlay").hidden = true;
  if (event.dataTransfer.types.includes("Files")) event.preventDefault();
  if (external(event) && event.dataTransfer.files[0] && !document.querySelector("dialog[open]")) start(event.dataTransfer.files[0]);
});
document.addEventListener("paste", event => {
  if (document.querySelector("dialog[open]")) return;
  const data = event.clipboardData;
  const file = data.files[0];
  if (file?.type.startsWith("image/")) {
    event.preventDefault();
    start(file);
  } else if (!event.target.matches("input, textarea, [contenteditable]")) {
    const url = data.getData("text").trim();
    if (/^https?:\/\/\S+$/i.test(url)) start(null, url);
  }
});

if (workspace.dataset.id) {
  const id = workspace.dataset.id;
  current = {id, src: image.src, link: location.pathname, crop: workspace.dataset.crop === "1"};
  for (const entry of window.recentChecks.related(id)) {
    const link = "/analysis/" + entry.id;
    views.push(entry.id === id ? current : {id: entry.id, src: link + "/preview", link, crop: entry.root !== entry.id});
  }
  if (!views.includes(current)) views.push(current);
  saveView();
  updateHints();
}
