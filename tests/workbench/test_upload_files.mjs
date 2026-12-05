import assert from "node:assert/strict";
import test from "node:test";
import {droppedFiles, intakeFolderGroups, recommendedForAssessment, selectedFiles} from "../../src/hikari/workbench/browser/static/upload-files.mjs";
import * as uploads from "../../src/hikari/workbench/browser/static/upload-files.mjs";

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

test("groups nested folders by exact prefixes and shows local assessment recommendations", () => {
  const files = [
    {name: "input.json", source_path: "archive/task/input.json"},
    {name: "output.csv", source_path: "archive/task/output.csv"},
    {name: "notes.txt", source_path: "archive/task-later/notes.txt"},
    {name: "secret.txt", source_path: "archive/holdout/secret.txt"},
    {name: "trace.log", source_path: ""},
  ];
  const groups = intakeFolderGroups(files.map((resource) => ({resource})));
  assert.equal(groups.get("archive").length, 4);
  assert.deepEqual(groups.get("archive/task").map(({resource}) => resource.name), ["input.json", "output.csv"]);
  assert.deepEqual(files.map(recommendedForAssessment), [true, true, true, false, false]);
});

function upload(path, content = "abc", details = {}) {
  const file = new File([content], path.split("/").at(-1));
  return {file, path: path.includes("/") ? path : "", ...details};
}

test("suggests only matching JSON input and CSV output files in the same directory", () => {
  const files = [
    upload("box/a/input.json"), upload("box/a/output.csv"),
    upload("box/b/alpha-input.json"), upload("box/b/alpha-output.csv"),
    upload("box/b/beta.json"), upload("box/b/beta.csv"),
    upload("box/c/west-input.json"), upload("box/d/west-output.csv"),
    upload("box/c/input.json"), upload("box/c/generic-output.csv"),
    upload("east-input.json"), upload("east-output.csv"),
    upload("box/holdout/input.json"), upload("box/holdout/output.csv"),
  ];
  const {suggested, ambiguous} = uploads.suggestHistoricalPairs(files);
  assert.deepEqual([...suggested.values()], [
    {pair: "box/a", role: "input"}, {pair: "box/a", role: "output"},
    {pair: "box/b/alpha", role: "input"}, {pair: "box/b/alpha", role: "output"},
    {pair: "box/b/beta", role: "input"}, {pair: "box/b/beta", role: "output"},
    {pair: "east", role: "input"}, {pair: "east", role: "output"},
  ]);
  assert.deepEqual([...ambiguous], files.slice(6, 10));
});

test("suggests bounded, distinct pair names even when long folders share a leaf name", () => {
  const roots = ["east", "west"].map((region) => `${region}/${"regional-station-archive-".repeat(4)}task`);
  const files = roots.flatMap((root) => [upload(`${root}/input.json`), upload(`${root}/output.csv`)]);

  const {suggested, ambiguous} = uploads.suggestHistoricalPairs(files);
  const names = files.map((file) => suggested.get(file)?.pair);
  assert.equal(suggested.size, 4);
  assert.equal(ambiguous.size, 0);
  assert.ok(names.every((name) => name.length <= 80));
  assert.equal(names[0], names[1]);
  assert.equal(names[2], names[3]);
  assert.notEqual(names[0], names[2]);
});

test("the guided selection includes saved examples and recovers unassigned pairs only", () => {
  const record = (id, path, roles = [], pair = "") => ({
    resource_id: id, byte_count: 30,
    resource: {name: path.split("/").at(-1), source_path: path, roles, pair},
  });
  const long = `archive/${"regional-station-archive-".repeat(4)}task`;
  const records = [
    record("previous-in", "archive/one/input.json", ["historical_input"], "one"),
    record("previous-out", "archive/one/output.csv", ["historical_output"], "one"),
    record("recovered-in", `${long}/input.json`), record("recovered-out", `${long}/output.csv`),
    record("holdout-in", "archive/holdout/input.json"), record("holdout-out", "archive/holdout/output.csv"),
    record("restricted-in", "archive/other/input.json", ["holdout_reference"]),
    record("restricted-out", "archive/other/output.csv"),
    record("unmatched-in", "archive/unmatched/input.json"),
    record("notes", "archive/project_context.md"),
    record("other-json", "archive/support/summary.json"), record("other-csv", "archive/support/summary.csv"),
  ];

  assert.deepEqual(uploads.historicalExamplesForAssessment(records).map(({inputId, outputId, needsPair}) =>
    [inputId, outputId, needsPair]), [
    ["previous-in", "previous-out", false],
    ["recovered-in", "recovered-out", true],
  ]);
});

test("the guided selection confirms a pair when either saved half is unassigned", () => {
  const input = {
    resource_id: "saved-in", byte_count: 30,
    resource: {name: "input.json", source_path: "archive/task/input.json",
      roles: ["historical_input"], pair: "archive/task"},
  };
  const output = {
    resource_id: "saved-out", byte_count: 30,
    resource: {name: "output.csv", source_path: "archive/task/output.csv", roles: [], pair: ""},
  };
  for (const files of [[input, output], [output, input]]) {
    const [example] = uploads.historicalExamplesForAssessment(files);
    assert.equal(example.needsPair, true);
  }
});

test("the guided selection skips an entire pair with an ambiguous saved role", () => {
  const files = [
    ["ambiguous", "archive/task/source.json", ["historical_input", "historical_output"]],
    ["input", "archive/task/input.json", ["historical_input"]],
    ["output", "archive/task/output.csv", ["historical_output"]],
  ].map(([id, path, roles]) => ({
    resource_id: id, byte_count: 30,
    resource: {name: path.split("/").at(-1), source_path: path, roles, pair: "archive/task"},
  }));
  assert.deepEqual(uploads.historicalExamplesForAssessment([files[0], files[2]]), []);
  assert.deepEqual(uploads.historicalExamplesForAssessment(files), []);
});

test("leaves competing candidates and intentional classifications for the scientist", () => {
  const files = [
    upload("box/a/north-input.json"), upload("box/a/north-task.json"), upload("box/a/north-output.csv"),
    upload("box/b/input.json", "abc", {role: "context"}), upload("box/b/output.csv"),
  ];
  const {suggested, ambiguous} = uploads.suggestHistoricalPairs(files);
  assert.equal(suggested.size, 0);
  assert.deepEqual([...ambiguous], [...files.slice(0, 3), files[4]]);
});

test("recognizes a filename role marker even when the matching stem is a role alias", () => {
  const files = [
    upload("box/a/task-input.json"), upload("box/a/task-output.csv"),
    upload("box/b/input-task.json"), upload("box/b/output-task.csv"),
    upload("box/c/north-config.json"), upload("box/c/north-results.csv"),
  ];
  const {suggested, ambiguous} = uploads.suggestHistoricalPairs(files);
  assert.deepEqual([...suggested.values()].map(({pair}) => pair), [
    "box/a/task", "box/a/task", "box/b/task", "box/b/task", "box/c/north", "box/c/north",
  ]);
  assert.equal(ambiguous.size, 0);
});

test("leaves an automatic pair for review when another file already uses its pair name", () => {
  const files = [
    upload("box/a/input.json"), upload("box/a/output.csv"),
    upload("box/b/work.json", "{}", {role: "input", pair: "BOX/A"}),
  ];
  const {suggested, ambiguous} = uploads.suggestHistoricalPairs(files);
  assert.equal(suggested.size, 0);
  assert.deepEqual([...ambiguous], files.slice(0, 2));
});

test("reports invalid file names and relative paths with per-file guidance", () => {
  assert.match(uploads.validateIntakeUpload(upload("box/file\n.json")), /rename/i);
  assert.match(uploads.validateIntakeUpload({...upload("box/file.json"), path: "box//file.json"}), /relative path/i);
  assert.match(uploads.validateIntakeUpload({...upload("box/file.json"), path: "box/different.json"}), /relative path/i);
  assert.match(uploads.validateIntakeUpload(upload("box/file.json", "")), /empty/i);
  assert.equal(uploads.validateIntakeUpload(upload("box/box/file.json")), "");
});

test("reuses receipts only after comparing actual bytes and continues after failures", async () => {
  const samePath = "box/a/source.json";
  const resources = [{resource_id: "resource-1", sha256: "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    byte_count: 3, resource: {name: "source.json", source_path: samePath, roles: [], pair: "", transfer_allowed: false}}];
  const sameBytes = upload(samePath);
  const changedBytes = upload(samePath, "def", {resourceId: "resource-1"});
  const result = await uploads.stageUploads([
    changedBytes, sameBytes, upload("box/b/fail.md"), upload("box/b/success.md"),
  ], {
    resources,
    attach: async (_file, {name}) => {
      if (name === "fail.md") throw new Error("Disk unavailable. Retry this file.");
      assert.equal(name, "success.md");
      return {resource_id: "resource-2"};
    },
  });
  assert.deepEqual(result.attached, ["resource-2"]);
  assert.deepEqual(result.reused, ["resource-1"]);
  assert.deepEqual(result.errors.map(({path}) => path), [samePath, "box/b/fail.md"]);
  assert.match(result.errors[0].message, /different contents/);
  assert.match(result.errors[1].message, /Retry this file/);
  assert.equal(sameBytes.resourceId, "resource-1");
});

test("resumes a missing pair half without changing the already saved input", async () => {
  const resources = [{resource_id: "resource-1", sha256: "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    byte_count: 3, resource: {name: "input.json", source_path: "box/a/input.json", roles: ["historical_input"],
      pair: "box/a", transfer_allowed: false}}];
  const result = await uploads.stageUploads([upload("box/a/output.csv", "x\n1")], {
    resources,
    attach: async (_file, resource) => {
      assert.deepEqual(resource.roles, ["historical_output"]);
      assert.equal(resource.pair, "box/a");
      return {resource_id: "resource-2"};
    },
  });
  assert.deepEqual(result, {attached: ["resource-2"], reused: [], errors: []});
});

test("resumes a failed loose historical file against one matching saved half", async () => {
  const input = {resource_id: "resource-1", sha256: "old-digest", byte_count: 4,
    resource: {name: "trial-input.json", source_path: "", roles: ["historical_input"], pair: "trial"}};
  const file = new File(["value\n12\n"], "trial-output.csv");
  const result = await uploads.stageUploads([{file, path: ""}], {resources: [input], attach: async (_, metadata) => {
    assert.deepEqual(metadata.roles, ["historical_output"]);
    assert.equal(metadata.pair, "trial");
    return {resource_id: "resource-2"};
  }});
  assert.deepEqual(result, {attached: ["resource-2"], reused: [], errors: []});
});

test("keeps a newly uploaded output unclassified when the selected input conflicts with older bytes", async () => {
  const inputPath = "box/a/input.json";
  const resources = [{resource_id: "resource-1", sha256: "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    byte_count: 3, resource: {name: "input.json", source_path: inputPath, roles: ["historical_input"],
      pair: "box/a", transfer_allowed: false}}];
  const result = await uploads.stageUploads([upload(inputPath, "def"), upload("box/a/output.csv", "x\n1")], {
    resources,
    attach: async (_file, resource) => {
      assert.equal(resource.name, "output.csv");
      assert.deepEqual(resource.roles, []);
      assert.equal(resource.pair, "");
      return {resource_id: "resource-2"};
    },
  });
  assert.deepEqual(result.attached, ["resource-2"]);
  assert.deepEqual(result.reused, []);
  assert.equal(result.errors[0].path, inputPath);
  assert.match(result.errors[0].message, /different contents/);
});

test("keeps readable dropped files when one entry cannot be read", async () => {
  const broken = {name: "broken.md", isFile: true, file: (_resolve, reject) => reject(new Error("Unreadable"))};
  const folder = folderEntry("box", [broken, fileEntry("usable.md")]);
  const result = await droppedFiles({items: [
    {kind: "file", webkitGetAsEntry: () => folder, getAsFile: () => null},
  ]});
  assert.deepEqual(result.map(({path}) => path), ["box/broken.md", "box/usable.md"]);
  assert.match(result[0].error, /could not read/i);
  assert.equal(result[1].file.name, "usable.md");
});

test("labels a project context Markdown file on upload while keeping transfer off", async () => {
  const incoming = [upload("bundle/project_context.md"), upload("bundle/README.md")];
  const staged = [];
  const result = await uploads.stageUploads(incoming, {
    attach: async (_, resource) => {
      staged.push(resource);
      return {resource_id: resource.name};
    },
  });
  assert.deepEqual(result.errors, []);
  assert.deepEqual(staged.map(({roles, transfer_allowed}) => [roles, transfer_allowed]),
    [[["context"], false], [[], false]]);
});

test("recommends project context already staged without a role", () => {
  const record = (resource_id, source_path, roles = []) =>
    ({resource_id, resource: {name: source_path.split("/").at(-1), source_path, roles, transfer_allowed: false}});
  const resources = [
    record("context-old", "bundle/project_context.md"),
    record("context-explicit", "bundle/research-notes.pdf", ["context"]),
    record("just-markdown", "bundle/README.md"),
    record("isolated-context", "bundle/holdout/project_context.md"),
    record("different-role", "bundle/task_context.md", ["scientific_policy"]),
  ];
  assert.deepEqual(uploads.contextFilesForAssessment(resources).map(({resource_id}) => resource_id),
    ["context-old", "context-explicit"]);
});

test("pairs explicitly named JSON and Parquet table products", () => {
  for (const extension of ["json", "parquet"]) {
    const input = {file: {name: "input.json", size: 34}, path: "study/trial/input.json"};
    const output = {file: {name: `output.${extension}`, size: 48}, path: `study/trial/output.${extension}`};
    const {suggested} = uploads.suggestHistoricalPairs([input, output]);
    assert.deepEqual(suggested.get(input), {role: "input", pair: "study/trial"});
    assert.deepEqual(suggested.get(output), {role: "output", pair: "study/trial"});
  }
});
