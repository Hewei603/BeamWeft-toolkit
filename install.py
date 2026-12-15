"""Install BeamWeft's isolated optical runtime, verify a calculation, and connect an Agent."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import venv
import zipfile
from contextlib import contextmanager
from pathlib import Path


AGENTS = ("antigravity", "codex", "claude", "workbuddy", "trae", "deepseek", "other")
REQUIREMENTS = "runtime/requirements.txt"
ENTRY = "runtime/beamweft.py"


def toolkit_version():
    archive = Path(sys.argv[0])
    if archive.is_file() and zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as source:
            return source.read("payload/VERSION").decode("ascii").strip()
    return Path(__file__).with_name("VERSION").read_text(encoding="ascii").strip()


def payload():
    archive_path = Path(sys.argv[0])
    if archive_path.is_file() and zipfile.is_zipfile(archive_path):
        return read_payload(archive_path)
    from build import build_archive
    with tempfile.TemporaryDirectory() as temp:
        return read_payload(build_archive(Path(temp) / "BeamWeft-Agent.pyz"))


def read_payload(path):
    with zipfile.ZipFile(path) as archive:
        return {name.removeprefix("payload/"): archive.read(name)
                for name in archive.namelist() if name.startswith("payload/") and not name.endswith("/")}


def default_root():
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share"))
    return base / "BeamWeft" / "AgentToolkit"


def replace_file(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.read_bytes() == data:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(data)
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def write_json(path, value):
    replace_file(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


@contextmanager
def install_lock(root):
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".install.lock").open("a+b") as lock:
        if lock.tell() == 0:
            lock.write(b"\0")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("Another BeamWeft toolkit installer is active; retry when it finishes.") from exc
        yield


def command(args):
    return subprocess.run([str(arg) for arg in args], check=False, encoding="utf-8", errors="replace",
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def require_success(result, context):
    if result.returncode != 0:
        raise ValueError(f"{context}\n{(result.stderr or result.stdout).strip()}")


def provision(root, files):
    digest = hashlib.sha256()
    for name, data in sorted(files.items()):
        digest.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    source = root / "versions" / digest.hexdigest()[:20]
    for name, data in files.items():
        # Windows importlib accepts an untagged .pyd for stable-ABI extensions.
        installed_name = name.removesuffix(".abi3.pyd") + ".pyd" if name.endswith(".abi3.pyd") else name
        target = (source / installed_name).resolve()
        if not target.is_relative_to(source):
            raise ValueError("Invalid package entry")
        replace_file(target, data)
    requirement_hash = hashlib.sha256(files[REQUIREMENTS]).hexdigest()[:12]
    env = root / "envs" / f"py{sys.version_info.major}{sys.version_info.minor}-{requirement_hash}"
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    ready = env / "beamweft-deps-installed"
    if not python.is_file() or not ready.is_file():
        print("Preparing isolated optical dependencies. First installation requires network access.", flush=True)
        venv.EnvBuilder(with_pip=True).create(env)
        result = subprocess.run([str(python), "-m", "pip", "--disable-pip-version-check", "install",
                                 "-r", str(source / REQUIREMENTS)])
        if result.returncode:
            raise ValueError("Dependency installation failed. Check Python/package index connectivity and rerun.")
        ready.touch()
    print("Checking the installed MCP server and running a reference physics self-test...", flush=True)
    proof = command([python, source / "verify.py", source / ENTRY, root / "verification"])
    if proof.returncode:
        ready.unlink(missing_ok=True)
    require_success(proof, "BeamWeft scientific self-test failed; rerun after correcting this error.")
    record = json.loads(proof.stdout)
    if record["status"] == "connected" and not record["license"]["active"]:
        print(f"Toolkit connected. Device request: {record['license']['device']}", flush=True)
        print("Import a signed toolkit or bundle license to run calculations.", flush=True)
    else:
        artifacts = record.get("artifacts", {})
        if record.get("status") != "completed" or not all(
                Path(artifacts.get(key, "")).is_file() for key in ("project", "result", "profile")):
            raise ValueError("The reference calculation did not return the expected project, result and plot.")
    replace_file(root / "launch.py", files["launch.py"])
    write_json(root / "active.json", {"toolkit_version": record["toolkit_version"], "engine_version": record["engine_version"],
                                      "entry": str((source / ENTRY).relative_to(root)), "python": str(python.relative_to(root))})
    write_json(root / "verification" / "latest.json", record)
    return record


def host_cli(name):
    if os.name == "nt":
        native = shutil.which(name + ".exe")
        if native:
            return [native]
        # npm shim scripts may interpret shell metacharacters in paths. Invoke Node directly.
        shim = shutil.which(name + ".cmd")
        node = shutil.which("node.exe")
        if shim and node:
            package = "@openai/codex/bin/codex.js" if name == "codex" else "@anthropic-ai/claude-code/cli.js"
            script = Path(shim).parent / "node_modules" / package
            if script.is_file():
                return [node, str(script)]
    else:
        executable = shutil.which(name)
        if executable:
            return [executable]
    raise ValueError(f"{name} CLI was not found. Install the host CLI and rerun, or use the generated mcp.json.")


def skill_dir(agent):
    if agent in {"codex", "antigravity"}:
        return Path.home() / ".agents" / "skills" / "beamweft"
    return Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude")) / "skills" / "beamweft"


def configure_antigravity(spec):
    path = Path.home() / ".gemini" / "config" / "mcp_config.json"
    native = {"command": spec["command"], "args": spec["args"]}
    try:
        raw = path.read_text(encoding="utf-8-sig").strip() if path.exists() else ""
        config = json.loads(raw) if raw else {}
        if not isinstance(config, dict) or not isinstance(config.setdefault("mcpServers", {}), dict):
            raise ValueError("mcpServers must be an object")
    except (ValueError, UnicodeError) as exc:
        raise ValueError(f"Antigravity config at {path} could not be merged. Use its MCP settings with mcp.json. "
                         "The existing file was preserved.") from exc
    servers = config["mcpServers"]
    if "beamweft" in servers:
        entry = servers["beamweft"]
        if isinstance(entry, dict) and all(entry.get(key) == value for key, value in native.items()):
            return
        raise ValueError("A different Antigravity 'beamweft' server exists. Review it in mcp_config.json; it was preserved.")
    servers["beamweft"] = native
    write_json(path, config)


def install_skill_bundle(destination_dir, files, receipt_path):
    skill_entries = {name.removeprefix("skills/beamweft/"): data
                     for name, data in files.items() if name.startswith("skills/beamweft/")}
    skill = skill_entries["SKILL.md"]
    skill_md = destination_dir / "SKILL.md"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8")) if receipt_path.is_file() else {}
    if skill_md.is_file():
        current = skill_md.read_bytes()
        if current != skill and hashlib.sha256(current).hexdigest() != receipt.get("sha256"):
            raise ValueError(f"An independently edited Skill exists at {skill_md}. Rename it or use mcp.json.")
    for rel, data in skill_entries.items():
        replace_file(destination_dir / rel, data)
    write_json(receipt_path, {"sha256": hashlib.sha256(skill).hexdigest()})


def register(agent, spec):
    cli = host_cli(agent)
    args = [spec["command"], *spec["args"]]
    if agent == "codex":
        current = command([*cli, "mcp", "get", "--json", "beamweft"])
        if current.returncode == 0:
            entry = json.loads(current.stdout)
            if entry.get("enabled") is False:
                raise ValueError("Codex has disabled its beamweft server; enable it in MCP settings and retry.")
            transport = entry["transport"]
            if [transport.get("command"), *transport.get("args", [])] == args and transport.get("type") == "stdio":
                return
            raise ValueError("Codex already has a different 'beamweft' server; its configuration was preserved.")
        if "no mcp server named" not in (current.stderr + current.stdout).lower():
            require_success(current, "Unable to inspect Codex MCP configuration.")
        require_success(command([*cli, "mcp", "add", "beamweft", "--", *args]), "Codex MCP registration failed.")
    else:
        result = command([*cli, "mcp", "add", "--scope", "user", "--transport", "stdio", "beamweft", "--", *args])
        if result.returncode and "already exists" in (result.stderr + result.stdout).lower():
            config_dir = os.environ.get("CLAUDE_CONFIG_DIR")
            config = Path(config_dir) / ".claude.json" if config_dir else Path.home() / ".claude.json"
            if config.is_file():
                existing = json.loads(config.read_text(encoding="utf-8")).get("mcpServers", {}).get("beamweft", {})
                if existing.get("command") == spec["command"] and existing.get("args") == spec["args"]:
                    return
            raise ValueError("Claude Code already has a different 'beamweft' server; its configuration was preserved.")
        require_success(result, "Claude Code MCP registration failed.")


def configure_workbuddy(spec):
    path = Path.home() / ".workbuddy" / "mcp.json"
    native = {"command": spec["command"], "args": spec["args"]}
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
        if not isinstance(config, dict) or not isinstance(config.setdefault("mcpServers", {}), dict):
            raise ValueError("mcpServers must be an object")
    except (ValueError, UnicodeError) as exc:
        raise ValueError(f"WorkBuddy config at {path} could not be merged. Use its settings editor with mcp.json. "
                         "The existing file was preserved.") from exc
    servers = config["mcpServers"]
    if "beamweft" in servers:
        entry = servers["beamweft"]
        if isinstance(entry, dict) and all(entry.get(key) == value for key, value in native.items()):
            return
        raise ValueError("A different WorkBuddy 'beamweft' server exists. Review it in MCP settings; it was preserved.")
    servers["beamweft"] = native
    write_json(path, config)


def connect(root, files, agent):
    # The launcher uses the installer's base interpreter so activating its originating venv is unnecessary.
    spec = {"type": "stdio", "command": str(Path(sys._base_executable).resolve()),
            "args": [str(root / "launch.py"), "mcp"]}
    write_json(root / "mcp.json", {"mcpServers": {"beamweft": spec}})
    for name, data in files.items():
        if name.startswith("skills/beamweft/"):
            replace_file(root / name, data)
    print(f"MCP configuration: {root / 'mcp.json'}\nPortable Skill: {root / 'skills' / 'beamweft'}", flush=True)
    if agent == "antigravity":
        configure_antigravity(spec)
        install_skill_bundle(skill_dir(agent), files, root / "receipts" / "antigravity-skill.json")
        print("Antigravity MCP (~/.gemini/config/mcp_config.json) and Skill (~/.agents/skills/beamweft) are configured. "
              "Reopen or start a new conversation to use the connected BeamWeft tools.")
        return
    if agent == "workbuddy":
        configure_workbuddy(spec)
        print("WorkBuddy user MCP configuration is ready. Check BeamWeft in the connector panel, then start a task.")
        return
    if agent == "deepseek":
        profile = root / "deepseek-mcp.yaml"
        # JSON quoted file paths and string arrays are valid YAML scalars and flow sequences.
        content = ("- id: mcp-beamweft\n  name: '@deepseek-ai/dsh-mcp-client'\n  config:\n"
                   "    serverName: beamweft\n    transport: stdio\n"
                   f"    command: {json.dumps(spec['command'], ensure_ascii=False)}\n"
                   f"    args: {json.dumps(spec['args'], ensure_ascii=False)}\n")
        replace_file(profile, content.encode("utf-8"))
        print(f"DeepSeek Harness: add the MCP client entry from {profile} to the active profile, then reopen it.")
        return
    if agent not in {"codex", "claude"}:
        print("Add the beamweft stdio entry from mcp.json to your host's MCP settings. "
              "Start a new conversation and run the example through the connected tool.")
        return
    register(agent, spec)
    install_skill_bundle(skill_dir(agent), files, root / "receipts" / (agent + "-skill.json"))
    print(f"{agent} is configured. Open a new conversation and ask it to run the BeamWeft example.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"BeamWeft Agent Toolkit {toolkit_version()}")
    parser.add_argument("--agent", choices=AGENTS, default="other")
    license_options = parser.add_mutually_exclusive_group()
    license_options.add_argument("--license-status", action="store_true", help="Show entitlement and device request after installation")
    license_options.add_argument("--activate", type=Path, metavar="FILE", help="Import a signed license after installation")
    parser.add_argument("--install-dir", type=Path, default=default_root(), help="Per-user runtime directory")
    args = parser.parse_args()
    if sys.version_info < (3, 11):
        parser.exit(1, "BeamWeft requires Python 3.11 or newer. Install Python and run the same command again.\n")
    root = args.install_dir.expanduser().resolve()
    try:
        if args.license_status or args.activate:
            if not (root / "launch.py").is_file():
                raise ValueError("Install the toolkit first by running this package with --agent HOST.")
            operation = ["license", "activate", str(args.activate)] if args.activate else ["license", "status"]
            raise SystemExit(subprocess.call([sys.executable, str(root / "launch.py"), *operation]))
        files = payload()
        with install_lock(root):
            record = provision(root, files)
            print(f"Self-test results: {root / 'verification' / 'latest.json'}", flush=True)
            connect(root, files, args.agent)
            if record.get("status") == "connected" and not record.get("license", {}).get("active"):
                print(f'License status: py -3 "{root / "launch.py"}" --license-status')
                print(f'Activate a license: py -3 "{root / "launch.py"}" --activate FILE.beamlicense')
            else:
                print("BeamWeft Agent Toolkit (Open-Source, Apache-2.0) is ready — all deterministic solvers unlocked.")
    except (ValueError, OSError, KeyError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"BeamWeft setup: {exc}\n")


if __name__ == "__main__":
    main()
