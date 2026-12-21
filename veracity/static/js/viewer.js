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
  function compare(src, label) {
    if (right.src.startsWith("blob:") && right.dataset.local) URL.revokeObjectURL(right.src);
    delete right.dataset.local;
    right.hidden = true;
    note.textContent = src ? "Opening image…" : "Choose a second image to compare.";
    if (!src) return;
    right.onload = () => { right.hidden = false; note.textContent = label; };
    right.onerror = () => { note.textContent = "This image couldn't be displayed. Choose a different file."; };
    right.src = src;
  }
  document.addEventListener("click", e => {
    const button = e.target.closest("#compare, [data-compare]");
    if (!button) return;
    $("compare-left").src = image.src;
    const other = getViews().find(view => new URL(view.src, location.href).href !== image.src);
    if (button.dataset.compare) compare(button.dataset.compare, "Similar image from its source");
    else compare(other?.src, other?.crop ? "Crop" : "Original");
    dialog.showModal();
  });
  $("compare-file").onclick = () => file.click();
  file.onchange = () => {
    if (!file.files[0]) return;
    compare(URL.createObjectURL(file.files[0]), file.files[0].name);
    right.dataset.local = "true";
  };
  dialog.onclose = () => {
    if (right.dataset.local) URL.revokeObjectURL(right.src);
    delete right.dataset.local;
    right.removeAttribute("src");
    $("compare-left").removeAttribute("src");
    file.value = "";
  };
  return {
    reset() {
      setZoom(false);
      stage.dispatchEvent(new Event("reset-crop"));
    }
  };
}
