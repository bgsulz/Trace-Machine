// Zoom and pan never upload or modify the image.
export function enableViewer() {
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

  return {
    reset() {
      setZoom(false);
      stage.dispatchEvent(new Event("reset-crop"));
    }
  };
}
