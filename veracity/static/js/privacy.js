// The save or private choice, remembered on this browser.
const key = "trace-machine-private";

export function isPrivate() {
  try { return localStorage.getItem(key) === "1"; } catch { return false; }
}

export function remember(on) {
  try { localStorage.setItem(key, on ? "1" : "0"); } catch {}
}

export function showOverlay(on) {
  document.getElementById("drop-note").textContent = isPrivate() ?
    "Private. Nothing is saved." : "The image is saved, and you get a link.";
  document.getElementById("drop-overlay").hidden = !on;
}

export const ONE_AT_A_TIME = "Private checks take one image at a time. Choose Save and share to check several.";
