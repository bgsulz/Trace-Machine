// Ask an outside checker: copy the image, open the checker, then ask what it
// said. Without clipboard access the button is a plain link.
const canCopy = Boolean(navigator.clipboard?.write && window.ClipboardItem);
const LONGEST_SIDE = 4096;

export function labelAskButtons(root = document) {
  if (!canCopy) return;
  for (const link of root.querySelectorAll("[data-copy-image]")) {
    link.querySelector("[data-ask-label]").textContent = "Copy image and open";
    link.setAttribute("aria-label", link.getAttribute("aria-label").replace(/^Open/, "Copy image and open"));
  }
}

// The clipboard only takes PNG. The preview covers formats browsers can't show.
async function asPng(link) {
  let bitmap;
  for (const url of [link.dataset.copyImage, link.dataset.copyFallback]) {
    try {
      bitmap = await createImageBitmap(await (await fetch(url)).blob());
      break;
    } catch {}
  }
  if (!bitmap) throw new Error("No image");
  const scale = Math.min(1, LONGEST_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  return new Promise((resolve, reject) => canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error("No image")), "image/png"));
}

document.addEventListener("click", async event => {
  const link = event.target.closest("[data-ask]");
  if (!link) return;
  const answers = document.getElementById(link.dataset.ask);
  if (answers) answers.open = true;
  // The second click just opens the checker, in case a popup was blocked.
  if (!canCopy || !link.dataset.copyImage || link.dataset.copied) return;
  event.preventDefault();
  let message = "Image copied. Paste it into the checker.";
  link.setAttribute("aria-busy", "true");
  try {
    await navigator.clipboard.write([new ClipboardItem({"image/png": asPng(link)})]);
  } catch {
    message = "We couldn’t copy the image. Download it, then choose it in the checker.";
  }
  link.removeAttribute("aria-busy");
  const opened = window.open(link.href, "_blank");
  if (opened) opened.opener = null;
  else {
    link.dataset.copied = "1";
    link.querySelector("[data-ask-label]").textContent = "Open";
    message += " Click Open to go there.";
  }
  window.showToast(message);
});
