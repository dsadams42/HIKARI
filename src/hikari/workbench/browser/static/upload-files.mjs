export function selectedFiles(files) {
  return Array.from(files, (file) => ({file, path: file.webkitRelativePath || ""}));
}

export const MAX_INTAKE_FILES = 480;
export const ISOLATED_ROLES = ["holdout_reference", "development_reference", "operational_config"];
export const intakeRole = (role) => ({input: "historical_input", output: "historical_output",
  downstream: "output_template"}[role] || role);
export const intakeUploadPath = ({file, path}) => path || file?.name || "Selected file";
export const hidesIntakeUpload = (item) => intakeUploadPath(item).split("/").some((part) =>
  part.startsWith(".") && part !== "." && part !== "..",
);

const directoryOf = (path) => path.slice(0, Math.max(0, path.lastIndexOf("/")));
const roleAliases = {input: "task|prompt|config", output: "results?"};
const uploadRole = (role) => ({historical_input: "input", historical_output: "output"}[role]);
export const isHistoricalOutput = (name) => /\.(csv|json|parquet)$/i.test(name);

function historicalStem(stem, marker) {
  const leading = stem.match(new RegExp(`^(?:${marker})[-_. ]+(.+)$`))?.[1];
  const trailing = stem.match(new RegExp(`^(.+?)[-_. ]+(?:${marker})$`))?.[1];
  return leading && trailing && leading !== trailing ? null : leading || trailing;
}

export function validateIntakeUpload({file, path = "", error}) {
  if (error) return error;
  if (!file) return "HIKARI could not read this file. Select it again to retry.";
  const name = file.name;
  const invalidCharacters = /[\\/\p{C}\p{Z}]/u;
  if (!name.trim() || Array.from(name).length > 180 || invalidCharacters.test(name.replaceAll(" ", ""))) {
    return "Rename the file to a simple name of up to 180 characters.";
  }
  if (path && (Array.from(path).length > 500 || path.split("/").at(-1) !== name ||
      path.split("/").some((part) => !part || [".", ".."].includes(part) ||
        invalidCharacters.test(part.replaceAll(" ", ""))))) {
    return "Choose a relative path of up to 500 characters ending with the file name.";
  }
  if (!file.size) return "The file is empty. Select a file with content.";
  if (file.size > 8 * 1024 * 1024) return "The file exceeds 8 MiB. Select a smaller file.";
  return "";
}

function boundedPairName(path) {
  if (Array.from(path).length <= 80) return path;
  const leaf = Array.from(path.split("/").at(-1)).slice(0, 71).join("");
  let hash = 2166136261;
  for (const char of path.toLowerCase()) hash = Math.imul(hash ^ char.codePointAt(0), 16777619);
  return `${leaf}-${(hash >>> 0).toString(16).padStart(8, "0")}`;
}

export function suggestHistoricalPairs(uploads) {
  const groups = new Map();
  const explicit = new Map();
  const ambiguous = new Set();
  for (const item of uploads) {
    if (hidesIntakeUpload(item) || validateIntakeUpload(item) ||
        !recommendedForAssessment({name: item.file.name, source_path: item.path})) continue;
    const assigned = item.pair?.trim().toLowerCase();
    if (assigned && ["input", "output"].includes(item.role)) {
      if (!explicit.has(assigned)) explicit.set(assigned, []);
      explicit.get(assigned).push(item);
    }
    const filename = item.file.name.toLowerCase();
    const extension = filename.match(/\.(json|csv|parquet)$/)?.[1];
    if (!extension) continue;
    const directory = directoryOf(item.path || "");
    const stem = filename.slice(0, -(extension.length + 1));
    const markedOutput = /^(?:output|results?)(?:[-_. ]|$)|[-_. ](?:output|results?)$/.test(stem);
    const role = extension === "json" && !markedOutput && item.role !== "output" ? "input" : "output";
    const marked = historicalStem(stem, role);
    const matched = marked === undefined ? historicalStem(stem, roleAliases[role]) : marked;
    if (matched === null) {
      if (!Object.hasOwn(item, "role")) ambiguous.add(item);
      continue;
    }
    const conventional = stem === role;
    const label = conventional ? null : (matched || stem);
    const pair = boundedPairName(conventional ? directory : [directory, label].filter(Boolean).join("/"));
    const key = JSON.stringify([directory, label]);
    if (!groups.has(key)) groups.set(key, {pair, directory, input: [], output: []});
    const named = Boolean(matched) || conventional || new RegExp(`^(?:${roleAliases[role]})$`).test(stem);
    groups.get(key)[role].push({item, named});
  }
  const proposed = new Map();
  for (const {pair, directory, input, output} of groups.values()) {
    const named = [...input, ...output].some((candidate) => candidate.named);
    if (!named && !(input.length && output.length)) continue;
    const agrees = (item, role) => !Object.hasOwn(item, "role") ||
      item.role === role && item.pair?.trim().toLowerCase() === pair.toLowerCase();
    if (pair && input.length === 1 && output.length === 1 &&
        input[0].named === output[0].named && (named || Boolean(directory)) &&
        agrees(input[0].item, "input") && agrees(output[0].item, "output")) {
      const {item: inputItem} = input[0];
      const {item: outputItem} = output[0];
      const key = pair.toLowerCase();
      const name = inputItem.pair || outputItem.pair || pair;
      if (!proposed.has(key)) proposed.set(key, []);
      proposed.get(key).push({name, input: inputItem, output: outputItem});
    } else {
      for (const {item} of [...input, ...output]) if (!Object.hasOwn(item, "role")) ambiguous.add(item);
    }
  }
  const suggested = new Map();
  for (const [key, candidates] of proposed) {
    const [{name: pair, input, output}] = candidates;
    const other = explicit.get(key)?.some((item) => item !== input && item !== output);
    if (candidates.length === 1 && !other) {
      if (!Object.hasOwn(input, "role")) suggested.set(input, {pair, role: "input"});
      if (!Object.hasOwn(output, "role")) suggested.set(output, {pair, role: "output"});
    } else {
      for (const {input, output} of candidates) {
        for (const item of [input, output]) if (!Object.hasOwn(item, "role")) ambiguous.add(item);
      }
    }
  }
  return {suggested, ambiguous};
}

function hasContextFilename(resource) {
  return /^(?:(?:project|research|scientific|task)[ _-]+)?context\.(?:md|txt)$/i.test(resource.name)
    && recommendedForAssessment(resource);
}

export function suggestedUploadSelection(item, historical) {
  if (historical.has(item)) return historical.get(item);
  if (item.file && !Object.hasOwn(item, "role") && hasContextFilename({name: item.file.name, source_path: item.path})) {
    return {role: "context"};
  }
  return item;
}

export function contextFilesForAssessment(resources) {
  return resources.filter(({resource}) =>
    recommendedForAssessment(resource) && !resource.roles.some((role) => ISOLATED_ROLES.includes(role)) &&
    (resource.roles.includes("context") || !resource.roles.length && hasContextFilename(resource)));
}

async function digestFile(file) {
  const bytes = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return Array.from(new Uint8Array(bytes), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

const storedUpload = ({resource, byte_count}) => ({file: {name: resource.name, size: byte_count},
  path: resource.source_path, role: resource.roles.map(uploadRole).find(Boolean) || "", pair: resource.pair});

export function historicalExamplesForAssessment(resources) {
  const ambiguousPairs = new Set(resources.filter(({resource}) => resource.roles.includes("historical_input") &&
    resource.roles.includes("historical_output") && resource.pair)
    .map(({resource}) => resource.pair.trim().toLowerCase()));
  const candidates = resources.filter(({resource}) => recommendedForAssessment(resource) &&
    !resource.roles.some((role) => ISOLATED_ROLES.includes(role))).map((record) => {
    const upload = {...storedUpload(record), id: record.resource_id};
    if (!record.resource.roles.length && /^(input\.json|output\.(csv|json|parquet))$/i.test(record.resource.name)) delete upload.role;
    return upload;
  });
  const {suggested} = suggestHistoricalPairs(candidates);
  const groups = new Map();
  for (const candidate of candidates) {
    const inferred = suggested.get(candidate);
    const {pair, role} = inferred || candidate;
    if (!pair || !((role === "input" && /\.json$/i.test(candidate.file.name)) ||
        (role === "output" && isHistoricalOutput(candidate.file.name)))) continue;
    const key = pair.toLowerCase();
    if (ambiguousPairs.has(key)) continue;
    if (!groups.has(key)) groups.set(key, {name: pair, input: [], output: [], needsPair: false});
    const group = groups.get(key);
    group[role].push(candidate.id);
    group.needsPair ||= Boolean(inferred);
  }
  return [...groups.values()].filter(({input, output}) => input.length === 1 && output.length === 1 &&
    input[0] !== output[0]).map(({name, input, output, needsPair}) =>
    ({name, inputId: input[0], outputId: output[0], needsPair}));
}

async function stagingSuggestions(uploads, records, knownDigests, classify) {
  if (!records.length) return suggestHistoricalPairs(uploads).suggested;
  const candidates = [];
  const identity = (name, path) => path ? `path:${path}` : `file:${name}`;
  const selected = new Set(uploads.map(({file, path}) => identity(file?.name, path)));
  const saved = new Map();
  for (const record of records) {
    const key = identity(record.resource.name, record.resource.source_path);
    saved.set(key, [...(saved.get(key) || []), record]);
  }
  for (const item of uploads) {
    const matches = saved.get(identity(item.file?.name, item.path)) || [];
    if (!matches.length) {
      candidates.push(item);
    } else if (matches.length === 1 && !hidesIntakeUpload(item) && !validateIntakeUpload(item)) {
      try {
        const [prior] = matches;
        const digest = await digestFile(item.file);
        knownDigests.set(item, digest);
        if (digest === prior.sha256) candidates.push(classify && Object.hasOwn(item, "role") ? item : storedUpload(prior));
      } catch {
        // The attachment pass reports the read failure and continues with the next file.
      }
    }
  }
  for (const [key, matches] of saved) {
    if (selected.has(key) || matches.length !== 1) continue;
    const candidate = storedUpload(matches[0]);
    if (candidate.role) candidates.push(candidate);
  }
  return suggestHistoricalPairs(candidates).suggested;
}

export async function stageUploads(uploads, {resources = [], attach, classify, onProgress}) {
  const attached = [];
  const reused = new Set();
  const errors = [];
  const records = resources.map((record) => ({...record}));
  const knownDigests = new Map();
  const suggested = await stagingSuggestions(uploads, records, knownDigests, classify);
  for (const [index, item] of uploads.entries()) {
    onProgress?.(index, uploads.length);
    if (hidesIntakeUpload(item)) continue;
    const path = intakeUploadPath(item);
    try {
      const problem = validateIntakeUpload(item);
      if (problem) throw new Error(problem);
      const selection = suggestedUploadSelection(item, suggested);
      const roles = selection.role ? [intakeRole(selection.role)] : [];
      const pair = roles.some((role) => ["historical_input", "historical_output"].includes(role)) ?
        selection.pair?.trim() || "" : "";
      if (roles.some((role) => ["historical_input", "historical_output"].includes(role)) && !pair) {
        throw new Error("Enter the same pair name on the historical input and output.");
      }
      const {file} = item;
      const source_path = item.path || "";
      const sha256 = knownDigests.get(item) || await digestFile(file);
      const matches = (record) => record.sha256 === sha256 && record.resource.name === file.name &&
        record.resource.source_path === source_path;
      const receipt = records.find((record) => record.resource_id === item.resourceId && matches(record)) ||
        records.find(matches);
      if (receipt) {
        const prior = receipt.resource;
        if (classify && Object.hasOwn(item, "role") &&
            (prior.pair !== pair || JSON.stringify(prior.roles) !== JSON.stringify(roles))) {
          if ([...prior.roles, ...roles].some((role) => ISOLATED_ROLES.includes(role))) {
            throw new Error("The saved file has a different access partition. Keep its current role or select a separate file.");
          }
          const metadata = {...prior, roles, pair};
          await classify(receipt.resource_id, metadata);
          receipt.resource = metadata;
        }
        item.resourceId = receipt.resource_id;
        if (!attached.includes(receipt.resource_id)) reused.add(receipt.resource_id);
        continue;
      }
      if (source_path && records.some(({resource}) => resource.source_path === source_path)) {
        throw new Error("This path is already saved with different contents. Use Replace this file or rename this version to keep both.");
      }
      if (records.length >= MAX_INTAKE_FILES) throw new Error(`The draft already contains ${MAX_INTAKE_FILES} files.`);
      const resource = {name: file.name, source_path, roles, pair, transfer_allowed: false};
      const {resource_id} = await attach(file, resource);
      if (!resource_id) throw new Error("HIKARI did not receive the attachment receipt. Reselect the file to check whether it was saved.");
      item.resourceId = resource_id;
      records.push({resource_id, resource, sha256});
      attached.push(resource_id);
    } catch (error) {
      errors.push({path, message: error.message || "This file could not be saved. Reselect it to retry."});
    }
  }
  onProgress?.(uploads.length, uploads.length);
  return {attached, reused: [...reused], errors};
}

export function intakeFolderGroups(records) {
  const groups = new Map([["", records]]);
  for (const record of records) {
    const directories = record.resource.source_path.split("/").slice(0, -1);
    let folder = "";
    for (const directory of directories) {
      folder = folder ? `${folder}/${directory}` : directory;
      if (!groups.has(folder)) groups.set(folder, []);
      groups.get(folder).push(record);
    }
  }
  return groups;
}

export function recommendedForAssessment({name, source_path}) {
  const parts = (source_path || name).toLowerCase().split("/");
  if (parts.some((part) => /(?:^|[._ -])(?:holdouts?|withheld|credentials?|secrets?|operational[ _-]config|development[ _-]reference)(?:$|[._ -])/.test(part))) {
    return false;
  }
  return /\.(csv|geojson|html?|json|md|parquet|pdf|tsv|txt|xlsx)$/i.test(name);
}

function readFile(entry, path) {
  return new Promise((resolve, reject) => entry.file((file) => resolve({file, path}), reject))
    .catch(() => ({path: path || entry.name, error: "HIKARI could not read this file. Select it again to retry."}));
}

async function readDirectory(directory, path = directory.name) {
  const files = [];
  try {
    const reader = directory.createReader();
    const readBatch = () => new Promise((resolve, reject) => reader.readEntries(resolve, reject));
    for (let entries = await readBatch(); entries.length; entries = await readBatch()) {
      for (const entry of entries) {
        if (entry.name.startsWith(".")) continue;
        const child = `${path}/${entry.name}`;
        if (entry.isDirectory) files.push(...await readDirectory(entry, child));
        else if (entry.isFile) files.push(await readFile(entry, child));
      }
    }
  } catch {
    files.push({path, error: "HIKARI could not read the entire folder. Select it again to find remaining files."});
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
