import { imageInput } from "./image_input.js";

// Zoom, pan and comparison never upload or modify the image.
export function enableViewer(getViews) {
  const $ = id => document.getElementById(id);
  const viewer = $("viewer");
  const image = $("result-image");
  const stage = $("crop-stage");
  const zoom = $("zoom");
  let pan;

  function setZoom(on) {
    const width = image.clientWidth;
    viewer.classList.toggle("zoomed", on);
    zoom.querySelector("span").textContent = on ? "Fit image" : "Zoom in";
    if (on) {
      stage.style.width = Math.round(width * 2.5) + "px";
      viewer.scrollLeft = (viewer.scrollWidth - viewer.clientWidth) / 2;
      viewer.scrollTop = (viewer.scrollHeight - viewer.clientHeight) / 2;
    } else {
      stage.style.removeProperty("width");
      viewer.scrollLeft = viewer.scrollTop = 0;
    }
  }
  zoom.onclick = () => setZoom(!viewer.classList.contains("zoomed"));
  document.addEventListener("click", event => {
    if (event.target.closest("#crop-start, [data-select-region]")) setZoom(false);
  });
  viewer.addEventListener("pointerdown", e => {
    if (!viewer.classList.contains("zoomed") || e.pointerType === "touch" || e.button !== 0) return;
    pan = [viewer.scrollLeft + e.clientX, viewer.scrollTop + e.clientY];
    viewer.setPointerCapture(e.pointerId);
  });
  viewer.addEventListener("pointermove", e => {
    if (!pan) return;
    viewer.scrollLeft = pan[0] - e.clientX;
    viewer.scrollTop = pan[1] - e.clientY;
  });
  viewer.addEventListener("lostpointercapture", () => { pan = null; });

  const dialog = $("compare-dialog");
  const right = $("compare-right");
  const note = $("compare-note");
  const file = $("second-file");
  const target = $("compare-target");
  const choices = $("compare-history");
  let localURL;

  function compare(src, label, local = false) {
    if (localURL) URL.revokeObjectURL(localURL);
    localURL = local ? src : null;
    right.hidden = true;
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
    };
    right.onerror = () => {
      note.textContent = "This image couldn't be displayed. Try another file or a direct image link.";
    };
    right.src = src;
  }

  function compareFile(file) {
    if (file) compare(URL.createObjectURL(file), file.name || "Pasted image", true);
  }

  imageInput({
    dialog,
    highlight: on => target.classList.toggle("dragging", on),
    files: ([file]) => compareFile(file),
    text: value => compare(value.split(/\s/)[0], "Image from a link"),
  });

  // History previews use the existing reports. No new checks or history entries.
  function historyChoices(currentId) {
    choices.replaceChildren();
    for (const {id} of window.recentChecks.entries()) {
      if (id === currentId) continue;
      const src = "/analysis/" + id + "/preview";
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn";
      const thumb = new Image();
      thumb.alt = "Compare with recent image " + (choices.childElementCount + 1);
      thumb.loading = "lazy";
      thumb.src = src + "?small=1";
      thumb.onerror = () => {
        button.remove();
        if (!choices.childElementCount) choices.parentElement.hidden = true;
      };
      button.append(thumb);
      button.onclick = () => {
        compare(src, "Image from history");
        choices.parentElement.open = false;
      };
      choices.append(button);
    }
    choices.parentElement.hidden = !choices.childElementCount;
    choices.parentElement.open = false;
  }

  document.addEventListener("click", e => {
    const button = e.target.closest("#compare, [data-compare]");
    if (!button) return;
    $("compare-left").src = image.src;
    const views = getViews();
    const current = views.find(view => new URL(view.src, location.href).href === image.src);
    const other = views.find(view => view !== current);
    if (button.dataset.compare) compare(button.dataset.compare, "Similar image from its source");
    else compare(other?.src, other?.crop ? "Crop" : "Original");
    historyChoices(current?.id);
    dialog.showModal();
  });
  $("compare-file").onclick = () => file.click();
  file.onchange = () => {
    compareFile(file.files[0]);
    file.value = "";
  };
  dialog.onclose = () => {
    compare(null);
    choices.replaceChildren();
    $("compare-left").removeAttribute("src");
  };
  return {
    reset() {
      setZoom(false);
      stage.dispatchEvent(new Event("reset-crop"));
    }
  };
}
