export function selectedFiles(files) {
  return Array.from(files, (file) => ({file, path: file.webkitRelativePath || ""}));
}

function readFile(entry, path) {
  return new Promise((resolve, reject) => entry.file((file) => resolve({file, path}), reject));
}

async function readDirectory(directory, path = directory.name) {
  const reader = directory.createReader();
  const readBatch = () => new Promise((resolve, reject) => reader.readEntries(resolve, reject));
  const files = [];
  for (let entries = await readBatch(); entries.length; entries = await readBatch()) {
    for (const entry of entries) {
      if (entry.name.startsWith(".")) continue;
      const child = `${path}/${entry.name}`;
      if (entry.isDirectory) files.push(...await readDirectory(entry, child));
      else if (entry.isFile) files.push(await readFile(entry, child));
    }
  }
  return files;
}

export async function droppedFiles(transfer) {
  const items = Array.from(transfer.items || []).filter((item) => item.kind === "file");
  if (!items.length) return selectedFiles(transfer.files);
  // The browser only exposes the transfer entries and files during the drop event.
  const sources = items.map((item) => ({
    entry: (item.getAsEntry || item.webkitGetAsEntry)?.call(item),
    file: item.getAsFile(),
  }));
  const groups = await Promise.all(sources.map(async ({entry, file}) => {
    if (entry?.isDirectory) return entry.name.startsWith(".") ? [] : readDirectory(entry);
    if (file) return selectedFiles([file]);
    return entry?.isFile ? [await readFile(entry, "")] : [];
  }));
  return groups.flat();
}
