"""The agent skill in plugins/odezoo: manifests, portability, and that everything the skill names
exists (odezoo objects, repository links, model ids, CLI commands and options)."""

import argparse
import importlib
import itertools
import json
import re
from pathlib import Path

import odezoo

ROOT = Path(__file__).resolve().parents[1]
REPO = "odezoo"
OWNER = "ComputationalPhysiology"
SKILL_NAME = "odezoo-models"
IMPORT_NAME = "odezoo"
CLI_PROG = "odezoo"
CLI_PARSER = "odezoo.cli:build_parser"
FORBIDDEN_TOOL_NAMES = ("AskUserQuestion", "TodoWrite", "Skill tool", "Agent tool", "subagent_type")
MARKETPLACE = ROOT / ".claude-plugin" / "marketplace.json"


def _marketplace() -> dict:
    return json.loads(MARKETPLACE.read_text(encoding="utf-8"))


def _plugin_dir() -> Path:
    (entry,) = _marketplace()["plugins"]
    return (ROOT / entry["source"]).resolve()


def _skill_dir() -> Path:
    return _plugin_dir() / "skills" / SKILL_NAME


def _skill_files() -> list[Path]:
    return sorted(_skill_dir().glob("*.md"))


def _skill_text() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in _skill_files())


def _code_spans(text: str) -> list[str]:
    """Fenced code blocks and inline code: where the skill names API, commands and paths."""
    blocks = re.findall(r"```[^\n]*\n(.*?)```", text, flags=re.S)
    without_blocks = re.sub(r"```.*?```", "", text, flags=re.S)
    return blocks + re.findall(r"`([^`\n]+)`", without_blocks)


def _frontmatter(text: str) -> dict[str, str]:
    assert text.startswith("---\n"), "SKILL.md must start with YAML frontmatter"
    block = text.split("---\n", 2)[1]
    out = {}
    for line in block.splitlines():
        if line.strip():
            key, _, value = line.partition(":")
            out[key.strip()] = value.strip()
    return out


def test_marketplace_manifest():
    data = _marketplace()
    assert data["name"] == REPO
    assert data["owner"]["name"]
    (entry,) = data["plugins"]
    assert entry["name"] == REPO
    assert entry["source"] == f"./plugins/{REPO}"
    assert (_plugin_dir() / ".claude-plugin" / "plugin.json").is_file()


def test_plugin_manifest_has_no_version():
    """Without a version, plugin installs follow the repository's commits; a version would hold
    users on it until someone remembers to change it at release."""
    plugin = json.loads(
        (_plugin_dir() / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
    )
    assert plugin["name"] == REPO
    assert "version" not in plugin
    (entry,) = _marketplace()["plugins"]
    assert "version" not in entry


def test_skill_frontmatter_is_portable_and_small():
    text = (_skill_dir() / "SKILL.md").read_text(encoding="utf-8")
    meta = _frontmatter(text)
    assert set(meta) <= {"name", "description", "license", "metadata"}, set(meta)
    assert meta["name"] == SKILL_NAME
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", meta["name"]) and len(meta["name"]) <= 64
    assert 0 < len(meta["description"]) <= 1024
    assert len(text.splitlines()) < 500
    assert (_skill_dir() / "gotchas.md").is_file()


def test_skill_portable_wording():
    text = _skill_text()
    hits = [name for name in FORBIDDEN_TOOL_NAMES if name in text]
    assert not hits, f"agent-specific tool names in the skill: {hits}"


def test_skill_relative_links_resolve():
    for path in _skill_files():
        for target in re.findall(r"\]\(([^)\s#]+)(?:#[^)]*)?\)", path.read_text(encoding="utf-8")):
            if re.match(r"[a-z]+:", target):
                continue
            assert (path.parent / target).exists(), f"{path.name}: broken link {target}"


def test_skill_repo_links_exist():
    """Every link to a file in this repository on GitHub points to a file that exists."""
    pattern = rf"github\.com/{OWNER}/{REPO}/(?:blob|tree)/main/([^)\s>#`]+)"
    paths = set(re.findall(pattern, _skill_text()))
    missing = sorted(p for p in paths if not (ROOT / p.rstrip("/")).exists())
    assert not missing, f"links to files that do not exist: {missing}"


def _resolve(dotted: str) -> None:
    parts = dotted.split(".")
    for i in range(len(parts), 0, -1):
        try:
            obj = importlib.import_module(".".join(parts[:i]))
        except ImportError:
            continue
        for attr in parts[i:]:
            obj = getattr(obj, attr)
        return
    raise ImportError(dotted)


def test_skill_package_names_resolve():
    pattern = rf"(?<![\w/.-])({IMPORT_NAME}(?:\.[A-Za-z_]\w*)+)"
    names = {n for span in _code_spans(_skill_text()) for n in re.findall(pattern, span)}
    assert names, f"the skill should name {IMPORT_NAME} objects"
    bad = []
    for name in sorted(names):
        try:
            _resolve(name)
        except (ImportError, AttributeError):
            bad.append(name)
    assert not bad, f"unknown {IMPORT_NAME} names: {bad}"


# A model id as the skill writes it in prose and tables: a name with a year, and an optional
# cell-type suffix or `*` for a family (`tentusscher_2006_epi`, `sakmann_2000_*`).
YEAR_ID = re.compile(r"\b[a-z][a-z_]*_(?:19|20)\d\d(?:_\*|_[a-z]+\b)?")


def test_skill_model_ids_exist():
    """Every model id the skill passes to `odezoo info`/`fetch`, or to `get`/`model`, or names in
    inline code, is in the bundled registry, and every version it pins exists."""
    known = {m.id: m for m in odezoo.models()}
    text = _skill_text()
    ids = set()
    pins = []
    for args in _invocations(text):
        if args and args[0] in {"info", "fetch"}:
            ids |= set(itertools.takewhile(lambda a: not a.startswith("-"), args[1:]))
            if args[0] == "fetch" and "--version" in args[:-1]:
                pins.append((args[1], args[args.index("--version") + 1]))
    ids = {i for i in ids if re.fullmatch(r"[a-z][a-z0-9_]+", i)}
    ids |= set(re.findall(r"odezoo\.(?:get|model)\(\"([a-z][a-z0-9_]+)\"", text))
    assert ids, "the skill should name example model ids"
    families = set()
    for span in _code_spans(text):
        for name in YEAR_ID.findall(span):
            (families if name.endswith("*") else ids).add(name.rstrip("*").rstrip("_"))
    missing = sorted(ids - set(known) - {m.family for m in known.values() if m.family})
    missing += sorted(f"{f}_*" for f in families if not any(k.startswith(f + "_") for k in known))
    assert not missing, f"model ids not in the registry: {missing}"
    pins += re.findall(r"odezoo\.get\(\"([a-z][a-z0-9_]+)\"[^)]*version=\"([^\"]+)\"", text)
    assert pins, "the skill should pin a version"
    for model_id, version in pins:
        assert version in {v.id for v in known[model_id].versions}, (model_id, version)


def _cli_root() -> argparse.ArgumentParser:
    module, _, attr = CLI_PARSER.partition(":")
    return getattr(importlib.import_module(module), attr)()


def _invocations(text: str) -> list[list[str]]:
    """Token lists after the program name, where the program is the command being run: at the
    start of a line, after a shell separator, or after `python -m`. A nested `$(...)` ends the
    outer call; it is read as a call of its own."""
    start = r"(?:^|&&|\|\||[;|(]|\$\(|python3? -m)\s*"
    out = []
    for span in _code_spans(text):
        for line in span.splitlines():
            line = line.split(" #", 1)[0].strip()
            for m in re.finditer(rf"{start}{re.escape(CLI_PROG)}((?:[ \t]+[^\s;&|()]+)*)", line):
                out.append(m.group(1).split())
    return out


def _subcommands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def _options(parser: argparse.ArgumentParser) -> dict[str, argparse.Action]:
    return {o: a for a in parser._actions for o in a.option_strings}


def _positionals(parser: argparse.ArgumentParser) -> list[argparse.Action]:
    return [
        a
        for a in parser._actions
        if not a.option_strings and not isinstance(a, argparse._SubParsersAction)
    ]


def test_skill_cli_invocations_exist():
    """Every command, option and positional value with fixed choices (such as the field of
    `odezoo values`) that the skill runs exists."""
    root = _cli_root()
    calls = _invocations(_skill_text())
    assert calls, f"the skill should show {CLI_PROG} commands"
    bad = []
    for tokens in calls:
        parser = root
        positionals = _positionals(parser)
        skip_value = False
        for tok in tokens:
            if skip_value:
                skip_value = False
                continue
            if tok.startswith("<") or tok in {"...", "…"}:
                if positionals and positionals[0].nargs is None:
                    positionals.pop(0)
                continue
            if tok.startswith("-"):
                opt = tok.split("=", 1)[0]
                action = _options(parser).get(opt)
                if action is None:
                    bad.append(f"{' '.join(tokens)}: {opt}")
                elif action.nargs != 0 and "=" not in tok:
                    skip_value = True
                continue
            subcommands = _subcommands(parser)
            if not subcommands:
                # A positional argument of a command: check it against fixed choices.
                if positionals:
                    action = positionals[0]
                    if action.choices is not None and tok not in action.choices:
                        bad.append(f"{' '.join(tokens)}: {tok} is not one of {action.choices}")
                    if action.nargs is None:
                        positionals.pop(0)
                continue
            if tok not in subcommands:
                bad.append(f"{' '.join(tokens)}: no subcommand {tok}")
                break
            parser = subcommands[tok]
            positionals = _positionals(parser)
    assert not bad, f"unknown CLI commands/options: {bad}"
