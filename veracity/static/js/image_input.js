// A modal owns its inputs. Pasting into Compare must never start a check.
export function isImage(file) {
  return file.type.startsWith("image/") || /\.(heic|heif|avif|tiff?|jpe?g|png|webp|gif|bmp)$/i.test(file.name);
}

// Accept links the way people type them, such as example.com/cat.jpg.
export function asLink(text) {
  const link = text.trim();
  if (/^https?:\/\/\S+$/i.test(link)) return link;
  const bare = /^[\w-]+(\.[\w-]+)+(:\d+)?([/?#]\S*)?$/.test(link);
  const filename = /^[^/?#]+\.(jpe?g|png|webp|gif|heic|heif|avif|tiff?|bmp)$/i.test(link);
  return bare && !filename ? "https://" + link : null;
}

export function imageInput({dialog = null, highlight, files, text}) {
  const active = () => document.querySelector("dialog[open]") === dialog;
  const editing = event => event.target.closest?.("input, textarea, [contenteditable]");
  const external = data => !data.types.includes("application/x-trace-machine");
  let depth = 0;
  function reset() {
    depth = 0;
    highlight(false);
  }

  function receive(event, data) {
    if (!active() || !data || !external(data)) return;
    if (data.files.length) {
      // Never send unrelated clipboard files to a checker.
      const items = Array.from(data.files);
      const images = event.type === "paste" ? items.filter(isImage) : items;
      if (!images.length) return;
      event.preventDefault();
      files(images);
    } else if (!editing(event)) {
      const uris = data.getData("text/uri-list").split(/\r?\n/).filter(line => !line.startsWith("#"));
      const value = uris.join("\n").trim() || data.getData("text/plain").trim();
      if (/^https?:\/\//i.test(value)) {
        event.preventDefault();
        text(value);
      }
    }
  }

  document.addEventListener("paste", event => receive(event, event.clipboardData));
  document.addEventListener("dragenter", event => {
    const data = event.dataTransfer;
    if (active() && external(data) && (data.types.includes("Files") ||
        (data.types.includes("text/uri-list") && !editing(event))) && ++depth === 1) highlight(true);
  });
  document.addEventListener("dragleave", () => { if (depth && --depth === 0) reset(); });
  document.addEventListener("dragover", event => {
    const types = event.dataTransfer.types;
    if (types.includes("Files") || (active() && !editing(event) &&
        (types.includes("text/uri-list") || types.includes("text/plain")))) event.preventDefault();
  });
  document.addEventListener("drop", event => {
    reset();
    if (event.dataTransfer.types.includes("Files")) event.preventDefault();
    receive(event, event.dataTransfer);
  });
  dialog?.addEventListener("close", reset);
}
