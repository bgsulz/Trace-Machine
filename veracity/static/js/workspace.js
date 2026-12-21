import { labelAskButtons } from "./ask.js";
import { send, take } from "./handoff.js";
import { asLink, imageInput } from "./image_input.js";
import { isPrivate, ONE_AT_A_TIME, remember, showOverlay } from "./privacy.js";
import { enableCompare } from "./compare.js";
import { enableViewer } from "./viewer.js";

const $ = id => document.getElementById(id);
const workspace = $("workspace");
const image = $("result-image");
const form = $("analyze-form");
const reportTitle = $("report-title");
const progress = $("check-status");
const count = $("check-count");
const privacy = $("private");
const views = [];
const slots = ["regions", "image-details", "summary", "file-checks", "slot-human", "slot-synthid", "matches", "report-actions", "overview"];
const MIN_CROP = Number($("crop-stage").dataset.minPx);
let current;
let pending;
let queuedCrop;
const viewer = enableViewer();
enableCompare(() => views, () => current);

// Show a problem beside the thing that caused it.
function error(message, link = "") {
  const start = !$("start").hidden;
  for (const [id, text] of [["start-error", start ? message : ""], ["check-error", start ? "" : message]]) {
    $(id).hidden = !text;
    $(id).textContent = text;
  }
  $("image_url").toggleAttribute("aria-invalid", Boolean(message && link));
  if (message && link && start) {
    $("image_url").value = link;
    $("image_url").select();
  }
}

// A private check exists only in this tab.
const holdsPrivate = () => Boolean(current?.private || views.some(view => view.private));
function mayLeave() {
  return !holdsPrivate() || confirm("This erases your private check. Start a new one?");
}
window.addEventListener("beforeunload", event => { if (holdsPrivate()) event.preventDefault(); });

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
  const small = image.naturalWidth < MIN_CROP || image.naturalHeight < MIN_CROP;
  $("crop-start").hidden = small;
  $("crop-small").hidden = !small;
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
  const headline = $("summary").querySelector("[data-headline]")?.dataset.headline || "What we found";
  reportTitle.textContent = !pending ? headline : current.crop ? "Checking selection…" : "Checking image…";
  $("file-title").parentElement.hidden = false;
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
  $("trail").hidden = true;
  updateReportHeader();
  setImage(view.src);
  error("");
  updateHints();
}

function updateHints() {
  $("overview").parentElement.hidden = !$("overview").childElementCount;
  const remove = $("report-actions").querySelector("[data-delete]");
  if (remove && window.recentChecks.canDelete(current.id)) remove.hidden = false;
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
  if (!mayLeave()) return;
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

function insert(id, html) {
  const slot = $(id);
  slot.replaceChildren();
  slot.insertAdjacentHTML("beforeend", html);
  window.htmx?.process(slot);
}

// Hold a place for every check so the list keeps one order as results arrive.
function showPending(titles) {
  for (const [slug, title] of Object.entries(titles)) {
    const row = document.createElement("div");
    row.className = "result-row result-row--pending";
    row.dataset.pending = slug;
    const label = document.createElement("span");
    label.className = "result-title";
    label.textContent = title;
    const note = document.createElement("span");
    note.className = "result-text";
    note.textContent = "Checking…";
    row.append(label, note);
    const slot = $("slot-" + slug);
    if (slot) slot.replaceChildren(row);
    else $("file-checks").append(row);
    if (slot) $("other-sources").hidden = false;
  }
}

function showCheck(slug, html) {
  const row = workspace.querySelector(`[data-pending="${slug}"]`);
  if (!row) return;
  const slot = row.parentElement;
  row.insertAdjacentHTML("beforebegin", html);
  row.remove();
  window.htmx?.process(slot);
}

// Keep rows someone already opened open when the finished list replaces them.
function finishChecks(html) {
  const open = Array.from($("file-checks").querySelectorAll("details[open]"), row => row.id).filter(Boolean);
  insert("file-checks", html);
  for (const id of open) {
    const row = $(id);
    if (!row) continue;
    row.open = true;
    const group = row.parentElement.closest("details");
    if (group) group.open = true;
  }
}

async function* readEvents(response) {
  if (!response.ok || !response.headers.get("content-type")?.includes("application/x-ndjson")) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.error || (response.status === 413 ? "That file is too large. Try one under 20 MB." :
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

async function run(data, view, link = "") {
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
        showPending(event.pending);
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
        showCheck(event.slug, event.html);
        count.value++;
        updateCount();
      } else if (event.kind === "done") {
        insert("regions", event.regions);
        insert("image-details", event.details);
        insert("matches", event.matches);
        insert("summary", event.summary);
        finishChecks(event.file_checks);
        insert("report-actions", event.actions);
        insert("overview", event.overview || "");
        labelAskButtons();
        view.id = event.id;
        view.link = event.link;
        views.push(view);
        if (view.id) {
          history.pushState(null, "", view.link);
          window.recentChecks.save({...event.recent, box: view.box, parent: view.parent?.id}, views[0].id);
        }
        pending = null;
        updateReportHeader();
        document.title = reportTitle.textContent + " · Trace Machine";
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
    error(err instanceof TypeError ? "The connection was interrupted. Try again." : err.message, link);
  }
}

function submitCrop(data) {
  if (pending) {
    queuedCrop = data;
    updateCount();
    return;
  }
  // Where the crop sits in its parent, so Compare can line them up.
  const box = ["left", "top", "width", "height"].map(side => Number(data.get("crop_" + side)));
  if (current.private) {
    data.set("private", "1");
    // No server-side parent exists for a private check.
    data.set("file", current.blob, "private-image");
    run(data, {private: true, crop: true, parent: current, box});
  } else {
    data.set("parent", current.id);
    run(data, {crop: true, parent: current, box});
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
  if (!mayLeave()) return;
  if (current) {
    reset();
    if (location.pathname !== "/") history.pushState(null, "", "/");
  }
  const data = new FormData(form);
  data.delete("file");
  data.delete("image_url");
  if (file) data.set("file", file);
  else data.set("image_url", link);
  run(data, {private: privacy.checked, blob: file, src: file ? URL.createObjectURL(file) : preview},
    preview ? "" : link);
}

function startFiles(files) {
  if (files.length === 1) start(files[0]);
  else if (privacy.checked) error(ONE_AT_A_TIME);
  else if (mayLeave()) send("/batch", {files});
}

form.addEventListener("submit", event => {
  event.preventDefault();
  const field = $("image_url");
  const link = asLink(field.value);
  if (!link) {
    error(field.value.trim() ? "That doesn’t look like a link. Links look like example.com/picture.jpg." :
      "Paste a link to an image first.", field.value.trim());
    return field.focus();
  }
  start(null, link);
});
form.querySelector("[data-file-trigger]").onclick = () => $("file").click();
$("file").onchange = () => { if ($("file").files[0]) start($("file").files[0]); };
document.querySelectorAll("[data-sample]").forEach(button => {
  button.onclick = () => start(null, new URL(button.dataset.sample, location.href).href, button.dataset.sample);
});
privacy.checked = isPrivate();
form.querySelectorAll('[name="private"]').forEach(choice => {
  choice.onchange = () => remember(privacy.checked);
});

imageInput({
  highlight: showOverlay,
  files: startFiles,
  text: value => { if (/^https?:\/\/\S+$/i.test(value)) start(null, value); },
});

document.addEventListener("click", event => {
  const button = event.target.closest("[data-delete]");
  if (!button) return;
  const copies = window.recentChecks.copies(button.dataset.delete);
  const crops = copies.filter(copy => copy.crop).length;
  const dialog = $("delete-dialog");
  $("delete-text").textContent = "This erases the image and its report" +
    (crops ? ", along with " + (crops === 1 ? "1 crop" : crops + " crops") : "") +
    ". Links to them stop working. A fingerprint used to recognize copies stays, along with any votes.";
  dialog.returnValue = "";
  dialog.onclose = async () => {
    if (dialog.returnValue !== "delete") return;
    const token = $("crop-form").elements.csrf_token.value;
    const problem = await window.recentChecks.erase(button.dataset.delete, token);
    if (problem) return error(problem);
    reset();
    history.replaceState(null, "", "/");
    window.showToast("Image deleted.");
  };
  dialog.showModal();
});

document.addEventListener("htmx:afterSettle", () => labelAskButtons());
labelAskButtons();

if (workspace.dataset.id) {
  const id = workspace.dataset.id;
  current = {id, src: image.src, link: location.pathname, crop: workspace.dataset.crop === "1"};
  const parents = new Map();
  for (const entry of window.recentChecks.related(id)) {
    const link = "/analysis/" + entry.id;
    const view = entry.id === id ? current :
      {id: entry.id, src: link + "/preview", link, crop: entry.crop ?? (entry.root !== entry.id)};
    view.box = entry.box;
    parents.set(view, entry.parent);
    views.push(view);
  }
  for (const [view, parent] of parents) view.parent = views.find(other => other.id === parent);
  if (!views.includes(current)) views.push(current);
  saveView();
  updateHints();
} else {
  const waiting = await take("/");
  if (waiting?.files) start(waiting.files[0]);
  else if (waiting?.link) start(null, waiting.link);
}
