import { take } from "./handoff.js";
import { asLink, imageInput, isImage } from "./image_input.js";

const $ = id => document.getElementById(id);
const form = $("batch-form");
const input = $("batch-files");
const links = $("batch-urls");
const submit = $("batch-submit");
const limit = Number(form.dataset.limit);
const maxBytes = Number(form.dataset.maxBytes);
const files = [];
let busy = false;

// Links in progress survive a visit to another page. Files can't, so leaving
// with files waiting or checks running asks first.
const draft = "trace-machine-batch-links";
try { links.value ||= sessionStorage.getItem(draft) || ""; } catch {}
window.addEventListener("beforeunload", event => { if (files.length || busy) event.preventDefault(); });

function lines() {
  return links.value.split(/\r?\n/).map(line => asLink(line) || line.trim()).filter(Boolean);
}

function removeFile(item) {
  URL.revokeObjectURL(item.preview);
  files.splice(files.indexOf(item), 1);
}

function addFiles(selected) {
  if (busy) return;
  const skipped = [];
  for (const file of selected) {
    if (files.length >= limit) {
      skipped.push("Only " + limit + " files fit in a batch.");
      break;
    }
    if (!isImage(file)) {
      skipped.push(file.name + " isn’t an image.");
    } else if (file.size >= maxBytes) {
      skipped.push(file.name + " is too large.");
    } else {
      files.push({file, preview: URL.createObjectURL(file), label: file.name || "Pasted image"});
    }
  }
  update(skipped.join(" "));
}

function linkItems() {
  return [...new Set(lines())].map(url => ({url, label: url}));
}

function rowFor(item) {
  const row = $("batch-row").content.firstElementChild.cloneNode(true);
  const label = row.querySelector(".batch-label");
  label.textContent = label.title = item.label;
  if (item.file) {
    const img = row.querySelector("img");
    row.querySelector(".icon").remove();
    img.hidden = false;
    img.onerror = () => { img.hidden = true; };
    img.src = item.preview;
  }
  const remove = row.querySelector("button");
  remove.setAttribute("aria-label", "Remove " + item.label);
  remove.onclick = () => {
    if (item.file) removeFile(item);
    else links.value = lines().filter(url => url !== item.url).join("\n");
    update();
  };
  return row;
}

function update(message = "") {
  try { sessionStorage.setItem(draft, links.value); } catch {}
  const urls = linkItems();
  const items = [...files, ...urls];
  const total = items.length;
  const duplicates = lines().length - urls.length;
  const invalid = urls.find(item => !/^https?:\/\/\S+$/i.test(item.url));
  $("batch-list").replaceChildren(...items.slice(0, limit + 1).map(rowFor));
  $("batch-count").textContent = total + " / " + limit;
  $("batch-clear").hidden = !total;
  $("queue-empty").hidden = total > 0;
  submit.textContent = total ? "Check " + total + (total === 1 ? " image" : " images") : "Check images";
  submit.disabled = !total || total > limit || invalid;
  if (total > limit) message = "Remove " + (total - limit) + " to fit this batch.";
  else if (invalid) message = "Link " + (urls.indexOf(invalid) + 1) + " doesn’t look like a link. Links look like example.com/picture.jpg.";
  else if (!message && duplicates) message = "Repeated links will be checked once.";
  $("batch-status").textContent = message;
}

$("choose-files").hidden = $("batch-drop-note").hidden = false;
input.hidden = true;
$("choose-files").onclick = () => input.click();
input.onchange = () => {
  addFiles(input.files);
  input.value = "";
};
links.oninput = () => update();
$("batch-clear").onclick = () => {
  files.slice().forEach(removeFile);
  links.value = "";
  update();
  $("choose-files").focus();
};
imageInput({
  highlight: on => $("batch-drop").classList.toggle("dragging", on),
  files: addFiles,
  text: value => {
    if (busy) return;
    links.value = [links.value.trim(), value].filter(Boolean).join("\n");
    update();
  },
});
update();
const waiting = await take("/batch");
if (waiting?.files) addFiles(waiting.files);

async function runItem(item, index) {
  const slot = $("batch-grid").children[index];
  const state = slot.querySelector(".muted");
  state.textContent = "Checking…";
  const data = new FormData();
  data.set("csrf_token", form.elements.csrf_token.value);
  data.set("index", index + 1);
  if (item.file) data.set("files", item.file);
  else data.set("urls", item.url);
  try {
    const response = await fetch(form.dataset.endpoint, {method: "POST", body: data});
    const result = await response.json().catch(() => ({}));
    if (!response.ok || !result.html) {
      state.textContent = result.error || (response.status === 413 ? "File too large." :
        "Unable to check this image. Reload and try again.");
      return false;
    }
    slot.className = "";
    slot.innerHTML = result.html;
    window.htmx?.process(slot);
    if (result.recent) {
      window.recentChecks.save(result.recent);
      item.id = result.recent.id;
    }
    item.clue = slot.querySelector('[data-clue="1"]') !== null;
    return !result.error;
  } catch {
    state.textContent = "Connection interrupted. Try again.";
    return false;
  }
}

form.onsubmit = async event => {
  event.preventDefault();
  if (busy || submit.disabled) return;
  busy = true;
  const items = [...files, ...linkItems()];
  const progress = $("batch-progress");
  const title = $("batch-title");
  progress.max = items.length;
  progress.value = 0;
  form.hidden = $("batch-intro").hidden = true;
  $("batch-results").hidden = false;
  title.textContent = "Checking images…";
  title.focus();
  window.scrollTo(0, 0);

  for (const item of items) {
    const row = rowFor(item);
    const state = document.createElement("span");
    state.className = "muted";
    state.textContent = "Waiting";
    row.querySelector("button").replaceWith(state);
    $("batch-grid").append(row);
  }
  $("batch-list").replaceChildren();
  let failed = 0;
  function report() {
    $("batch-summary").textContent = progress.value + " of " + items.length + " finished" +
      (failed ? " · " + failed + " failed" : "");
  }
  report();

  // Uploads update the signed session cookie for ownership. Send those in
  // sequence so a parallel response can't overwrite a previous file's ID.
  const queue = items.map((item, i) => i).filter(i => items[i].url);
  async function worker(indices) {
    while (indices.length) {
      const index = indices.shift();
      if (!await runItem(items[index], index)) failed++;
      progress.value++;
      report();
    }
  }
  await Promise.all([worker(files.map((_, i) => i)), worker(queue), worker(queue), worker(queue)]);
  files.slice().forEach(removeFile);
  links.value = "";
  try { sessionStorage.removeItem(draft); } catch {}
  busy = false;
  title.textContent = "Batch results";
  document.title = "Batch results · Trace Machine";
  $("batch-actions").hidden = false;
  progress.hidden = true;
  sortResults(items, failed);
  await saveResults(items, failed);
};

// Images with clues come first. The rest fold away.
function sortResults(items, failed) {
  const slots = Array.from($("batch-grid").children);
  const quiet = items.map((item, i) => item.id && !item.clue ? slots[i] : null).filter(Boolean);
  const clues = items.filter(item => item.clue).length;
  const checked = items.length - failed;
  $("batch-grid").prepend(...items.map((item, i) => item.clue ? slots[i] : null).filter(Boolean));
  $("batch-summary").textContent = clues + " of " + checked + (checked === 1 ? " image contains" : " images contain") +
    " clues." + (failed ? " " + failed + " couldn’t be checked." : "");
  if (!quiet.length) return;
  const group = $("batch-quiet");
  group.querySelector("ol").append(...quiet);
  group.querySelector("summary").textContent = quiet.length + (quiet.length === 1 ? " image" : " images") + " with no clues";
  group.hidden = false;
  group.open = !clues;
}

// Give the results a link. Filenames stay in this tab.
async function saveResults(items, failed) {
  const saved = items.filter(item => item.id);
  if (!saved.length) return;
  const body = new FormData();
  body.set("csrf_token", form.elements.csrf_token.value);
  body.set("failed", failed);
  for (const item of saved) body.append("id", item.id);
  try {
    const response = await fetch(form.dataset.save, {method: "POST", body});
    if (!response.ok) throw new Error();
    const {url} = await response.json();
    const names = Object.fromEntries(saved.filter(item => item.file).map(item => [item.id, item.label]));
    try { sessionStorage.setItem("trace-machine-names", JSON.stringify(names)); } catch {}
    history.replaceState(null, "", url);
    $("batch-link").dataset.copy = new URL(url, location.href).href;
    $("batch-csv").href = url + ".csv";
    $("batch-link").hidden = $("batch-csv").hidden = false;
  } catch { window.showToast("These results have no link. Reloading the page will clear them."); }
}
