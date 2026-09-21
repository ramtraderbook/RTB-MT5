import { existsSync, lstatSync, readFileSync, readlinkSync, readdirSync, realpathSync } from "node:fs";
import { basename, join, relative, resolve, sep } from "node:path";
import { createHash } from "node:crypto";

const PROGRAM_DIRECTORIES = ["backend/src", "backend/tests", "backend/mql5", "frontend", "scripts", "openspec", ".pi/extensions"];
const ROOT_FILES = new Set(["pyproject.toml", "uv.lock", ".python-version", ".gitignore", "CLAUDE.md", "AGENTS.md"]);
const READ_ONLY_TOOLS = new Set(["read", "grep", "find", "ls"]);
const SHELL_TOOLS = new Set(["bash", "powershell"]);
const MAINTENANCE_TOOL = "rtb_request_scoped_maintenance";
const PROFILE_PREPARATION_TOOL = "rtb_prepare_professional_profile";
const VERIFICATION_TOOL = "rtb_run_scoped_verification";
const OUTPUT_LIMIT = 20_000;
const VERIFICATION_RECIPES = Object.freeze({
  "boundary-tests": {
    executable: "python",
    args: ["-m", "pytest", "-q", "backend/tests/test_research_session_boundary.py"],
    scopes: ["scripts/research_boundary.mjs", "backend/tests/test_research_session_boundary.py"],
  },
  "boundary-ruff": {
    executable: "python",
    args: ["-m", "ruff", "check", "backend/tests/test_research_session_boundary.py"],
    scopes: ["backend/tests/test_research_session_boundary.py"],
  },
  "boundary-node-check": {
    executable: "node",
    args: ["--check", "scripts/research_boundary.mjs"],
    scopes: ["scripts/research_boundary.mjs"],
  },
});

function normal(path) { return resolve(path); }
function inside(path, root) {
  const value = relative(normal(root), normal(path));
  return value === "" || (!value.startsWith(`..${sep}`) && value !== "..");
}
function pathExists(path) { try { lstatSync(path); return true; } catch { return false; } }
function realpath(path) { return (realpathSync.native ?? realpathSync)(path); }

/** Resolve the nearest existing ancestor, retaining a missing suffix safely. */
export function canonicalTarget(path, root) {
  const candidate = normal(path);
  const suffix = [];
  let ancestor = candidate;
  while (!pathExists(ancestor)) {
    const parent = resolve(ancestor, "..");
    if (parent === ancestor) throw new Error(`unresolvable path: ${path}`);
    suffix.unshift(basename(ancestor));
    ancestor = parent;
  }
  try { return normal(join(realpath(ancestor), ...suffix)); }
  catch (error) { throw new Error(`unresolvable path: ${path}: ${error.message}`); }
}
function mutableConfig(path, root) {
  const config = join(root, "config");
  if (path === join(config, "active-research.json")) return true;
  return normal(path) === join(config, basename(path)) && /^strategy-[a-z0-9-]+\.json$/i.test(basename(path));
}
function walk(directory, result) {
  if (!pathExists(directory)) return;
  const node = lstatSync(directory);
  if (node.isSymbolicLink()) { result.add(normal(directory)); return; }
  if (!node.isDirectory()) { result.add(normal(directory)); return; }
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    const path = join(directory, entry.name);
    if (entry.isSymbolicLink()) result.add(normal(path));
    else if (entry.isDirectory()) walk(path, result);
    else if (entry.isFile()) result.add(normal(path));
  }
}
function digest(path) {
  try {
    const node = lstatSync(path);
    if (node.isSymbolicLink()) return `link:${readlinkSync(path)}`;
    return createHash("sha256").update(readFileSync(path)).digest("hex");
  } catch { return "<missing>"; }
}
export function protectedPaths(root) {
  const paths = new Set();
  for (const directory of PROGRAM_DIRECTORIES) walk(join(root, directory), paths);
  for (const file of ROOT_FILES) { const path = join(root, file); if (pathExists(path)) paths.add(normal(path)); }
  const config = new Set();
  walk(join(root, "config"), config);
  for (const path of config) if (lstatSync(path).isSymbolicLink() || !mutableConfig(path, root)) paths.add(path);
  return paths;
}
export function protectedBaseline(root) { return new Map([...protectedPaths(root)].map(path => [path, digest(path)])); }
export function drift(baseline, root, ignore = () => false) {
  const paths = new Set([...baseline.keys(), ...protectedPaths(root)]);
  return [...paths].filter(path => !ignore(path) && baseline.get(path) !== digest(path));
}
function pathFrom(input) { return input?.path ?? input?.filePath ?? input?.file_path; }
function researchWriteAllowed(path, root) { return !!path && mutableConfig(canonicalTarget(path, root), root); }
function maintenanceWriteAllowed(path, root, scopes) {
  return !!path && scopes.some(scope => inside(canonicalTarget(path, root), scope));
}
function bounded(value) {
  const text = String(value ?? "");
  return text.length <= OUTPUT_LIMIT ? text : `[truncated to last ${OUTPUT_LIMIT} characters]\n${text.slice(-OUTPUT_LIMIT)}`;
}
function pythonExecutable(root) {
  const candidates = [join(root, ".venv", "Scripts", "python.exe"), join(root, ".venv", "bin", "python")];
  const executable = candidates.find(pathExists);
  if (!executable) throw new Error("the project Python environment is unavailable");
  return executable;
}
function repositoryInput(root, value, label) {
  if (typeof value !== "string" || !value.trim() || value.includes("\\") || /^(?:[A-Za-z]:|\/)/.test(value)) throw new Error(`${label} must be a repository-relative path using forward slashes`);
  const parts = value.split("/");
  if (parts.some(part => !part || part === "." || part === ".." || part === ".git")) throw new Error(`${label} contains a forbidden segment`);
  const target = canonicalTarget(join(root, value), root);
  if (!inside(target, root) || target === root) throw new Error(`${label} escapes repository`);
  return target;
}
function existingFile(root, value, label) {
  const target = repositoryInput(root, value, label);
  if (!pathExists(target) || !lstatSync(target).isFile()) throw new Error(`${label} must name an existing file`);
  return target;
}
function profilePreparationInputs(root, params) {
  if (!/^[a-z0-9][a-z0-9_-]{0,63}$/i.test(params.terminal_id ?? "")) throw new Error("terminal_id has an invalid shape");
  const declarations = existingFile(root, params.declarations, "declarations");
  const profileRequest = existingFile(root, params.profile_request, "profile_request");
  if (!mutableConfig(declarations, root) || !mutableConfig(profileRequest, root)) throw new Error("profile declarations must use top-level config/strategy-*.json files");
  const pipeline = existingFile(root, params.pipeline, "pipeline");
  if (normal(pipeline) !== join(root, "config", basename(pipeline)) || !/^pipeline-[a-z0-9-]+\.(?:json|ya?ml)$/i.test(basename(pipeline))) throw new Error("pipeline must name an existing top-level config/pipeline-* declaration");
  const registry = existingFile(root, "config/terminals.yaml", "registry");
  const database = repositoryInput(root, params.database, "database");
  if (!inside(database, join(root, "backend", "var")) || !database.toLowerCase().endsWith(".db")) throw new Error("database must be a .db path under backend/var");
  return { declarations, profileRequest, pipeline, registry, database };
}
function parseRequest(environment = process.env) {
  try {
    const value = JSON.parse(environment.RTB_MAINTENANCE_REQUEST ?? "");
    if (typeof value.task !== "string" || !value.task.trim() || !Array.isArray(value.scopes)) return null;
    return value;
  } catch { return null; }
}
export function normalizeScopes(root, scopes) {
  if (!Array.isArray(scopes) || scopes.length < 1 || scopes.length > 8) throw new Error("provide 1-8 repository-relative scopes");
  const seen = new Set();
  return scopes.map(scope => {
    if (typeof scope !== "string" || !scope.trim() || scope === "." || scope === "/" || scope.includes("\\") || /^(?:[A-Za-z]:|\/)/.test(scope)) throw new Error("scope must be repository-relative and non-root");
    const parts = scope.split("/");
    if (parts.some(part => !part || part === "." || part === ".." || part === ".git")) throw new Error("scope contains a forbidden segment");
    const target = canonicalTarget(join(root, scope), root);
    if (!inside(target, root) || target === root) throw new Error("scope escapes repository");
    const normalized = relative(root, target).split(sep).join("/");
    if (normalized === ".git" || normalized.startsWith(".git/")) throw new Error(".git is not a writable scope");
    if (seen.has(normalized)) throw new Error("scopes must be distinct");
    seen.add(normalized);
    return { scope: normalized, target };
  });
}
export function createBoundary(root = process.cwd(), environment = process.env) {
  const canonicalRoot = canonicalTarget(root, root);
  const explicitMaintenance = environment.RTB_SESSION_BOUNDARY === "maintenance";
  const explicitResearch = environment.RTB_SESSION_BOUNDARY === "research";
  const request = explicitMaintenance ? parseRequest(environment) : null;
  const scopes = request ? normalizeScopes(canonicalRoot, request.scopes).map(item => item.target) : [];
  return { root: canonicalRoot, baseline: protectedBaseline(canonicalRoot), explicitMaintenance, explicitResearch, request, scopes, approved: false, refused: new Set() };
}
function toolResult(value) { return { content: [{ type: "text", text: JSON.stringify(value) }], details: value }; }

export default function researchBoundary(pi, Type = { Object: properties => ({ type: "object", properties }), String: options => ({ type: "string", ...options }), Array: (items, options) => ({ type: "array", items, ...options }) }) {
  let state;
  const setStatus = (ctx, value) => ctx.ui?.setStatus?.("rtb-boundary", `RTB: ${value}`);
  const blessApprovedProtectedPaths = () => {
    if (!state?.approved || state.explicitMaintenance) return;
    const paths = new Set([...state.baseline.keys(), ...protectedPaths(state.root)]);
    for (const path of paths) if (state.scopes.some(scope => inside(path, scope))) state.baseline.set(path, digest(path));
  };
  const release = (ctx, reason = "research") => {
    if (!state) return;
    blessApprovedProtectedPaths();
    state.approved = false;
    state.scopes = [];
    setStatus(ctx, reason);
  };
  const denyExplicitMaintenance = (ctx, reason) => { pi.setActiveTools([]); ctx.ui?.notify?.(reason, "error"); ctx.shutdown(); };
  const ignoredDrift = path => state?.approved && maintenanceWriteAllowed(path, state.root, state.scopes);
  const ensureNoDrift = () => {
    const changed = drift(state.baseline, state.root, ignoredDrift);
    return changed.length ? `protected drift detected; action interrupted: ${changed.join(", ")}` : null;
  };
  const requestMaintenance = async (params, ctx) => {
    if (!state) return toolResult({ ok: false, status: "research", reason: "boundary is not initialized" });
    if (state.explicitMaintenance) return toolResult({ ok: false, status: "conflict", reason: "explicit maintenance launcher already controls this session" });
    if (state.explicitResearch) return toolResult({ ok: false, status: "conflict", reason: "explicit research launcher cannot grant in-session maintenance" });
    if (state.approved) return toolResult({ ok: false, status: "already-granted", reason: "approved scopes cannot be widened during this agent run" });
    let normalized;
    try { normalized = normalizeScopes(state.root, params.scopes); }
    catch (error) { return toolResult({ ok: false, status: "invalid", reason: error.message }); }
    const task = params.task.trim();
    if (!task) return toolResult({ ok: false, status: "invalid", reason: "task is required" });
    const key = JSON.stringify([task, normalized.map(item => item.scope)]);
    if (state.refused.has(key)) return toolResult({ ok: false, status: "refused", reason: "this proposal was already refused in this agent run" });
    if (!ctx.hasUI) { state.refused.add(key); return toolResult({ ok: false, status: "refused", reason: "interactive approval is required" }); }
    const approved = await ctx.ui.confirm("Approve scoped maintenance?", `Task: ${task}\nWritable scopes: ${normalized.map(item => item.scope).join(", ")}\nBuilt-in bash, powershell, and ! commands remain blocked.`);
    if (!approved) { state.refused.add(key); return toolResult({ ok: false, status: "refused", reason: "maintenance declined; research protections remain active" }); }
    state.approved = true;
    state.scopes = normalized.map(item => item.target);
    setStatus(ctx, "maintenance");
    return toolResult({ ok: true, status: "granted", scopes: normalized.map(item => item.scope) });
  };
  const executeProcess = async (executable, args, signal) => {
    const result = await pi.exec(executable, args, { cwd: state.root, signal });
    return { ok: result.code === 0 && !result.killed, code: result.code, killed: !!result.killed, stdout: bounded(result.stdout), stderr: bounded(result.stderr) };
  };
  pi.registerTool({
    name: PROFILE_PREPARATION_TOOL,
    label: "Prepare professional profile",
    description: "Prepare one professional execution profile through the existing rtb.doctor profile-only authority. Inputs are confined to checked repository declarations and an isolated database under backend/var. This creates no campaign and never changes the active research binding. It may launch the owned MT5 profile-capture boundary, so explicit interactive confirmation is required.",
    parameters: Type.Object({
      terminal_id: Type.String({ minLength: 1 }),
      declarations: Type.String({ minLength: 1 }),
      profile_request: Type.String({ minLength: 1 }),
      database: Type.String({ minLength: 1 }),
      pipeline: Type.String({ minLength: 1 }),
    }),
    executionMode: "sequential",
    async execute(_id, params, signal, _update, ctx) {
      if (!state) return toolResult({ ok: false, status: "research", reason: "boundary is not initialized" });
      const changed = ensureNoDrift();
      if (changed) return toolResult({ ok: false, status: "drift", reason: changed });
      let inputs;
      try { inputs = profilePreparationInputs(state.root, params); }
      catch (error) { return toolResult({ ok: false, status: "invalid", reason: error.message }); }
      if (!ctx.hasUI) return toolResult({ ok: false, status: "confirmation-required", reason: "interactive profile preparation confirmation is required" });
      const approved = await ctx.ui.confirm("Prepare professional profile?", `Terminal: ${params.terminal_id}\nDatabase: ${relative(state.root, inputs.database)}\nThis runs the existing profile-only Doctor authority, may launch owned MT5 capture, creates no campaign, and does not change config/active-research.json.`);
      if (!approved) return toolResult({ ok: false, status: "refused", reason: "profile preparation declined" });
      const result = await executeProcess(pythonExecutable(state.root), [
        "-m", "rtb.doctor",
        "--registry", inputs.registry,
        "--database", inputs.database,
        "--pipeline", inputs.pipeline,
        "--capture", inputs.declarations,
        "--prepare-professional-profile", inputs.profileRequest,
        "--terminal-id", params.terminal_id,
        "--json",
      ], signal);
      return toolResult({ ...result, status: result.ok ? "completed" : "failed", campaign_created: false, binding_changed: false });
    },
  });
  pi.registerTool({
    name: VERIFICATION_TOOL,
    label: "Run scoped verification",
    description: "Run one repository-owned verification recipe during active scoped maintenance. The caller selects only a closed recipe name; executable and arguments are fixed in the extension, run without a command shell, and must be covered by the approved maintenance scopes.",
    parameters: Type.Object({ check: Type.String({ minLength: 1 }) }),
    executionMode: "sequential",
    async execute(_id, params, signal) {
      if (!state?.approved) return toolResult({ ok: false, status: "maintenance-required", reason: "scoped maintenance approval is required" });
      const recipe = VERIFICATION_RECIPES[params.check];
      if (!recipe) return toolResult({ ok: false, status: "invalid", reason: "unknown verification recipe" });
      const covered = recipe.scopes.every(scope => maintenanceWriteAllowed(join(state.root, scope), state.root, state.scopes));
      if (!covered) return toolResult({ ok: false, status: "scope-mismatch", reason: "the active maintenance scopes do not cover this verification recipe" });
      const changed = ensureNoDrift();
      if (changed) return toolResult({ ok: false, status: "drift", reason: changed });
      const executable = recipe.executable === "python" ? pythonExecutable(state.root) : process.execPath;
      const args = recipe.args.map((value, index) => recipe.executable === "node" && index === 1 ? join(state.root, value) : value);
      const result = await executeProcess(executable, args, signal);
      return toolResult({ ...result, status: result.ok ? "passed" : "failed", check: params.check });
    },
  });
  pi.registerTool({
    name: MAINTENANCE_TOOL,
    label: "Request scoped maintenance",
    description: "Call only for an explicit user-requested application code, test, policy, or documentation change. Derive the minimal repository-relative scopes yourself. Rejection, insufficient evidence, and runtime failure never grant maintenance authority. Never retry the same refused proposal during this agent run.",
    parameters: Type.Object({ task: Type.String({ minLength: 1 }), scopes: Type.Array(Type.String({ minLength: 1 }), { minItems: 1, maxItems: 8 }) }),
    executionMode: "sequential",
    async execute(_id, params, _signal, _update, ctx) { return requestMaintenance(params, ctx); },
  });
  pi.registerTool({
    name: "rtb_cancel_scoped_maintenance",
    label: "Cancel scoped maintenance",
    description: "Release ordinary in-session maintenance immediately and return to protected RTB research mode. Do not use this to alter explicit launcher maintenance authority.",
    parameters: Type.Object({}),
    executionMode: "sequential",
    async execute(_id, _params, _signal, _update, ctx) {
      if (!state) return toolResult({ ok: false, status: "research", reason: "boundary is not initialized" });
      if (state.explicitMaintenance) return toolResult({ ok: false, status: "conflict", reason: "explicit maintenance launcher controls this session" });
      release(ctx);
      return toolResult({ ok: true, status: "research" });
    },
  });
  pi.registerCommand("rtb-cancel-maintenance", { description: "Return this session to RTB research mode.", handler: async (_args, ctx) => { if (!state?.explicitMaintenance) release(ctx); } });
  pi.on("session_start", async (_event, ctx) => {
    try { state = createBoundary(ctx.cwd); }
    catch (error) { state = { explicitMaintenance: true, approved: false }; denyExplicitMaintenance(ctx, `maintenance refused: ${error.message}`); return; }
    if (!state.explicitMaintenance) { setStatus(ctx, "research"); return; }
    if (!state.request || !ctx.hasUI) { denyExplicitMaintenance(ctx, "maintenance refused: interactive approval is required"); return; }
    try { state.scopes = normalizeScopes(state.root, state.request.scopes).map(item => item.target); }
    catch (error) { denyExplicitMaintenance(ctx, `maintenance refused: ${error.message}`); return; }
    state.approved = await ctx.ui.confirm("Approve scoped maintenance?", `Task: ${state.request.task}\nWritable scopes: ${state.request.scopes.join(", ")}\nBuilt-in bash, powershell, and ! commands remain blocked.`);
    if (!state.approved) denyExplicitMaintenance(ctx, "maintenance declined; no writes are enabled"); else setStatus(ctx, "maintenance");
  });
  pi.on("agent_start", async (_event, ctx) => { if (state && !state.explicitMaintenance) { release(ctx); state.refused.clear(); } });
  pi.on("agent_end", async (_event, ctx) => { if (state && !state.explicitMaintenance) release(ctx); });
  pi.on("tool_call", async (event) => {
    if (!state || (state.explicitMaintenance && !state.approved)) return { block: true, terminate: true, reason: "maintenance is denied until interactive TUI/RPC approval succeeds" };
    if (SHELL_TOOLS.has(event.toolName)) return { block: true, reason: "shell is blocked by the research boundary" };
    const changed = !READ_ONLY_TOOLS.has(event.toolName) && ensureNoDrift();
    if (changed) return { block: true, reason: changed };
    if (event.toolName !== "write" && event.toolName !== "edit") return;
    try {
      const allowed = state.approved ? maintenanceWriteAllowed(pathFrom(event.input), state.root, state.scopes) : researchWriteAllowed(pathFrom(event.input), state.root);
      if (!allowed) return { block: true, reason: "write is outside the active portable session scope" };
    } catch (error) { return { block: true, reason: `write path refused: ${error.message}` }; }
  });
  pi.on("user_bash", () => ({ result: { output: "Blocked by the research boundary.", exitCode: 126, cancelled: false, truncated: false } }));
  pi.on("session_shutdown", async (_event, ctx) => {
    if (!state?.baseline) return;
    const changed = drift(state.baseline, state.root, ignoredDrift);
    if (changed.length) ctx.ui?.notify?.(`Protected drift detected; nothing was restored: ${changed.join(", ")}`, "error");
    release(ctx);
  });
}
