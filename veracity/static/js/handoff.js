// Carry dropped files to the page that can check them. Files wait in this
// browser's own storage for one page load and are removed as they're read.
const NAME = "trace-machine-handoff";

function open() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(NAME, 1);
    request.onupgradeneeded = () => request.result.createObjectStore("items");
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function run(mode, action) {
  const db = await open();
  try {
    return await new Promise((resolve, reject) => {
      const transaction = db.transaction("items", mode);
      const request = action(transaction.objectStore("items"));
      transaction.oncomplete = () => resolve(request.result);
      transaction.onerror = transaction.onabort = () => reject(transaction.error);
    });
  } finally { db.close(); }
}

export async function send(page, item) {
  try {
    await run("readwrite", store => store.put({...item, page, time: Date.now()}, "next"));
    location.assign(page);
  } catch {
    window.showToast("Your browser blocked that. Open the page and choose the image there.");
  }
}

export async function take(page) {
  try {
    const item = await run("readonly", store => store.get("next"));
    if (!item) return null;
    await run("readwrite", store => store.delete("next"));
    return item.page === page && Date.now() - item.time < 60000 ? item : null;
  } catch { return null; }
}
