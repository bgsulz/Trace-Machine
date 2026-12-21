import { imageInput } from "./image_input.js";

// Compare two images. Nothing here uploads or modifies either one.
export function enableCompare(getViews, getCurrent) {
  const $ = id => document.getElementById(id);
  const dialog = $("compare-dialog");
  const area = $("comparison");
  const left = $("compare-left");
  const right = $("compare-right");
  const note = $("compare-note");
  const file = $("second-file");
  const target = $("compare-target");
  const choices = $("compare-history");
  const wipe = $("compare-wipe");
  const MAX_ZOOM = 8;
  let localURL;
  let zoom, x, y; // Shared by both images. x and y are fractions of the frame.
  let match = null; // {side, box}: the part of one image that the other one shows.
  let drag = null;

  const viewMode = () => dialog.querySelector('[name="compare-view"]:checked').value;
  const loaded = img => !img.hidden && img.naturalWidth > 0;
  const clamp = (value, limit) => Math.min(limit, Math.max(-limit, value));

  function move(nextZoom, nextX = x, nextY = y) {
    zoom = Math.min(MAX_ZOOM, Math.max(1, nextZoom));
    x = clamp(nextX, (zoom - 1) / 2);
    y = clamp(nextY, (zoom - 1) / 2);
    area.style.setProperty("--move", `translate(${x * 100}%, ${y * 100}%) scale(${zoom})`);
    area.classList.toggle("is-zoomed", zoom > 1);
    $("compare-zoom-out").disabled = zoom === 1;
    $("compare-zoom-in").disabled = zoom === MAX_ZOOM;
  }

  // Keep the same spot under the pointer while zooming.
  function zoomAt(factor, px = 0, py = 0) {
    const next = Math.min(MAX_ZOOM, Math.max(1, zoom * factor));
    move(next, px - (px - x) / zoom * next, py - (py - y) / zoom * next);
  }

  function place(img, box) {
    const [l, t, w, h] = box || [0, 0, 1, 1];
    Object.assign(img.style, {
      left: -l / w * 100 + "%", top: -t / h * 100 + "%", width: 100 / w + "%", height: 100 / h + "%",
    });
  }

  function layout() {
    const both = loaded(right);
    $("compare-bar").hidden = !both;
    const mode = both ? viewMode() : "side";
    area.dataset.view = mode;
    $("compare-slider").hidden = mode !== "wipe";
    $("compare-file").textContent = both ? "Choose another image" : "Choose an image";
    place(left, match?.side === "left" ? match.box : null);
    place(right, match?.side === "right" ? match.box : null);
    const ratio = img => img.naturalWidth / img.naturalHeight || 1;
    // With a known match, both frames take the shape of the smaller picture.
    const shared = match?.side === "left" ? ratio(right) : ratio(left);
    left.closest(".compare-frame").style.setProperty("--ratio", shared);
    right.closest(".compare-frame").style.setProperty("--ratio", match || mode === "wipe" ? shared : ratio(right));
    $("compare-shapes").hidden = mode !== "wipe" || Boolean(match) || Math.abs(ratio(left) / ratio(right) - 1) < .02;
  }

  function compare(src, label, {local = false, aligned = null} = {}) {
    if (localURL) URL.revokeObjectURL(localURL);
    localURL = local ? src : null;
    match = aligned;
    right.hidden = true;
    move(1, 0, 0);
    layout();
    if (!src) {
      right.onload = right.onerror = null;
      right.removeAttribute("src");
      note.textContent = "Drop or paste a second image or link here";
      return;
    }
    note.textContent = "Opening image…";
    right.onload = () => {
      right.hidden = false;
      note.textContent = label;
      $("compare-slider").lastElementChild.textContent = label;
      layout();
    };
    right.onerror = () => {
      note.textContent = "This image couldn't be displayed. Try another file or a direct image link.";
    };
    right.src = src;
  }

  function compareFile(chosen) {
    if (chosen) compare(URL.createObjectURL(chosen), chosen.name || "Pasted image", {local: true});
  }

  function alignment(current, other) {
    if (current?.box && current.parent === other) return {side: "right", box: current.box};
    if (other?.box && other.parent === current) return {side: "left", box: other.box};
    return null;
  }

  imageInput({
    dialog,
    highlight: on => target.classList.toggle("dragging", on),
    files: ([first]) => compareFile(first),
    text: value => compare(value.split(/\s/)[0], "Image from a link"),
  });

  // History previews use the existing reports. No new checks or history entries.
  function historyChoices(currentId) {
    choices.replaceChildren();
    for (const {id, finding} of window.recentChecks.entries()) {
      if (id === currentId) continue;
      const src = "/analysis/" + id + "/preview";
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn";
      const thumb = new Image();
      thumb.alt = "Compare with recent image " + (choices.childElementCount + 1) + (finding ? ", " + finding : "");
      thumb.loading = "lazy";
      thumb.src = src + "?small=1";
      thumb.onerror = () => {
        button.remove();
        if (!choices.childElementCount) choices.parentElement.hidden = true;
      };
      button.append(thumb);
      button.onclick = () => {
        compare(src, "Image from history", {aligned: alignment(getCurrent(), getViews().find(view => view.id === id))});
        choices.parentElement.open = false;
      };
      choices.append(button);
    }
    choices.parentElement.hidden = !choices.childElementCount;
    choices.parentElement.open = false;
  }

  document.addEventListener("click", event => {
    const button = event.target.closest("#compare, [data-compare]");
    if (!button) return;
    const current = getCurrent();
    left.src = $("result-image").src;
    // A crop is most useful beside the image it came from.
    const other = current?.parent || getViews().find(view => view !== current);
    dialog.querySelector('[value="side"]').checked = true;
    wipe.value = 50;
    area.style.setProperty("--wipe", "50%");
    if (button.dataset.compare) {
      const box = button.dataset.compareBox?.split(",").map(Number);
      compare(button.dataset.compare, "Similar image from its source", {aligned: box ? {side: "right", box} : null});
    } else compare(other?.src, other?.crop ? "Crop" : "Original", {aligned: alignment(current, other)});
    historyChoices(current?.id);
    dialog.showModal();
  });
  left.onload = layout;

  dialog.querySelectorAll('[name="compare-view"]').forEach(choice => { choice.onchange = layout; });
  wipe.oninput = () => area.style.setProperty("--wipe", wipe.value + "%");
  $("compare-zoom-in").onclick = () => zoomAt(1.6);
  $("compare-zoom-out").onclick = () => zoomAt(1 / 1.6);

  // The pointer's place in a frame, from -0.5 to 0.5 with 0 at the center.
  function spot(event, frame) {
    const rect = frame.getBoundingClientRect();
    return [(event.clientX - rect.left) / rect.width - .5, (event.clientY - rect.top) / rect.height - .5];
  }
  area.addEventListener("wheel", event => {
    const frame = event.target.closest(".compare-frame");
    if (!frame || !loaded(right)) return;
    event.preventDefault();
    zoomAt(Math.exp(-event.deltaY / 400), ...spot(event, frame));
  }, {passive: false});

  function slide(event) {
    const value = Math.min(100, Math.max(0, (spot(event, drag.frame)[0] + .5) * 100));
    wipe.value = value;
    area.style.setProperty("--wipe", value + "%");
  }
  area.addEventListener("pointerdown", event => {
    const frame = event.target.closest(".compare-frame");
    if (!frame || event.button !== 0 || !loaded(right)) return;
    const sliding = viewMode() === "wipe" && zoom === 1;
    if (!sliding && zoom === 1) return;
    drag = {frame, sliding, from: spot(event, frame), x, y};
    area.setPointerCapture(event.pointerId);
    if (sliding) slide(event);
  });
  area.addEventListener("pointermove", event => {
    if (!drag) return;
    if (drag.sliding) return slide(event);
    const [px, py] = spot(event, drag.frame);
    move(zoom, drag.x + px - drag.from[0], drag.y + py - drag.from[1]);
  });
  area.addEventListener("lostpointercapture", () => { drag = null; });

  $("compare-file").onclick = () => file.click();
  file.onchange = () => {
    compareFile(file.files[0]);
    file.value = "";
  };
  dialog.onclose = () => {
    compare(null);
    choices.replaceChildren();
    left.removeAttribute("src");
  };
}
