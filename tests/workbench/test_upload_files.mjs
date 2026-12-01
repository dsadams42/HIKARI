import assert from "node:assert/strict";
import test from "node:test";
import {droppedFiles, selectedFiles} from "../../src/hikari/workbench/browser/static/upload-files.mjs";

function fileEntry(name) {
  return {name, isFile: true, file: (resolve) => resolve({name, size: 10})};
}

function folderEntry(name, ...batches) {
  return {
    name, isDirectory: true,
    createReader() {
      let index = 0;
      return {readEntries: (resolve) => resolve(batches[index++] ?? [])};
    },
  };
}

test("reads nested dropped folders without losing later directory batches", async () => {
  const folder = folderEntry("bundle",
    [folderEntry("task-a", [fileEntry("input.json"), fileEntry("output.csv")])],
    [folderEntry("task-b", [fileEntry("input.json"), fileEntry("output.csv")])],
    [folderEntry(".git", [fileEntry("hidden.txt")]), fileEntry("context.md")],
  );
  const plain = {name: "notes.txt", size: 10};
  const result = await droppedFiles({items: [
    {kind: "file", webkitGetAsEntry: () => folder, getAsFile: () => ({name: "bundle", size: 0})},
    {kind: "file", webkitGetAsEntry: () => null, getAsFile: () => plain},
    {kind: "string"},
  ]});
  assert.deepEqual(result.map(({path}) => path), [
    "bundle/task-a/input.json", "bundle/task-a/output.csv",
    "bundle/task-b/input.json", "bundle/task-b/output.csv",
    "bundle/context.md", "",
  ]);
  assert.equal(result.at(-1).file, plain);
});

test("preserves file-picker paths and accepts ordinary drops without directory entries", async () => {
  const file = {name: "input.json", size: 10, webkitRelativePath: "task/input.json"};
  assert.deepEqual(selectedFiles([file]), [{file, path: "task/input.json"}]);
  assert.deepEqual(await droppedFiles({files: [file]}), selectedFiles([file]));
});
