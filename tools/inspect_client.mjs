import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
const require = createRequire(new URL("../admin/package.json", import.meta.url));
const { parse } = require("acorn");
const client = process.argv[2];
const output = process.argv[3];
if (!client || !output) throw new Error("Usage: node tools/inspect_client.mjs <client directory> <output.json>");
const methods = Object.assign(Object.create(null), { checkGate: "feature_gates", getFeatureGate: "feature_gates", getDynamicConfig: "dynamic_configs", getExperiment: "dynamic_configs", getLayer: "layer_configs" });
const modules = new Map();
const errors = [];
let fileCount = 0;
function children(node) {
  return Object.entries(node).flatMap(([key, value]) => ["start", "end", "loc"].includes(key) ? [] : Array.isArray(value) ? value.filter(item => item?.type) : value?.type ? [value] : []);
}
function walk(node, visit) { if (!node?.type || visit(node) === false) return; for (const child of children(node)) walk(child, visit); }
function key(node) { return node?.name ?? node?.value; }
function member(node) { return node?.type === "MemberExpression" && (!node.computed || node.property.type === "Literal") ? key(node.property) : null; }
function unwrap(node) {
  if (node?.type === "ChainExpression") return unwrap(node.expression);
  if (node?.type === "SequenceExpression") return unwrap(node.expressions.at(-1));
  return node;
}
function *archiveFiles(filename) {
  const fd = fs.openSync(filename, "r");
  try {
    const header = Buffer.alloc(16); fs.readSync(fd, header, 0, 16, 0);
    const size = header.readUInt32LE(12); if (size > 64 * 1024 * 1024) throw new Error("ASAR header exceeds size limit");
    const raw = Buffer.alloc(size); fs.readSync(fd, raw, 0, size, 16);
    const tree = JSON.parse(raw.toString("utf8")); const start = 8 + header.readUInt32LE(4);
    function *entries(node, prefix = "") {
      for (const [name, item] of Object.entries(node.files ?? {})) {
        const current = prefix + name;
        if (item.files) yield *entries(item, current + "/");
        else if (/\.(m?js)$/.test(current) && !item.unpacked && item.offset != null) {
          const data = Buffer.alloc(item.size); fs.readSync(fd, data, 0, item.size, start + Number(item.offset));
          yield [current, data.toString("utf8")];
        }
      }
    }
    yield *entries(tree);
  } finally { fs.closeSync(fd); }
}
function bindings(node) {
  const result = new Map();
  function visit(current, root = false, nested = false, parent = null) {
    if (!current?.type) return;
    if (!root && /Function/.test(current.type)) { if (!nested && current.type === "FunctionDeclaration") result.set(current.id.name, current); return; }
    if (!root && (current.type === "BlockStatement" || /^(For|Switch|Catch)/.test(current.type))) nested = true;
    if (current.type === "VariableDeclarator" && current.id.type === "Identifier" && (!nested || parent?.kind === "var")) result.set(current.id.name, current.init);
    for (const child of children(current)) visit(child, false, nested, current);
  }
  visit(node, true); return result;
}
function binding(env, m, name) { return env.has(name) ? env.get(name) : m.bindings.get(name); }
for (const archive of ["app.asar", "webview.asar"]) {
  const filename = path.join(client, "resources", archive);
  if (!fs.existsSync(filename)) continue;
  for (const [file, text] of archiveFiles(filename)) {
    fileCount++;
    if (!/checkGate|getFeatureGate|getDynamicConfig|getExperiment|getLayer|gateName|featureKey/.test(text) && !/["']\d{5,10}["']/.test(text)) continue;
    if (fileCount % 1000 === 0) console.log(JSON.stringify({phase: "scan", files: fileCount, modules: modules.size}));
    let ast;
    try { ast = parse(text, { ecmaVersion: "latest", sourceType: "module", allowReturnOutsideFunction: true }); }
    catch (error) { errors.push({ file: `${archive}/${file}`, error: error.message }); continue; }
    walk(ast, node => {
      if (node.type !== "Property" || !/Function/.test(node.value?.type) || node.value.params.length < 2) return;
      const id = String(key(node.key)); const namespace = archive;
      if (!id) return;
      const fn = node.value;
      if (fn.params.some(parameter => parameter.type !== "Identifier")) return;
      const body = text.slice(fn.start, fn.end);
      const first = fn.params[0]?.name, second = fn.params[1]?.name, loader = fn.params[2]?.name;
      if (!(loader && body.includes(`${loader}.d(${second}`)) && !body.includes(`${first}.exports`) &&
          !new RegExp(`\\b${second}\\.[A-Za-z_$][\\w$]*=`).test(body)) return;
      if (modules.has(`${namespace}:${id}`)) return false;
      if (!/checkGate|getFeatureGate|getDynamicConfig|getExperiment|getLayer|gateName|featureKey/.test(body) &&
          !(body.length < 30000 && /["']\d{5,10}["']/.test(body)) &&
          !(body.length < 4000 && loader && body.includes(`${loader}.d(${second}`)) && id !== "Y0tG") return false;
      const m = { id, namespace, fn, text: body, offset: fn.start, file: `${archive}/${file}`, bindings: bindings(fn.body), imports: new Map(), exports: new Map() };
      for (const [name, value] of m.bindings) {
        const call = unwrap(value);
        if (call?.type === "CallExpression" && call.callee.type === "Identifier" && call.callee.name === loader && call.arguments[0]?.type === "Literal") m.imports.set(name, String(call.arguments[0].value));
      }
      walk(fn.body, current => {
        if (current.type !== "CallExpression" || member(current.callee) !== "d" || current.callee.object?.name !== loader) return;
        for (const object of current.arguments.slice(1)) {
          if (object.type !== "ObjectExpression") continue;
          for (const property of object.properties) {
            if (property.type !== "Property") continue;
            let value = property.value;
            if (value.type === "ArrowFunctionExpression" && value.body.type !== "BlockStatement") value = value.body;
            m.exports.set(String(key(property.key)), value);
          }
        }
      });
      modules.set(`${namespace}:${id}`, m);
      return false;
    });
  }
}
console.log(JSON.stringify({phase: "resolve", files: fileCount, modules: modules.size}));
function exported(m, name, symbol) { return modules.get(`${m.namespace}:${m.imports.get(name)}`)?.exports.get(String(symbol)); }
function resolve(node, env, m, seen = new Set()) {
  node = unwrap(node); if (!node || seen.has(node)) return undefined; seen = new Set(seen).add(node);
  if (node.type === "Literal") return node.value;
  if (node.type === "Identifier") return resolve(binding(env, m, node.name), env, m, seen);
  if (node.type === "UnaryExpression") { const value = resolve(node.argument, env, m, seen); if (node.operator === "!" && value !== undefined) return !value; if (node.operator === "-" && typeof value === "number") return -value; }
  if (node.type === "ObjectExpression") {
    const result = {}; for (const property of node.properties) {
      if (property.type !== "Property" || property.computed && property.key.type !== "Literal") continue;
      const value = resolve(property.value, env, m, seen); if (value !== undefined) result[String(key(property.key))] = value;
    } return result;
  }
  if (node.type === "ArrayExpression") return node.elements.map(value => resolve(value, env, m, seen));
  if (node.type === "MemberExpression") {
    if (node.object.type === "Identifier" && m.imports.has(node.object.name) && binding(env, m, node.object.name) === m.bindings.get(node.object.name)) {
      const owner = modules.get(`${m.namespace}:${m.imports.get(node.object.name)}`);
      return owner ? resolve(owner.exports.get(String(key(node.property))), owner.bindings, owner, seen) : undefined;
    }
    const property = member(node);
    return property == null ? undefined : resolve(node.object, env, m, seen)?.[property];
  }
  return undefined;
}
const roleCache = new WeakMap();
const wrapperRoles = { hZax: { K: "feature_gates", Z: "feature_gates", X: "layer_configs", O: "layer_configs", F: "dynamic_configs", h: "dynamic_configs" },
                       OMIV: { i: "feature_gates", Y: "feature_gates", J: "feature_gates", F: "feature_gates" } };
function role(node, env, m, seen = new Set()) {
  node = unwrap(node); if (!node || seen.has(node)) return null; seen = new Set(seen).add(node);
  if (node.type === "Identifier") return role(binding(env, m, node.name), env, m, seen);
  if (node.type === "MemberExpression" && node.object.type === "Identifier" && m.imports.has(node.object.name) && binding(env, m, node.object.name) === m.bindings.get(node.object.name)) {
    const owner = modules.get(`${m.namespace}:${m.imports.get(node.object.name)}`);
    const known = wrapperRoles[m.imports.get(node.object.name)]?.[String(key(node.property))];
    if (known) return known;
    return owner ? role(owner.exports.get(String(key(node.property))), owner.bindings, owner, seen) : null;
  }
  if (roleCache.has(node)) return roleCache.get(node);
  roleCache.set(node, null);
  const found = new Set();
  walk(node, current => {
    if (current.type === "CallExpression" && methods[member(unwrap(current.callee))] &&
        current.arguments[0] && current.arguments[0].type !== "Literal") found.add(methods[member(unwrap(current.callee))]);
  });
  let result = found.size === 1 ? [...found][0] : null;
  if (!result && node.type === "CallExpression" && node.callee.type === "Identifier") result = role(node.callee, env, m, seen);
  roleCache.set(node, result);
  return result;
}
function ruleFor(node, env, m, seen = new Set()) {
  node = unwrap(node); if (!node || seen.has(node)) return null; seen = new Set(seen).add(node);
  if (node.type === "Identifier") return ruleFor(binding(env, m, node.name), env, m, seen);
  if (node.type === "MemberExpression" && member(node) === "value") return ruleFor(node.object, env, m, seen);
  if (node.type !== "CallExpression") return null;
  const callee = unwrap(node.callee); const direct = methods[member(callee)];
  if (direct) {
    const name = resolve(node.arguments[0], env, m);
    return typeof name === "string" ? { section: direct, id: name, method: member(callee) } : null;
  }
  if (member(callee) === "get" && node.arguments.length >= 2) {
    const wrapper = role(node.arguments[0], env, m);
    const name = resolve(node.arguments[1], env, m);
    if (wrapper && typeof name === "string" && /^\d{5,10}$/.test(name)) return { section: wrapper, id: name, method: "signal" };
  }
  const wrapper = role(callee, env, m);
  if (!wrapper) return null;
  for (const argument of node.arguments) {
    const name = resolve(argument, env, m);
    if (typeof name === "string" && /^\d{5,10}$/.test(name)) return { section: wrapper, id: name, method: "wrapper" };
  }
  return null;
}
const calls = []; const associations = []; const mappings = []; const parameterReads = [];
function source(m, node) {
  const offset = node.start - m.offset;
  return { file: m.file, module: m.id, offset: node.start, offsetUnit: "utf16", snippet: m.text.slice(Math.max(0, offset - 160), Math.min(m.text.length, node.end - m.offset + 240)) };
}
for (const m of modules.values()) {
  function inspect(node, env = m.bindings) {
    let current = env;
    if (/Function/.test(node.type)) {
      current = new Map([...env, ...bindings(node.body)]);
      for (const parameter of node.params ?? []) if (parameter.type === "Identifier") current.set(parameter.name, undefined);
    } else if (node.type === "BlockStatement" || /^(For|Switch|Catch)/.test(node.type)) {
      current = new Map([...env, ...bindings(node)]);
      if (node.type === "CatchClause" && node.param?.type === "Identifier") current.set(node.param.name, undefined);
    }
    if (node.type === "CallExpression") {
      const found = ruleFor(node, current, m);
      if (found) calls.push({ ...found, ...source(m, node) });
      if (member(unwrap(node.callee)) === "get") {
        const rule = ruleFor(unwrap(node.callee).object, current, m);
        const parameter = resolve(node.arguments[0], current, m);
        if (rule && typeof parameter === "string") parameterReads.push({ ...rule, path: [parameter], default: resolve(node.arguments[1], current, m), ...source(m, node) });
      }
    }
    if (node.type === "MemberExpression") {
      const rule = ruleFor(node.object, current, m);
      const property = member(node);
      if (rule && property != null && !["value", "get", "__evaluation", "__value"].includes(String(property))) {
        parameterReads.push({ ...rule, path: [String(property)], ...source(m, node) });
      }
    }
    if (node.type === "Property" && !node.computed) {
      const name = String(key(node.key)); const value = resolve(node.value, current, m);
      if (typeof value === "string" && /^\d{5,10}$/.test(value) && !/^\d+$/.test(name)) associations.push({ id: value, feature: name, ...source(m, node) });
      const found = ruleFor(node.value, current, m);
      if (found && !/^\d+$/.test(name)) mappings.push({ ...found, feature: name, ...source(m, node) });
      if (node.value?.type === "ObjectExpression") {
        const object = resolve(node.value, current, m);
        if (object?.gateName && object?.featureKey) mappings.push({ section: "feature_gates", id: object.gateName, feature: object.featureKey, ...source(m, node) });
      }
    }
    if (node.type === "ObjectExpression") {
      const object = resolve(node, current, m);
      if (object?.gateName && object?.featureKey) mappings.push({ section: "feature_gates", id: object.gateName, feature: object.featureKey, ...source(m, node) });
    }
    for (const child of children(node)) inspect(child, current);
  }
  inspect(m.fn.body);
}
function unique(rows, identity) {
  const seen = new Set(); return rows.filter(row => { const key = identity(row); if (seen.has(key)) return false; seen.add(key); return true; });
}
const result = { filesScanned: fileCount, modules: modules.size, parseErrors: errors,
  calls: unique(calls, row => `${row.section}:${row.id}:${row.file}:${row.offset}`),
  associations: unique(associations, row => `${row.id}:${row.feature}:${row.module}`),
  mappings: unique(mappings, row => `${row.section}:${row.id}:${row.feature}:${row.module}`),
  parameterReads: unique(parameterReads, row => `${row.section}:${row.id}:${row.path.join('.')}:${row.module}:${JSON.stringify(row.default)}`) };
fs.writeFileSync(output, JSON.stringify(result, null, 2));
console.log(JSON.stringify({ filesScanned: fileCount, modules: modules.size, parseErrors: errors.length, calls: result.calls.length, associations: result.associations.length, mappings: result.mappings.length, parameterReads: result.parameterReads.length }));
