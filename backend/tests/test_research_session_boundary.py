# ruff: noqa: E501, I001
"""Portable research/maintenance launcher and Pi-hook acceptance coverage."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import maintenance_session  # noqa: E402
import research_session  # noqa: E402
import session_boundary as boundary  # noqa: E402
sys.path.pop(0)


def _node(source: str, *, env: dict[str, str] | None = None) -> dict[str, object]:
    result = subprocess.run(
        ["node", "--input-type=module", "--eval", source],
        text=True, capture_output=True, check=False, env=env,
    )
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


def _extension_script(root: Path, body: str) -> str:
    return f'''import extension from {json.dumps((SCRIPTS / "research_boundary.mjs").as_uri())};
const handlers={{}}; let shutdowns=0; const activeToolSets=[]; const tools={{}}; const commands={{}}; const execCalls=[];
extension({{on:(name, fn)=>handlers[name]=fn,setActiveTools:(tools)=>activeToolSets.push(tools),registerTool:(tool)=>tools[tool.name]=tool,registerCommand:(name, command)=>commands[name]=command,exec:async(command,args,options)=>{{execCalls.push({{command,args,options:{{cwd:options?.cwd,timeout:options?.timeout}}}}); return {{stdout:"simulated stdout",stderr:"",code:0,killed:false}};}}}});
const notices=[]; const statuses=[]; const ctx={{cwd:{json.dumps(str(root))},hasUI:true,ui:{{confirm:async()=>true,notify:(text)=>notices.push(text),setStatus:(_key, value)=>statuses.push(value)}},shutdown:()=>shutdowns++}};
await handlers.session_start({{}},ctx);
{body}
'''


def _fake_pi(tmp_path: Path) -> tuple[Path, Path]:
    capture = tmp_path / "pi-capture.json"
    handler = tmp_path / "fake_pi.py"
    handler.write_text(
        """import json
import os
import sys
from pathlib import Path

Path(os.environ[\"RTB_FAKE_PI_CAPTURE\"]).write_text(
    json.dumps(
        {
            \"argv\": sys.argv[1:],
            \"cwd\": os.getcwd(),
            \"boundary\": os.environ[\"RTB_SESSION_BOUNDARY\"],
        }
    ),
    encoding=\"utf-8\",
)
""",
        encoding="utf-8",
    )
    if os.name == "nt":
        npm_bin = tmp_path / "npm bin"
        executable = npm_bin / "pi.cmd"
        executable.parent.mkdir()
        executable.write_text("@echo off\r\n", encoding="utf-8")
        shutil.copy2(getattr(sys, "_base_executable", sys.executable), npm_bin / "node.exe")
        entrypoint = npm_bin / "node_modules" / "@earendil-works" / "pi-coding-agent" / "dist" / "bundle" / "cli.js"
        entrypoint.parent.mkdir(parents=True)
        entrypoint.write_text(handler.read_text(encoding="utf-8"), encoding="utf-8")
    else:
        executable = tmp_path / "fake-pi"
        executable.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{handler}" "$@"\n', encoding="utf-8"
        )
        executable.chmod(0o755)
    return executable, capture


def _relocated_checkout(tmp_path: Path) -> Path:
    root = tmp_path / "checkout con espacios ñ"
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    (root / ".git").mkdir()
    for name in (
        "research_session.py",
        "maintenance_session.py",
        "research_boundary.mjs",
        "session_boundary.py",
    ):
        shutil.copy2(SCRIPTS / name, scripts / name)
    return root


@pytest.fixture
def private_git_tmp_path():
    """Retain short external Git fixtures as explicitly owned test evidence."""
    parent = Path(os.environ.get("RTB_TEST_GIT_TEMP", tempfile.gettempdir())).resolve()
    owned = Path(tempfile.mkdtemp(prefix="rtb-lock-", dir=parent))
    canonical = owned.resolve(strict=True)
    identity = owned.stat()
    marker = owned / ".git-fixture-owner"
    marker.write_text(owned.name, encoding="utf-8")
    try:
        yield owned
    finally:
        assert not owned.is_symlink() and owned.resolve(strict=True) == canonical
        assert canonical.parent == parent and owned.name.startswith("rtb-lock-")
        current = owned.stat()
        assert (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino)
        assert not marker.is_symlink() and marker.read_text(encoding="utf-8") == owned.name
        # Deliberately retain Git objects and the ownership marker as evidence.
        # Do not delete read-only objects or repair filesystem permissions.


def _private_git_checkouts(tmp_path: Path) -> tuple[Path, Path]:
    """Exercise real Git without touching this checkout or its common metadata."""
    main = _relocated_checkout(tmp_path / "main")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)

    def git(*arguments: str) -> None:
        result = subprocess.run(
            ["git", "-c", "init.templateDir=", "-c", "core.hooksPath=",
             "-c", "commit.gpgsign=false",
             "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
             *arguments],
            cwd=main, env=env, capture_output=True, encoding="utf-8", check=False,
        )
        assert result.returncode == 0, result.stderr

    git("init")
    git("add", "scripts")
    git("commit", "-m", "test: seed isolated launcher fixture")
    linked = tmp_path / "linked checkout ñ"
    git("worktree", "add", "--detach", str(linked))
    return main, linked


@pytest.mark.parametrize("first_linked", [False, True])
def test_sibling_worktrees_share_the_exclusive_session_lock(
    private_git_tmp_path: Path, first_linked: bool
) -> None:
    main, linked = _private_git_checkouts(private_git_tmp_path)
    assert (main / ".git").is_dir() and (linked / ".git").is_file()
    first, second = (linked, main) if first_linked else (main, linked)
    lock = boundary.acquire_session_lock(first)
    try:
        assert lock.path == main / ".git" / "rtb-research-maintenance.lock"
        with pytest.raises(boundary.BoundaryError, match="another research"):
            boundary.acquire_session_lock(second)
    finally:
        boundary.release_session_lock(lock)
    resumed = boundary.acquire_session_lock(second)
    try:
        assert resumed.path == lock.path
    finally:
        boundary.release_session_lock(resumed)


@pytest.mark.parametrize("payload", [None, "not a gitfile\\n", "gitdir: missing\\n"])
def test_missing_or_malformed_git_metadata_refuses_a_session_lock(
    tmp_path: Path, payload: str | None
) -> None:
    if payload is not None:
        (tmp_path / ".git").write_text(payload, encoding="utf-8")
    with pytest.raises(boundary.BoundaryError):
        boundary.acquire_session_lock(tmp_path)
    assert not (tmp_path / "rtb-research-maintenance.lock").exists()


@pytest.mark.parametrize(
    ("launcher_name", "arguments", "mode"),
    [
        ("research_session.py", [], "research"),
        ("maintenance_session.py", ["--task", "test", "--scope", "scripts"], "maintenance"),
    ],
)
def test_isolated_launchers_import_their_sibling_boundary_from_any_cwd(
    tmp_path: Path, private_git_tmp_path: Path,
    launcher_name: str, arguments: list[str], mode: str
) -> None:
    fake_pi, capture = _fake_pi(tmp_path)
    main, linked = _private_git_checkouts(private_git_tmp_path / "git-fixtures")
    cases = [
        (main, main / "scripts" / launcher_name),
        (tmp_path, (main / "scripts" / launcher_name).resolve()),
        (tmp_path, (linked / "scripts" / launcher_name).resolve()),
    ]
    relocated = _relocated_checkout(tmp_path)
    marker = tmp_path / "relocated-boundary.txt"
    boundary_path = relocated / "scripts" / "session_boundary.py"
    boundary_path.write_text(
        boundary_path.read_text(encoding="utf-8")
        + f'\nPath({str(marker)!r}).write_text(__file__, encoding="utf-8")\n',
        encoding="utf-8",
    )
    cases.append((tmp_path, (relocated / "scripts" / launcher_name).resolve()))

    pi_arguments = ["--literal", "space value", "ñ", 'quote"value', "", "& whoami | echo never"]
    for cwd, launcher in cases:
        if marker.exists():
            marker.unlink()
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                str(launcher),
                *arguments,
                "--pi",
                str(fake_pi),
                *(f"--pi-arg={value}" for value in pi_arguments),
            ],
            cwd=cwd,
            env={**os.environ, "RTB_FAKE_PI_CAPTURE": str(capture)},
            text=True,
            capture_output=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        observed = json.loads(capture.read_text(encoding="utf-8"))
        expected_root = launcher.parent.parent.resolve()
        assert observed["cwd"] == str(expected_root)
        assert observed["boundary"] == mode
        assert observed["argv"][:2] == ["-e", str(expected_root / ".pi" / "extensions" / "rtb-boundary.ts")]
        assert observed["argv"][2:] == pi_arguments
        if expected_root == relocated.resolve():
            assert marker.read_text(encoding="utf-8") == str(boundary_path)


def test_portable_boundary_has_no_hklm_sid_acl_or_python_snapshot_contract() -> None:
    source = (SCRIPTS / "session_boundary.py").read_text(encoding="utf-8")
    assert all(token not in source for token in ("winreg", "SID", "ACL", "HKLM", "sha256"))


def test_project_local_extension_reexports_the_published_boundary() -> None:
    entrypoint = SCRIPTS.parent / ".pi" / "extensions" / "rtb-boundary.ts"
    source = entrypoint.read_text(encoding="utf-8")
    assert "research_boundary.mjs" in source
    assert "export" in source


def test_project_extension_is_part_of_the_protected_baseline() -> None:
    source = (SCRIPTS / "research_boundary.mjs").read_text(encoding="utf-8")
    assert ".pi/extensions" in source


def test_relocated_non_ascii_repository_is_discovered(tmp_path: Path) -> None:
    root = tmp_path / "investigación ñ" / "RTB"
    (root / "scripts").mkdir(parents=True)
    launcher = root / "scripts" / "research_session.py"
    launcher.write_text("", encoding="utf-8")
    assert boundary.repository_root(launcher) == root.resolve()


def test_launchers_compose_only_installed_pi_extension(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    captured: list[tuple[list[str], dict[str, str]]] = []
    for launcher, arguments, mode in (
        (research_session, ["--pi", "portable-pi", "--pi-arg=--model", "--pi-arg", "test"], "research"),
        (maintenance_session, ["--task", "docs", "--scope", "docs", "--pi", "portable-pi"], "maintenance"),
    ):
        monkeypatch.setattr(launcher, "repository_root", lambda _path: tmp_path)
        monkeypatch.setattr(launcher, "acquire_session_lock", lambda _root: object())
        monkeypatch.setattr(launcher, "release_session_lock", lambda _lock: None)
        monkeypatch.setattr(
            launcher,
            "pi_command",
            lambda root, executable, pi_args: [
                executable or "pi",
                "-e",
                str(root / ".pi" / "extensions" / "rtb-boundary.ts"),
                *pi_args,
            ],
        )
        monkeypatch.setattr(launcher, "run_child", lambda command, *, root, environment: captured.append((command, environment)) or 0)
        assert launcher.main(arguments) == 0
        command, environment = captured.pop()
        assert command[:3] == ["portable-pi", "-e", str(tmp_path / ".pi" / "extensions" / "rtb-boundary.ts")]
        assert environment["RTB_SESSION_BOUNDARY"] == mode
    assert "command" not in research_session._parser().format_help()
    assert "command" not in maintenance_session._parser().format_help()


def test_lock_lives_under_git_and_refuses_overlap(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    first = boundary.acquire_session_lock(tmp_path)
    assert first.path == tmp_path / ".git" / "rtb-research-maintenance.lock"
    try:
        with pytest.raises(boundary.BoundaryError, match="another research"):
            boundary.acquire_session_lock(tmp_path)
    finally:
        boundary.release_session_lock(first)


def test_extension_allows_existing_campaign_config_and_refuses_shared_config_and_shells(tmp_path: Path) -> None:
    strategy = tmp_path / "config" / "strategy-existing.json"
    shared = tmp_path / "config" / "pipeline.json"
    active = tmp_path / "config" / "active-research.json"
    nested_active = tmp_path / "config" / "nested" / "active-research.json"
    nested_strategy = tmp_path / "config" / "nested" / "strategy-nested.json"
    var_output = tmp_path / "backend" / "var" / "direct.txt"
    strategy.parent.mkdir()
    nested_active.parent.mkdir()
    strategy.write_text("{}", encoding="utf-8")
    shared.write_text("{}", encoding="utf-8")
    active.write_text("{}", encoding="utf-8")
    nested_active.write_text("{}", encoding="utf-8")
    nested_strategy.write_text("{}", encoding="utf-8")
    protected = tmp_path / "backend" / "src" / "app.py"
    protected.parent.mkdir(parents=True)
    protected.write_text("before", encoding="utf-8")
    body = '''const strategy=await handlers.tool_call({toolName:"edit",input:{path:$STRATEGY}},ctx);
const shared=await handlers.tool_call({toolName:"edit",input:{path:$SHARED}},ctx);
const active=await handlers.tool_call({toolName:"edit",input:{path:$ACTIVE}},ctx);
const nestedActive=await handlers.tool_call({toolName:"edit",input:{path:$NESTED_ACTIVE}},ctx);
const nestedStrategy=await handlers.tool_call({toolName:"edit",input:{path:$NESTED_STRATEGY}},ctx);
const varWrite=await handlers.tool_call({toolName:"write",input:{path:$VAR_OUTPUT}},ctx);
const nativeWrite=await handlers.tool_call({toolName:"write_project_file",input:{relpath:"strategy.mq5"}},ctx);
const protectedEdit=await handlers.tool_call({toolName:"edit",input:{path:$PROTECTED}},ctx);
const shell=await handlers.tool_call({toolName:"powershell",input:{command:"echo bypass"}},ctx);
const user=await handlers.user_bash({command:"echo bypass"},ctx);
console.log(JSON.stringify({strategy:strategy ?? null,shared,active:active ?? null,nestedActive,nestedStrategy,varWrite,nativeWrite:nativeWrite ?? null,protectedEdit,shell,user}));'''
    body = body.replace("$STRATEGY", json.dumps(str(strategy))).replace("$SHARED", json.dumps(str(shared))).replace("$ACTIVE", json.dumps(str(active))).replace("$NESTED_ACTIVE", json.dumps(str(nested_active))).replace("$NESTED_STRATEGY", json.dumps(str(nested_strategy))).replace("$VAR_OUTPUT", json.dumps(str(var_output))).replace("$PROTECTED", json.dumps(str(protected)))
    result = _node(_extension_script(tmp_path, body))
    assert result["strategy"] is None
    assert result["shared"]["block"] is True
    assert result["active"] is None
    assert result["nestedActive"]["block"] is True
    assert result["nestedStrategy"]["block"] is True
    assert result["varWrite"]["block"] is True
    assert result["nativeWrite"] is None
    assert result["protectedEdit"]["block"] is True
    assert result["shell"]["block"] is True
    assert result["user"]["result"]["exitCode"] == 126


def test_extension_refuses_directory_link_escape_when_host_allows_link_creation(tmp_path: Path) -> None:
    protected = tmp_path / "backend" / "src"
    escape = tmp_path / "backend" / "var" / "escape"
    protected.mkdir(parents=True)
    escape.parent.mkdir()
    try:
        os.symlink(protected, escape, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"host refuses directory-link creation: {error}")
    body = '''const escaped=await handlers.tool_call({toolName:"write",input:{path:$ESCAPED}},ctx);
console.log(JSON.stringify({escaped}));'''
    body = body.replace("$ESCAPED", json.dumps(str(escape / "bypass.py")))
    assert _node(_extension_script(tmp_path, body))["escaped"]["block"] is True


def test_extension_detects_new_link_in_protected_tree_when_host_allows_it(tmp_path: Path) -> None:
    target = tmp_path / "outside.txt"
    target.write_text("outside", encoding="utf-8")
    linked = tmp_path / "frontend" / "new-link.ts"
    linked.parent.mkdir()
    body = '''const {symlinkSync}=await import("node:fs");
let skipped=false;
try { symlinkSync($TARGET,$LINKED); } catch (error) { skipped=true; }
if (skipped) console.log(JSON.stringify({skipped:true}));
else {
  const blocked=await handlers.tool_call({toolName:"write",input:{path:$OUTPUT}},ctx);
  console.log(JSON.stringify({skipped:false,blocked}));
}'''
    body = body.replace("$TARGET", json.dumps(str(target))).replace("$LINKED", json.dumps(str(linked))).replace("$OUTPUT", json.dumps(str(tmp_path / "backend" / "var" / "output")))
    result = _node(_extension_script(tmp_path, body))
    if result["skipped"]:
        pytest.skip("host refuses symbolic-link creation")
    assert result["blocked"]["block"] is True


def test_extension_detects_new_modified_and_deleted_protected_paths_without_restoring(tmp_path: Path) -> None:
    modified = tmp_path / "scripts" / "modified.py"
    deleted = tmp_path / "backend" / "tests" / "deleted.py"
    added = tmp_path / "frontend" / "added.ts"
    for path in (modified, deleted):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("before", encoding="utf-8")
    added.parent.mkdir()
    body = '''const {writeFileSync, unlinkSync, readFileSync}=await import("node:fs");
writeFileSync($MODIFIED,"after"); unlinkSync($DELETED);
writeFileSync($ADDED,"new");
const blocked=await handlers.tool_call({toolName:"write",input:{path:$OUTPUT}},ctx);
await handlers.session_shutdown({},ctx);
console.log(JSON.stringify({blocked,modified:readFileSync($MODIFIED,"utf8"),deletedExists:false,added:readFileSync($ADDED,"utf8"),notices}));'''
    body = body.replace("$MODIFIED", json.dumps(str(modified))).replace("$DELETED", json.dumps(str(deleted))).replace("$ADDED", json.dumps(str(added))).replace("$OUTPUT", json.dumps(str(tmp_path / "backend" / "var" / "output")))
    result = _node(_extension_script(tmp_path, body))
    assert result["blocked"]["block"] is True
    assert result["modified"] == "after"
    assert result["added"] == "new"
    assert result["notices"]


def test_extension_protects_gitignore_and_shared_config_drift(tmp_path: Path) -> None:
    gitignore = tmp_path / ".gitignore"
    shared = tmp_path / "config" / "shared.json"
    shared.parent.mkdir()
    gitignore.write_text("before", encoding="utf-8")
    shared.write_text("before", encoding="utf-8")
    body = '''const {writeFileSync}=await import("node:fs");
writeFileSync($GITIGNORE,"changed"); writeFileSync($SHARED,"changed");
const blocked=await handlers.tool_call({toolName:"write",input:{path:$OUTPUT}},ctx);
console.log(JSON.stringify({blocked}));'''
    body = body.replace("$GITIGNORE", json.dumps(str(gitignore))).replace("$SHARED", json.dumps(str(shared))).replace("$OUTPUT", json.dumps(str(tmp_path / "backend" / "var" / "output")))
    assert _node(_extension_script(tmp_path, body))["blocked"]["block"] is True


def test_maintenance_uses_pi_shutdown_and_ignores_only_approved_scope_drift(tmp_path: Path) -> None:
    docs = tmp_path / "docs" / "guide.md"
    outside = tmp_path / "scripts" / "outside.py"
    docs.parent.mkdir()
    outside.parent.mkdir()
    docs.write_text("before", encoding="utf-8")
    outside.write_text("before", encoding="utf-8")
    request = json.dumps({"task": "update guide", "scopes": ["docs"]})
    body = '''const {writeFileSync}=await import("node:fs");
writeFileSync($DOCS,"approved edit");
const first=await handlers.tool_call({toolName:"edit",input:{path:$DOCS}},ctx);
const second=await handlers.tool_call({toolName:"edit",input:{path:$DOCS}},ctx);
const native=await handlers.tool_call({toolName:"write_project_file",input:{relpath:"strategy.mq5"}},ctx);
writeFileSync($OUTSIDE,"external drift");
const blocked=await handlers.tool_call({toolName:"write",input:{path:$DOCS}},ctx);
console.log(JSON.stringify({first:first ?? null,second:second ?? null,native:native ?? null,blocked,shutdowns}));'''
    body = body.replace("$DOCS", json.dumps(str(docs))).replace("$OUTSIDE", json.dumps(str(outside)))
    environment = {**os.environ, "RTB_SESSION_BOUNDARY": "maintenance", "RTB_MAINTENANCE_REQUEST": request}
    result = _node(_extension_script(tmp_path, body), env=environment)
    assert result["first"] is None and result["second"] is None
    assert result["native"] is None
    assert result["blocked"]["block"] is True
    assert result["shutdowns"] == 0


@pytest.mark.parametrize("has_ui, answer", [(False, True), (True, False)])
def test_maintenance_headless_or_declined_deactivates_and_blocks_all_tools(
    tmp_path: Path, has_ui: bool, answer: bool
) -> None:
    request = json.dumps({"task": "update guide", "scopes": ["docs"]})
    body = '''const custom=await handlers.tool_call({toolName:"write_project_file",input:{relpath:"strategy.mq5"}},ctx);
console.log(JSON.stringify({shutdowns,activeToolSets,custom}));'''
    script = _extension_script(tmp_path, body)
    script = script.replace("hasUI:true", f"hasUI:{str(has_ui).lower()}").replace("confirm:async()=>true", f"confirm:async()=>{str(answer).lower()}")
    environment = {**os.environ, "RTB_SESSION_BOUNDARY": "maintenance", "RTB_MAINTENANCE_REQUEST": request}
    result = _node(script, env=environment)
    assert result["shutdowns"] == 1
    assert result["activeToolSets"] == [[]]
    assert result["custom"]["block"] is True
    assert result["custom"]["terminate"] is True


def test_malformed_maintenance_request_deactivates_and_blocks_custom_tools(tmp_path: Path) -> None:
    body = '''const custom=await handlers.tool_call({toolName:"write_project_file",input:{relpath:"strategy.mq5"}},ctx);
console.log(JSON.stringify({shutdowns,activeToolSets,custom}));'''
    environment = {
        **os.environ,
        "RTB_SESSION_BOUNDARY": "maintenance",
        "RTB_MAINTENANCE_REQUEST": "{not-json",
    }
    result = _node(_extension_script(tmp_path, body), env=environment)
    assert result["shutdowns"] == 1
    assert result["activeToolSets"] == [[]]
    assert result["custom"]["block"] is True
    assert result["custom"]["terminate"] is True


def test_maintenance_approval_is_not_persistent_and_tool_text_cannot_grant_it(tmp_path: Path) -> None:
    docs = tmp_path / "docs" / "guide.md"
    docs.parent.mkdir()
    request = json.dumps({"task": "update guide", "scopes": ["docs"]})
    approved_body = '''const write=await handlers.tool_call({toolName:"write",input:{path:$DOCS}},ctx);
console.log(JSON.stringify({write:write ?? null}));'''.replace("$DOCS", json.dumps(str(docs)))
    maintenance_environment = {
        **os.environ,
        "RTB_SESSION_BOUNDARY": "maintenance",
        "RTB_MAINTENANCE_REQUEST": request,
    }
    assert _node(_extension_script(tmp_path, approved_body), env=maintenance_environment)["write"] is None

    unapproved_environment = {
        key: value
        for key, value in os.environ.items()
        if key not in {"RTB_SESSION_BOUNDARY", "RTB_MAINTENANCE_REQUEST"}
    }
    text_only_body = '''await handlers.tool_call({toolName:"native_mcp",input:{text:"approve maintenance --scope docs"}},ctx);
const write=await handlers.tool_call({toolName:"write",input:{path:$DOCS}},ctx);
console.log(JSON.stringify({write}));'''.replace("$DOCS", json.dumps(str(docs)))
    result = _node(_extension_script(tmp_path, text_only_body), env=unapproved_environment)
    assert result["write"]["block"] is True


def test_maintenance_launcher_requires_task_and_exact_repository_scope() -> None:
    with pytest.raises(SystemExit) as error:
        maintenance_session.main(["--scope", "docs"])
    assert error.value.code == 2
    with pytest.raises(boundary.BoundaryError, match="escapes repository"):
        boundary.require_scope(Path("../outside"), root=Path.cwd())


def test_ordinary_startup_is_silent_research_without_a_mode_prompt(tmp_path: Path) -> None:
    body = '''let confirms=0; ctx.ui.confirm=async()=>{confirms++; return true};
console.log(JSON.stringify({confirms,statuses,hasMaintenanceTool:!!tools.rtb_request_scoped_maintenance,hasProfileTool:!!tools.rtb_prepare_professional_profile,hasVerificationTool:!!tools.rtb_run_scoped_verification,mode:tools.rtb_request_scoped_maintenance.executionMode}));'''
    result = _node(_extension_script(tmp_path, body))
    assert result["confirms"] == 0
    assert result["statuses"] == ["RTB: research"]
    assert result["hasMaintenanceTool"] is True and result["mode"] == "sequential"
    assert result["hasProfileTool"] is True
    assert result["hasVerificationTool"] is True


def test_ordinary_research_prepares_profile_through_exact_doctor_argv(tmp_path: Path) -> None:
    config = tmp_path / "config"
    pilot = tmp_path / "backend" / "var" / "pilots" / "new-profile"
    config.mkdir()
    pilot.mkdir(parents=True)
    declarations = config / "strategy-profile-declarations.json"
    request = config / "strategy-profile-request.json"
    pipeline = config / "pipeline-professional.json"
    registry = config / "terminals.yaml"
    for path in (declarations, request, pipeline, registry):
        path.write_text("{}", encoding="utf-8")
    for executable in (
        tmp_path / ".venv" / "Scripts" / "python.exe",
        tmp_path / ".venv" / "bin" / "python",
    ):
        executable.parent.mkdir(parents=True, exist_ok=True)
        executable.write_text("", encoding="utf-8")
    database = pilot / "research.db"
    binding = config / "active-research.json"
    binding.write_text('{"preserve":true}', encoding="utf-8")
    body = '''let confirms=0; ctx.ui.confirm=async()=>{confirms++; return true};
const result=await tools.rtb_prepare_professional_profile.execute("id",{terminal_id:"research_01",declarations:$DECLARATIONS,profile_request:$REQUEST,database:$DATABASE,pipeline:$PIPELINE},undefined,undefined,ctx);
console.log(JSON.stringify({details:result.details,execCalls,confirms,binding:(await import("node:fs")).readFileSync($BINDING,"utf8")}));'''
    body = (
        body.replace("$DECLARATIONS", json.dumps(str(declarations.relative_to(tmp_path)).replace("\\", "/")))
        .replace("$REQUEST", json.dumps(str(request.relative_to(tmp_path)).replace("\\", "/")))
        .replace("$DATABASE", json.dumps(str(database.relative_to(tmp_path)).replace("\\", "/")))
        .replace("$PIPELINE", json.dumps(str(pipeline.relative_to(tmp_path)).replace("\\", "/")))
        .replace("$BINDING", json.dumps(str(binding)))
    )
    result = _node(_extension_script(tmp_path, body))
    assert result["details"]["ok"] is True
    assert result["confirms"] == 1
    assert result["binding"] == '{"preserve":true}'
    assert len(result["execCalls"]) == 1
    call = result["execCalls"][0]
    assert Path(call["command"]).name in {"python", "python.exe"}
    assert call["args"] == [
        "-m",
        "rtb.doctor",
        "--registry",
        str(registry),
        "--database",
        str(database),
        "--pipeline",
        str(pipeline),
        "--capture",
        str(declarations),
        "--prepare-professional-profile",
        str(request),
        "--terminal-id",
        "research_01",
        "--json",
    ]


def test_scoped_verification_is_maintenance_only_and_uses_closed_recipes(tmp_path: Path) -> None:
    test_file = tmp_path / "backend" / "tests" / "test_research_session_boundary.py"
    extension = tmp_path / "scripts" / "research_boundary.mjs"
    test_file.parent.mkdir(parents=True)
    extension.parent.mkdir()
    test_file.write_text("", encoding="utf-8")
    extension.write_text("", encoding="utf-8")
    for executable in (
        tmp_path / ".venv" / "Scripts" / "python.exe",
        tmp_path / ".venv" / "bin" / "python",
    ):
        executable.parent.mkdir(parents=True, exist_ok=True)
        executable.write_text("", encoding="utf-8")
    body = '''const before=await tools.rtb_run_scoped_verification.execute("id",{check:"boundary-tests"},undefined,undefined,ctx);
const grant=await tools.rtb_request_scoped_maintenance.execute("id",{task:"verify boundary",scopes:["scripts/research_boundary.mjs","backend/tests/test_research_session_boundary.py"]},undefined,undefined,ctx);
const pytest=await tools.rtb_run_scoped_verification.execute("id",{check:"boundary-tests"},undefined,undefined,ctx);
const ruff=await tools.rtb_run_scoped_verification.execute("id",{check:"boundary-ruff"},undefined,undefined,ctx);
const node=await tools.rtb_run_scoped_verification.execute("id",{check:"boundary-node-check"},undefined,undefined,ctx);
const unknown=await tools.rtb_run_scoped_verification.execute("id",{check:"arbitrary-command"},undefined,undefined,ctx);
console.log(JSON.stringify({before:before.details,grant:grant.details,pytest:pytest.details,ruff:ruff.details,node:node.details,unknown:unknown.details,execCalls}));'''
    result = _node(_extension_script(tmp_path, body))
    assert result["before"]["status"] == "maintenance-required"
    assert result["grant"]["status"] == "granted"
    assert result["pytest"]["ok"] is True
    assert result["ruff"]["ok"] is True
    assert result["node"]["ok"] is True
    assert result["unknown"]["status"] == "invalid"
    assert len(result["execCalls"]) == 3
    assert result["execCalls"][0]["args"] == [
        "-m", "pytest", "-q", "backend/tests/test_research_session_boundary.py"
    ]
    assert result["execCalls"][1]["args"] == [
        "-m", "ruff", "check", "backend/tests/test_research_session_boundary.py"
    ]
    assert result["execCalls"][2]["args"] == [
        "--check", str(extension)
    ]
    assert all(call["options"]["cwd"] == str(tmp_path) for call in result["execCalls"])


def test_ordinary_maintenance_is_scoped_and_returns_to_research(tmp_path: Path) -> None:
    docs = tmp_path / "docs" / "guide.md"
    app = tmp_path / "backend" / "src" / "app.py"
    docs.parent.mkdir()
    app.parent.mkdir(parents=True)
    body = '''let confirms=0; ctx.ui.confirm=async()=>{confirms++; return true};
const before=await handlers.tool_call({toolName:"write",input:{path:$DOCS}},ctx);
const grant=await tools.rtb_request_scoped_maintenance.execute("id",{task:"update guide",scopes:["docs"]},undefined,undefined,ctx);
const inScope=await handlers.tool_call({toolName:"edit",input:{path:$DOCS}},ctx);
const outside=await handlers.tool_call({toolName:"edit",input:{path:$APP}},ctx);
const widen=await tools.rtb_request_scoped_maintenance.execute("id",{task:"widen",scopes:["backend"]},undefined,undefined,ctx);
await handlers.agent_end({},ctx);
const after=await handlers.tool_call({toolName:"edit",input:{path:$DOCS}},ctx);
console.log(JSON.stringify({before,grant:grant.details,inScope:inScope ?? null,outside,widen:widen.details,after,confirms,statuses}));'''
    body = body.replace("$DOCS", json.dumps(str(docs))).replace("$APP", json.dumps(str(app)))
    result = _node(_extension_script(tmp_path, body))
    assert result["before"]["block"] is True
    assert result["grant"]["status"] == "granted"
    assert result["inScope"] is None
    assert result["outside"]["block"] is True
    assert result["widen"]["status"] == "already-granted"
    assert result["after"]["block"] is True
    assert result["confirms"] == 1
    assert "RTB: research" in result["statuses"] and "RTB: maintenance" in result["statuses"]


def test_ordinary_refusal_is_memoized_and_headless_stays_in_research(tmp_path: Path) -> None:
    docs = tmp_path / "docs" / "guide.md"
    docs.parent.mkdir()
    body = '''let confirms=0; ctx.ui.confirm=async()=>{confirms++; return false};
const first=await tools.rtb_request_scoped_maintenance.execute("id",{task:"update guide",scopes:["docs"]},undefined,undefined,ctx);
const second=await tools.rtb_request_scoped_maintenance.execute("id",{task:"update guide",scopes:["docs"]},undefined,undefined,ctx);
const research=await handlers.tool_call({toolName:"write",input:{path:$STRATEGY}},ctx);
const app=await handlers.tool_call({toolName:"write",input:{path:$DOCS}},ctx);
console.log(JSON.stringify({first:first.details,second:second.details,research:research ?? null,app,confirms}));'''
    body = body.replace("$DOCS", json.dumps(str(docs))).replace("$STRATEGY", json.dumps(str(tmp_path / "config" / "strategy-test.json")))
    result = _node(_extension_script(tmp_path, body))
    assert result["first"]["status"] == "refused" and result["second"]["status"] == "refused"
    assert result["confirms"] == 1
    assert result["research"] is None and result["app"]["block"] is True


def test_agent_end_blesses_only_approved_protected_drift_and_restores_research_scope(tmp_path: Path) -> None:
    approved = tmp_path / "scripts" / "approved.py"
    outside = tmp_path / "backend" / "src" / "outside.py"
    approved.parent.mkdir()
    outside.parent.mkdir(parents=True)
    approved.write_text("before", encoding="utf-8")
    body = '''const {writeFileSync}=await import("node:fs");
ctx.ui.confirm=async()=>true;
await tools.rtb_request_scoped_maintenance.execute("id",{task:"change launcher",scopes:["scripts"]},undefined,undefined,ctx);
writeFileSync($APPROVED,"after");
await handlers.agent_end({},ctx);
const read=await handlers.tool_call({toolName:"read",input:{path:$APPROVED}},ctx);
const native=await handlers.tool_call({toolName:"write_project_file",input:{relpath:"strategy.mq5"}},ctx);
const write=await handlers.tool_call({toolName:"write",input:{path:$APPROVED}},ctx);
writeFileSync($OUTSIDE,"outside");
const blocked=await handlers.tool_call({toolName:"write_project_file",input:{relpath:"strategy.mq5"}},ctx);
console.log(JSON.stringify({read:read ?? null,native:native ?? null,write,blocked}));'''
    body = body.replace("$APPROVED", json.dumps(str(approved))).replace("$OUTSIDE", json.dumps(str(outside)))
    result = _node(_extension_script(tmp_path, body))
    assert result["read"] is None and result["native"] is None
    assert result["write"]["block"] is True
    assert result["blocked"]["block"] is True


def test_cancel_tool_releases_ordinary_maintenance_but_refuses_launcher_mode(tmp_path: Path) -> None:
    protected = tmp_path / "scripts" / "change.py"
    protected.parent.mkdir()
    body = '''ctx.ui.confirm=async()=>true;
await tools.rtb_request_scoped_maintenance.execute("id",{task:"change launcher",scopes:["scripts"]},undefined,undefined,ctx);
const cancelled=await tools.rtb_cancel_scoped_maintenance.execute("id",{},undefined,undefined,ctx);
const write=await handlers.tool_call({toolName:"write",input:{path:$PROTECTED}},ctx);
console.log(JSON.stringify({cancelled:cancelled.details,write,statuses}));'''.replace("$PROTECTED", json.dumps(str(protected)))
    result = _node(_extension_script(tmp_path, body))
    assert result["cancelled"]["status"] == "research"
    assert result["write"]["block"] is True
    assert result["statuses"][-1] == "RTB: research"

    explicit_body = '''const cancelled=await tools.rtb_cancel_scoped_maintenance.execute("id",{},undefined,undefined,ctx);
console.log(JSON.stringify({cancelled:cancelled.details}));'''
    explicit = _node(
        _extension_script(tmp_path, explicit_body),
        env={
            **os.environ,
            "RTB_SESSION_BOUNDARY": "maintenance",
            "RTB_MAINTENANCE_REQUEST": json.dumps({"task": "change launcher", "scopes": ["scripts"]}),
        },
    )
    assert explicit["cancelled"]["status"] == "conflict"


def test_explicit_research_launcher_refuses_in_session_maintenance_without_prompt(tmp_path: Path) -> None:
    strategy = tmp_path / "config" / "strategy-test.json"
    body = '''let confirms=0; ctx.ui.confirm=async()=>{confirms++; return true};
const request=await tools.rtb_request_scoped_maintenance.execute("id",{task:"change docs",scopes:["docs"]},undefined,undefined,ctx);
const read=await handlers.tool_call({toolName:"read",input:{path:$STRATEGY}},ctx);
const native=await handlers.tool_call({toolName:"write_project_file",input:{relpath:"strategy.mq5"}},ctx);
const write=await handlers.tool_call({toolName:"write",input:{path:$STRATEGY}},ctx);
console.log(JSON.stringify({request:request.details,read:read ?? null,native:native ?? null,write:write ?? null,confirms}));'''.replace("$STRATEGY", json.dumps(str(strategy)))
    result = _node(_extension_script(tmp_path, body), env={**os.environ, "RTB_SESSION_BOUNDARY": "research"})
    assert result["request"]["status"] == "conflict"
    assert result["confirms"] == 0
    assert result["read"] is None and result["native"] is None and result["write"] is None


def _fake_npm_layout(tmp_path: Path) -> tuple[Path, Path, Path]:
    npm_bin = tmp_path / "npm bin ñ"
    npm_bin.mkdir()
    shim = npm_bin / "pi.cmd"
    shim.write_text("@echo off\r\n", encoding="utf-8")
    node = npm_bin / "node.exe"
    node.write_text("native node", encoding="utf-8")
    entrypoint = npm_bin / "node_modules" / "@earendil-works" / "pi-coding-agent" / "dist" / "bundle" / "cli.js"
    entrypoint.parent.mkdir(parents=True)
    entrypoint.write_text("console.log('fake pi')", encoding="utf-8")
    return shim, node, entrypoint


def test_pi_command_resolves_default_named_and_extensionless_npm_shims_on_windows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    shim, node, entrypoint = _fake_npm_layout(tmp_path)
    monkeypatch.setattr(boundary.os, "name", "nt")
    monkeypatch.setattr(
        boundary.shutil,
        "which",
        lambda value: str(shim) if value in {"pi", "pi.cmd"} else None,
    )

    for requested in (None, "pi", "pi.cmd", str(shim.with_suffix(""))):
        command = boundary.pi_command(tmp_path, requested, ["--model", "model with spaces"])
        assert command == [
            str(node),
            str(entrypoint),
            "-e",
            str(tmp_path / ".pi" / "extensions" / "rtb-boundary.ts"),
            "--model",
            "model with spaces",
        ]


def test_pi_command_resolves_extensionless_explicit_npm_shim_and_path_node(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    shim, node, entrypoint = _fake_npm_layout(tmp_path)
    node.unlink()
    path_node = tmp_path / "runtime" / "node.exe"
    path_node.parent.mkdir()
    path_node.write_text("native node", encoding="utf-8")
    monkeypatch.setattr(boundary.os, "name", "nt")
    monkeypatch.setattr(
        boundary.shutil,
        "which",
        lambda value: str(path_node) if value == "node" else None,
    )

    command = boundary.pi_command(tmp_path, str(shim.with_suffix("")), [])

    assert command[:2] == [str(path_node), str(entrypoint)]


def test_pi_command_preserves_metacharacters_as_list_arguments(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    executable = tmp_path / "pi.exe"
    executable.write_text("native", encoding="utf-8")
    monkeypatch.setattr(boundary.os, "name", "nt")
    arguments = ["space value", "ñ", 'quote"value', "", "& whoami | echo $HOME"]

    command = boundary.pi_command(tmp_path, str(executable), arguments)

    assert command == [
        str(executable),
        "-e",
        str(tmp_path / ".pi" / "extensions" / "rtb-boundary.ts"),
        *arguments,
    ]


def test_pi_command_refuses_missing_runtime_or_package_entrypoint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    shim, node, entrypoint = _fake_npm_layout(tmp_path)
    monkeypatch.setattr(boundary.os, "name", "nt")
    monkeypatch.setattr(boundary.shutil, "which", lambda value: str(shim) if value == "pi" else None)
    node.unlink()
    with pytest.raises(boundary.BoundaryError, match="Node runtime"):
        boundary.pi_command(tmp_path, None, [])

    node.write_text("native node", encoding="utf-8")
    entrypoint.unlink()
    with pytest.raises(boundary.BoundaryError, match="entrypoint"):
        boundary.pi_command(tmp_path, None, [])


@pytest.mark.parametrize(
    ("launcher", "argv", "label"),
    [
        (research_session, [], "research"),
        (maintenance_session, ["--task", "task", "--scope", "scripts"], "maintenance"),
    ],
)
def test_launchers_refuse_unresolvable_pi_without_traceback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str], launcher: object, argv: list[str], label: str
) -> None:
    (tmp_path / ".git").mkdir()
    monkeypatch.setattr(launcher, "repository_root", lambda _path: tmp_path)
    monkeypatch.setattr(launcher, "pi_command", lambda *_args: (_ for _ in ()).throw(boundary.BoundaryError("Pi command cannot be resolved")))

    assert launcher.main(argv) == 2

    captured = capsys.readouterr()
    assert f"{label} session refused: Pi command cannot be resolved" in captured.err
    assert "Traceback" not in captured.err


def test_run_child_uses_list_form_without_a_command_shell(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    observed: dict[str, object] = {}

    class Result:
        returncode = 17

    def fake_run(*args: object, **kwargs: object) -> Result:
        observed["args"] = args
        observed["kwargs"] = kwargs
        return Result()

    monkeypatch.setattr(boundary.subprocess, "run", fake_run)
    command = ["pi.exe", "& whoami | echo executed"]
    assert boundary.run_child(command, root=tmp_path, environment={"X": "1"}) == 17
    assert observed["args"] == (command,)
    assert observed["kwargs"] == {"cwd": tmp_path, "env": {"X": "1"}, "check": False}
