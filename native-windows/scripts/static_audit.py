"""Source-only inspection. Never builds or executes either application's code."""
from __future__ import annotations
import ast
import hashlib
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
MACOS = ROOT.parent / "native-macos"


def inspect() -> dict:
    errors: list[str] = []
    notes: list[str] = []
    py_count = 0
    for file in (ROOT / "runtime").rglob("*.py"):
        if any(part in {".python", ".venv", "__pycache__"} for part in file.parts):
            continue
        try:
            ast.parse(file.read_bytes(), filename=str(file))
            py_count += 1
        except SyntaxError as exc:
            errors.append(f"Python syntax: {file.relative_to(ROOT)}:{exc.lineno}: {exc.msg}")
    xml_files = list((ROOT / "src").rglob("*.axaml")) + list((ROOT / "src").rglob("*.csproj")) + list((ROOT / "src").rglob("*.manifest"))
    for file in xml_files:
        try:
            ET.parse(file)
        except ET.ParseError as exc:
            errors.append(f"XML syntax: {file.relative_to(ROOT)}: {exc}")
    snapshot = ROOT / "docs/06-qa/macos-source-sha256.json"
    preserved = 0
    if MACOS.exists():
        for relative, expected in json.loads(snapshot.read_text()).items():
            file = MACOS / relative
            if not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest() != expected:
                errors.append(f"macOS source changed: {relative}")
            else:
                preserved += 1
    else:
        notes.append("macOS source absent: integrity comparison requires the original workspace.")
    # Compare the active engine/agent resource trees without importing application code.
    source_runtime = MACOS / "school week programm"
    runtime_compared = 0
    if source_runtime.is_dir():
        for folder in ("src", "scripts", "agent_skills"):
            for original in (source_runtime / folder).rglob("*"):
                if not original.is_file() or original.name == ".DS_Store" or "__pycache__" in original.parts or original.suffix in {".pyc", ".pyo"}:
                    continue
                relative = original.relative_to(source_runtime)
                if not (ROOT / "runtime" / relative).is_file():
                    errors.append(f"Missing original runtime resource: {relative}")
                runtime_compared += 1
    if not (ROOT / "runtime/agent.md").is_file():
        errors.append("Missing bundled agent.md")
    skill_count = len(list((ROOT / "runtime/agent_skills").rglob("*.md")))
    cs_files = list((ROOT / "src").rglob("*.cs"))
    for file in cs_files:
        text = file.read_text()
        if re.search(r"throw\s+new\s+NotImplementedException|TODO|PLACEHOLDER", text):
            errors.append(f"Unfinished implementation: {file.relative_to(ROOT)}")
        if len(text.splitlines()) > 1000:
            errors.append(f"File exceeds modularity limit: {file.relative_to(ROOT)}")
    # Optional parser is a syntax check, not Roslyn compilation or a runtime test.
    cs_parsed = 0
    try:
        import tree_sitter
        import tree_sitter_c_sharp
        parser = tree_sitter.Parser(tree_sitter.Language(tree_sitter_c_sharp.language()))
        for file in cs_files:
            tree = parser.parse(file.read_bytes())
            if tree.root_node.has_error:
                pending = [tree.root_node]
                while pending:
                    node = pending.pop()
                    if node.type == "ERROR" or node.is_missing:
                        errors.append(f"C# syntax: {file.relative_to(ROOT)}:{node.start_point.row + 1} {node.type}")
                    else:
                        pending.extend(reversed(node.children))
            cs_parsed += 1
    except ImportError:
        notes.append("C# parser unavailable: no C# syntax result claimed.")
    commands: dict[str, set[str]] = {}
    for channel, script in (("control", "timetable_agent_control.py"), ("codex", "timetable_codex_cli.py")):
        commands[channel] = set()
        tree = ast.parse((ROOT / "runtime/scripts" / script).read_bytes())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_argument":
                for keyword in node.keywords:
                    if keyword.arg == "choices":
                        commands[channel].update(ast.literal_eval(keyword.value))
    commands["bridge"] = set()
    bridge_tree = ast.parse((ROOT / "runtime/scripts/windows_bridge.py").read_bytes())
    for node in ast.walk(bridge_tree):
        if (isinstance(node, ast.Compare) and isinstance(node.left, ast.Name)
                and node.left.id == "command" and len(node.ops) == 1
                and isinstance(node.ops[0], ast.Eq) and isinstance(node.comparators[0], ast.Constant)
                and isinstance(node.comparators[0].value, str)):
            commands["bridge"].add(node.comparators[0].value)
    command_calls = 0
    for file in cs_files:
        for method, command in re.findall(r'\b(ControlAsync|CodexAsync|BridgeAsync|Command)\(\s*"([a-z][a-z-]+)"', file.read_text()):
            channel = {"CodexAsync": "codex", "BridgeAsync": "bridge"}.get(method, "control")
            command_calls += 1
            if command not in commands[channel]:
                errors.append(f"Unknown literal command: {file.relative_to(ROOT)} {method}({command})")
    for name in ("school_data.json", "app_data.sqlite3", "assistant_history.json", "telegram_conversations.json", ".env"):
        if (ROOT / "runtime" / name).exists():
            errors.append(f"User state must not be shipped: runtime/{name}")
    return {"kind": "source-only", "build_executed": False, "application_tests_executed": False,
            "python_files_parsed": py_count, "xml_files_parsed": len(xml_files),
            "csharp_files": len(cs_files), "csharp_files_syntax_parsed": cs_parsed,
            "literal_command_calls_checked": command_calls,
            "original_runtime_resources_compared": runtime_compared,
            "bundled_agent_skill_files": skill_count,
            "macos_files_unchanged": preserved, "errors": errors, "notes": notes}


if __name__ == "__main__":
    report = inspect()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if "--save" in sys.argv:
        (ROOT / "docs/06-qa/static-audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    raise SystemExit(1 if report["errors"] else 0)
