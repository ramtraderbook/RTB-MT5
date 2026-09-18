import { existsSync, lstatSync, readFileSync, readlinkSync, readdirSync, realpathSync } from "node:fs";
import { basename, join, relative, resolve, sep } from "node:path";
import { createHash } from "node:crypto";

const PROGRAM_DIRECTORIES = ["backend/src", "backend/tests", "backend/mql5", "frontend", "scripts", "openspec"];
const ROOT_FILES = new Set(["pyproject.toml", "uv.lock", ".python-version", ".gitignore", "CLAUDE.md", "AGENTS.md"]);
const READ_ONLY_TOOLS = new Set(["read", "grep", "find", "ls"]);
const SHELL_TOOLS = new Set(["bash", "powershell"]);

function normal(path) { return resolve(path); }
function inside(path, root) {
  const value = relative(normal(root), normal(path));
  return value === "" || (!value.startsWith(`..${sep}`) && value !== "..");
}
function pathExists(path) {
  try { lstatSync(path); return true; } catch { return false; }
}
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
  try {
    return normal(join(realpath(ancestor), ...suffix));
  } catch (error) {
    throw new Error(`unresolvable path: ${path}: ${error.message}`);
  }
}
function mutableConfig(path, root) {
  const config = join(root, "config");
  if (path === join(config, "active-research.json")) return true;
  return normal(path) === join(config, basename(path))
    && /^strategy-[a-z0-9-]+\.json$/i.test(basename(path));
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
  for (const file of ROOT_FILES) {
    const path = join(root, file);
    if (pathExists(path)) paths.add(normal(path));
  }
  const config = new Set();
  walk(join(root, "config"), config);
  for (const path of config) {
    if (lstatSync(path).isSymbolicLink() || !mutableConfig(path, root)) paths.add(path);
  }
  return paths;
}

export function protectedBaseline(root) {
  return new Map([...protectedPaths(root)].map(path => [path, digest(path)]));
}

export function drift(baseline, root, ignore = () => false) {
  const paths = new Set([...baseline.keys(), ...protectedPaths(root)]);
  return [...paths].filter(path => !ignore(path) && baseline.get(path) !== digest(path));
}

function pathFrom(input) { return input?.path ?? input?.filePath ?? input?.file_path; }
function researchWriteAllowed(path, root) {
  if (!path) return false;
  const target = canonicalTarget(path, root);
  return mutableConfig(target, root);
}
function maintenanceWriteAllowed(path, root, scopes) {
  if (!path) return false;
  const target = canonicalTarget(path, root);
  return scopes.some(scope => inside(target, scope));
}
function parseRequest(environment = process.env) {
  try {
    const value = JSON.parse(environment.RTB_MAINTENANCE_REQUEST ?? "");
    if (typeof value.task !== "string" || !value.task.trim() || !Array.isArray(value.scopes)) return null;
    if (!value.scopes.every(scope => typeof scope === "string" && scope && !scope.startsWith(".."))) return null;
    return value;
  } catch { return null; }
}

export function createBoundary(root = process.cwd(), environment = process.env) {
  const canonicalRoot = canonicalTarget(root, root);
  const mode = environment.RTB_SESSION_BOUNDARY === "maintenance" ? "maintenance" : "research";
  const request = parseRequest(environment);
  const scopes = request?.scopes.map(scope => canonicalTarget(join(canonicalRoot, scope), canonicalRoot));
  if (scopes?.some(scope => !inside(scope, canonicalRoot))) throw new Error("maintenance scope escapes repository");
  return {
    root: canonicalRoot,
    baseline: protectedBaseline(canonicalRoot),
    mode,
    request,
    scopes: scopes ?? [],
    approved: false,
  };
}

export default function researchBoundary(pi) {
  let state;
  const denyMaintenance = (ctx, reason) => {
    pi.setActiveTools([]);
    ctx.ui.notify(reason, "error");
    ctx.shutdown();
  };
  const ignoredDrift = path => state.mode === "maintenance"
    && state.approved
    && maintenanceWriteAllowed(path, state.root, state.scopes);
  const ensureNoDrift = () => {
    const changed = drift(state.baseline, state.root, ignoredDrift);
    return changed.length ? `protected drift detected; action interrupted: ${changed.join(", ")}` : null;
  };
  pi.on("session_start", async (_event, ctx) => {
    try { state = createBoundary(ctx.cwd); }
    catch (error) {
      state = { mode: "maintenance", approved: false };
      denyMaintenance(ctx, `maintenance refused: ${error.message}`);
      return;
    }
    if (state.mode !== "maintenance") return;
    if (!state.request || !ctx.hasUI) {
      denyMaintenance(ctx, "maintenance refused: interactive approval is required");
      return;
    }
    state.approved = await ctx.ui.confirm(
      "Approve scoped maintenance?",
      `Task: ${state.request.task}\nWritable scopes: ${state.request.scopes.join(", ")}\nBuilt-in bash, powershell, and ! commands remain blocked.`,
    );
    if (!state.approved) {
      denyMaintenance(ctx, "maintenance declined; no writes are enabled");
    }
  });
  pi.on("tool_call", async (event) => {
    if (!state || (state.mode === "maintenance" && !state.approved)) {
      return {
        block: true,
        terminate: true,
        reason: "maintenance is denied until interactive TUI/RPC approval succeeds",
      };
    }
    if (SHELL_TOOLS.has(event.toolName)) return { block: true, reason: "shell is blocked by the research boundary" };
    const changed = !READ_ONLY_TOOLS.has(event.toolName) && ensureNoDrift();
    if (changed) return { block: true, reason: changed };
    if (event.toolName !== "write" && event.toolName !== "edit") return;
    try {
      const target = pathFrom(event.input);
      const allowed = state.mode === "maintenance"
        ? state.approved && maintenanceWriteAllowed(target, state.root, state.scopes)
        : researchWriteAllowed(target, state.root);
      if (!allowed) return { block: true, reason: "write is outside the active portable session scope" };
    } catch (error) {
      return { block: true, reason: `write path refused: ${error.message}` };
    }
  });
  pi.on("user_bash", () => ({ result: { output: "Blocked by the research boundary.", exitCode: 126, cancelled: false, truncated: false } }));
  pi.on("session_shutdown", async (_event, ctx) => {
    if (!state?.baseline) return;
    const changed = drift(state.baseline, state.root, ignoredDrift);
    if (changed.length) ctx.ui.notify(`Protected drift detected; nothing was restored: ${changed.join(", ")}`, "error");
    state.approved = false;
  });
}
