"""Evidence layout: find, name and place run directories under `runs/`.

A run lives at `runs/<group>/<run ID>/`; the run ID never changes, only its parent folder. A root without a
`_layout.json` marker is the legacy flat layout, and every function here falls back to it, so a temporary directory
or a worktree `runs/` keeps working unchanged. Standard library only.

This module holds the resolver (`locate`, `relocate`, `resolve_arg`), the creators (`new_run_dir`, `parent_for_new`),
the generated index, and the layout commands (`python -m fleetmesh.run_layout --help`).
"""
import argparse
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import namedtuple
from datetime import datetime, timezone
from pathlib import Path

MARKER = "_layout.json"
INDEX_MD = "INDEX.md"
INDEX_JSON = "index.json"
STAMP = "%Y%m%dT%H%M%SZ"
GENERATED = (MARKER, INDEX_MD, INDEX_JSON)
MANIFEST_SKIP = {MARKER, INDEX_MD, INDEX_JSON, "_migrations", "_env"}

DEFAULT_LAYOUT = {
    "layout": "fleetmesh-runs", "version": 1,
    "fixed_root": ["_layout.json", "INDEX.md", "index.json", "sudo-actions-log.md", "_layout-plan", "_migrations", "_env"],
    "groups": ["foundations/bringup", "foundations/qa", "foundations/link", "foundations/clock", "foundations/profiles",
               "foundations/load", "runtime/method", "runtime/workstation", "runtime/standin", "runtime/boards",
               "policies/harness", "policies/calibration", "policies/heldout", "policies/heldout-repeats",
               "policies/instrumentation", "policies/breadth/*", "policies/failure", "models-workloads", "extensions/*",
               "reproduction", "designs", "notes", "logs", "private", "scratch"],
    "new_run_rules": [
        ["week2-workstation", "runtime/workstation"], ["week2-standin", "runtime/standin"], ["week2-direct", "runtime/boards"],
        ["week3-workstation", "policies/harness"], ["week3-board", "policies/heldout-repeats"],
        ["week3-standin", "policies/heldout-repeats"], ["reproduce", "reproduction"],
        ["d0-", "policies/instrumentation"], ["d3-", "policies/heldout-repeats"], ["d4p0-", "policies/breadth/phase0"],
        ["d4p1-", "policies/breadth/phase1"], ["d4p2-", "policies/breadth/phase2"], ["d4p3-", "policies/breadth/phase3"],
        ["d5-", "policies/failure"], ["e1-", "models-workloads"], ["e2-", "models-workloads"], ["e3-", "models-workloads"],
        ["f1-", "extensions/wifi"], ["f2-", "extensions/tensorrt"], ["f3-", "extensions/maxn"],
        ["f4-", "extensions/coco-strict"], ["f5-", "extensions/thermal"], ["f6-", "extensions/ap-less"],
        ["g4-", "reproduction"]],
    "retiring": ["venv-board-prep", "venv-heldout-prep"],
    "lint_exclude": ["docs/checkpoint-1/*", "docs/week3-heldout-freeze.md", "docs/week3-heldout-implementer-tasks.md",
                     "docs/week3-board-runbook.md", "docs/week3-heldout-runbook.md", "docs/week3-board-results.md",
                     "docs/week3-findings-diagnosis.md", "docs/week3-heldout-results.md",
                     "docs/performance-profiling.md", "docs/decisions-and-talking-points.md", "docs/testbed-setup.md",
                     "tests/*"],
}

# prefix -> kind for INDEX.md (first match wins, so the longer prefixes come first)
KINDS = [
    ("board-bootstrap", "bring-up"), ("board-rounding", "bring-up"), ("upstream-asset-verification", "provenance"),
    ("profile-", "bring-up"), ("workstation-layout", "workstation bring-up"), ("workstation-profile", "workstation bring-up"),
    ("workstation-rounding", "workstation bring-up"), ("workstation-qa", "QA"), ("workstation-smoke", "QA"),
    ("week1-tenda", "link commissioning"), ("week1-direct", "link commissioning"), ("week1-preflight", "link commissioning"),
    ("week1-clock", "clock qualification"), ("week1-cpu-warm", "profiles"), ("week1-jetson-accel", "profiles"),
    ("week1-smoke-xprov", "profiles"), ("week1-load", "load and paired"), ("week1-constrained", "load and paired"),
    ("week1-paired", "load and paired"), ("week2-s0", "spike, package, mutants"), ("week2-t0b", "spike, package, mutants"),
    ("week2-p3", "spike, package, mutants"), ("week2-workstation", "workstation acceptance"), ("week2-standin", "stand-in"),
    ("week2-board", "board acceptance"), ("week2-direct", "board acceptance"), ("week2-plan", "draft"),
    ("week3-workstation", "harness run"), ("week3-standin", "stand-in"), ("week3-board-plan", "calibration chain"),
    ("week3-calibration", "calibration chain"), ("week3-board-deploy", "calibration chain"),
    ("week3-par-rule", "calibration chain"), ("week3-board", "board session"), ("week3-heldout-manifest", "draft"),
    ("week3-heldout", "held-out chain"), ("week3-plan", "draft"), ("master-plan", "draft"), ("agent-files", "draft"),
    ("reproduce", "reproduction"), ("venv-", "virtual environment"), ("sudo-actions-log", "live log"),
    ("d0-", "instrumentation"), ("d3-", "held-out repeat"), ("d4", "breadth"), ("d5-", "failure"),
    ("e1-", "models and workloads"), ("e2-", "models and workloads"), ("e3-", "models and workloads"),
]
DATE_RE = re.compile(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})?Z")
TEXT_SUFFIXES = {".md", ".py", ".txt", ".json", ".ps1", ".toml", ".csv", ".tsv", ".html", ".js", ".sh", ".cfg", ".yml", ".yaml"}

Entry = namedtuple("Entry", "group name path")


class LayoutError(Exception):
    pass


# ---------------------------------------------------------------- the layout marker

def load(root):
    """The layout marker of `root`, or None for the legacy flat root."""
    marker = Path(root) / MARKER
    if not marker.is_file():
        return None
    try:
        layout = json.loads(marker.read_text(encoding="utf-8"))
    except ValueError as error:
        raise LayoutError(f"{marker} is not valid JSON: {error}")
    if layout.get("layout") != "fleetmesh-runs":
        raise LayoutError(f"{marker} is not a fleetmesh runs layout marker")
    return layout


def runs_root_of(path):
    """The nearest parent of `path` (or `path` itself) that holds `_layout.json`; None when there is none."""
    here = Path(os.path.abspath(path))
    for candidate in (here, *here.parents):
        if (candidate / MARKER).is_file():
            return candidate
    return None


def _rules(layout):
    return layout["new_run_rules"] if layout else DEFAULT_LAYOUT["new_run_rules"]


def group_matches(layout, group):
    """True when `group` is one of the layout's group folders (a `*` stands for one folder name)."""
    parts = group.strip("/").split("/")
    for pattern in layout["groups"]:
        wanted = pattern.split("/")
        if len(wanted) == len(parts) and all(fnmatch.fnmatchcase(p, w) for p, w in zip(parts, wanted)):
            return True
    return False


def group_for(name, layout=None):
    """The group folder for a new run named `name`: the first matching `new_run_rules` prefix.
    A rule whose group is empty marks an ambiguous legacy prefix: it refuses, and `--group` must say where the run goes."""
    layout = layout or DEFAULT_LAYOUT
    for prefix, group in _rules(layout):
        if name.startswith(prefix):
            if not group:
                raise LayoutError(f"the prefix {prefix!r} is ambiguous for a new run: pass --group")
            return group
    raise LayoutError(f"no group rule matches {name!r}: pass --group (one of {', '.join(layout['groups'])})")


def _group_dirs(root, layout):
    """Existing group folders under `root`, as paths (wildcard groups expand to the folders present)."""
    found = []
    for pattern in layout["groups"]:
        level = [Path(root)]
        for part in pattern.split("/"):
            nxt = []
            for base in level:
                if "*" in part or "?" in part:
                    if base.is_dir():
                        nxt.extend(sorted(d for d in base.iterdir() if d.is_dir() and fnmatch.fnmatchcase(d.name, part)))
                elif (base / part).is_dir():
                    nxt.append(base / part)
            level = nxt
        found.extend(level)
    return found


def _group_names(layout):
    names = set()
    for pattern in layout["groups"]:
        names.update(p for p in pattern.split("/") if p != "*")
    return names


def _group_tops(layout):
    return {pattern.split("/")[0] for pattern in layout["groups"]}


# ---------------------------------------------------------------- finding a run

_cache = {}
_index_cache = {}


def clear_cache():
    _cache.clear()
    _index_cache.clear()


def _index_entries(root):
    path = Path(root) / INDEX_JSON
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return {}
    key = str(path)
    if _index_cache.get(key, (None,))[0] != stamp:
        try:
            entries = json.loads(path.read_text(encoding="utf-8")).get("entries", {})
        except ValueError:
            entries = {}
        _index_cache[key] = (stamp, entries)
    return _index_cache[key][1]


def locate(root, name, fresh=False):
    """The path of the entry `name` under `root`, or None when it is absent.

    No marker: `root/name` only. With a marker: the group folders, then a valid `index.json` hint, then the flat path
    `root/name` (a partial migration or a stray). An entry found in two places raises LayoutError."""
    root = Path(root)
    key = (str(root), name)
    if not fresh and key in _cache and _cache[key].exists():
        return _cache[key]
    layout = load(root)
    flat = root / name
    if layout is None:
        found = flat if flat.exists() else None
    else:
        hits = [d / name for d in _group_dirs(root, layout) if (d / name).exists()]
        if flat.exists():
            hits.append(flat)
        if len(hits) > 1:
            raise LayoutError(f"{name} exists in more than one place: " + ", ".join(str(h) for h in hits))
        found = hits[0] if hits else None
        if found is None:
            hint = _index_entries(root).get(name)
            if hint:
                candidate = root / hint["path"]
                if candidate.exists() and candidate.name == name:
                    found = candidate
    if found is None:
        _cache.pop(key, None)
        return None
    _cache[key] = found
    return found


def relocate(saved, root, strict_root=False):
    """Map a path recorded before the move to where it is now.

    A path that still exists comes back unchanged (unless `strict_root`, for evidence that must be read from `root`).
    Otherwise the part after the last `runs` component is used (the whole path when there is none): group names are
    skipped and the first component that names an entry is located; the rest is joined to it. A path that names no
    known entry maps to `root/<tail>` when it had a `runs` component, and comes back unchanged otherwise."""
    root = Path(root)
    saved_path = Path(saved)
    if not strict_root and saved_path.exists():
        return saved_path
    parts = [p for p in re.split(r"[\\/]+", str(saved)) if p and not re.fullmatch(r"[A-Za-z]:", p)]
    marks = [i for i, p in enumerate(parts) if p.lower() == "runs"]
    tail = parts[marks[-1] + 1:] if marks else parts
    layout = load(root)
    skip = _group_names(layout) if layout else set()
    for i, part in enumerate(tail):
        if part in skip or part in (".", ".."):
            continue
        hit = locate(root, part)
        if hit is not None:
            return hit.joinpath(*tail[i + 1:])
    return root.joinpath(*tail) if marks and tail else saved_path


def resolve_arg(path, root=None):
    """For command-line inputs: map an old flat path to its current place and say so on stderr.
    When nothing resolves, the path comes back unchanged so the tool fails as it always did."""
    path = Path(path)
    if path.exists():
        return path
    root = Path(root) if root else runs_root_of(path if path.is_absolute() else Path.cwd() / path)
    if root is None:
        return path
    target = relocate(Path(os.path.abspath(path)) if not path.is_absolute() else path, root)
    if target.exists() and str(target) != str(path):
        print(f"note: runs path relocated: {path} -> {target}", file=sys.stderr)
        return target
    return path


# ---------------------------------------------------------------- placing new runs

def parent_for_new(root, prefix, group=None):
    """The folder where a new run with this prefix is created: `root` itself for a flat root."""
    root = Path(root)
    layout = load(root)
    if layout is None:
        if group:
            raise LayoutError("--group needs a grouped runs folder (no _layout.json here)")
        return root
    if group:
        group = group.strip("/\\").replace("\\", "/")
        if not group_matches(layout, group):
            raise LayoutError(f"unknown group {group!r}; the groups are {', '.join(layout['groups'])}")
        return root / group
    return root / group_for(prefix, layout)


def new_run_path(runs_dir, prefix, short=None, group=None, stamp=None):
    """Where `new_run_dir` would create the run, creating nothing. Refuses a name that exists anywhere under the root."""
    runs_dir = Path(runs_dir)
    stamp = stamp or datetime.now(timezone.utc).strftime(STAMP)
    name = f"{prefix}-{short}-{stamp}" if short else f"{prefix}-{stamp}"
    parent = parent_for_new(runs_dir, prefix, group)
    existing = locate(runs_dir, name, fresh=True) if runs_dir.is_dir() else None
    if existing is not None or (parent / name).exists():
        raise LayoutError(f"the run {name} already exists at {existing or parent / name}")
    return parent / name


def new_run_dir(runs_dir, prefix, short=None, group=None):
    """Create `<group>/<prefix>-<short>-<UTC>` (flat when the root has no marker); a new directory for every attempt."""
    path = new_run_path(runs_dir, prefix, short, group)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.mkdir()
    return path


def _group_split(root, layout, parts):
    """How many leading components of `parts` form a group folder (0 for a flat or ungrouped path)."""
    for k in range(len(parts) - 1, 0, -1):
        if group_matches(layout, "/".join(parts[:k])):
            return k
    return 0


def split(root, path):
    """`(group, name, rest)` of a path under `root` (group is "" for a flat entry)."""
    rel = Path(os.path.abspath(path)).relative_to(os.path.abspath(root))
    parts = list(rel.parts)
    layout = load(root)
    k = _group_split(root, layout, parts) if layout else 0
    if k >= len(parts):
        return "/".join(parts), "", ""
    return "/".join(parts[:k]), parts[k], "/".join(parts[k + 1:])


def rel_from_run(root, path):
    """The path relative to the run's parent: `name/rest`, however the run is grouped."""
    _, name, rest = split(root, path)
    return f"{name}/{rest}" if rest else name


def iter_entries(root, prefix=None):
    """Every entry (run directory or loose file) under `root` as `Entry(group, name, path)`, sorted by name.
    Flat leftovers at the root of a grouped tree come with group ""; the fixed root files and group folders do not."""
    root = Path(root)
    layout = load(root)
    found = []
    if layout is None:
        found = [Entry("", p.name, p) for p in root.iterdir()] if root.is_dir() else []
    else:
        for d in _group_dirs(root, layout):
            group = d.relative_to(root).as_posix()
            found.extend(Entry(group, p.name, p) for p in d.iterdir())
        skip = set(layout["fixed_root"]) | _group_tops(layout)
        found.extend(Entry("", p.name, p) for p in root.iterdir() if p.name not in skip)
    return sorted((e for e in found if prefix is None or e.name.startswith(prefix)), key=lambda e: (e.name, e.group))


def iter_runs(root, prefix=None):
    """The paths of every entry under `root` whose name starts with `prefix`."""
    return [e.path for e in iter_entries(root, prefix)]


# ---------------------------------------------------------------- the generated index

def kind_of(name, group=""):
    if group == "logs":
        return "log"
    if group == "notes":
        return "notes"
    for prefix, kind in KINDS:
        if name.startswith(prefix):
            return kind
    return "other"


def date_of(name):
    match = DATE_RE.search(name)
    if not match:
        return "undated"
    y, mo, d, h, mi, s = match.groups()
    return f"{y}-{mo}-{d}T{h}:{mi}" + (f":{s}" if s else "") + "Z"


def status_of(path):
    path = Path(path)
    if not path.is_dir():
        return "-"
    for name, key in (("state.json", "status"), ("summary.json", "pass")):
        file = path / name
        if file.is_file():
            try:
                value = json.loads(file.read_text(encoding="utf-8-sig")).get(key)
            except (ValueError, OSError, AttributeError):
                continue
            if value is None:
                continue
            return value if isinstance(value, str) else ("pass" if value else "fail")
    return "-"


def related_of(entry, names):
    """For a loose file, the run whose ID its name contains (the longest such ID); otherwise `-`."""
    if entry.group not in ("logs", "notes") and entry.path.is_dir():
        return "-"
    hits = [n for n in names if n != entry.name and n in entry.name]
    return max(hits, key=len) if hits else "-"


def tracked_files(repo):
    """Tracked files of the repository at `repo` (via git), or [] when there is no repository."""
    repo = Path(repo)
    if not (repo / ".git").exists():
        return []
    try:
        out = subprocess.run(["git", "-C", str(repo), "ls-files", "-z"], capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return []
    return sorted(repo / name for name in out.decode("utf-8", "replace").split("\0") if name)


def read_small_text(path):
    path = Path(path)
    if path.suffix.lower() not in TEXT_SUFFIXES:
        return None
    try:
        if path.stat().st_size > 2_000_000:
            return None
        return path.read_bytes().decode("utf-8", "ignore")
    except OSError:
        return None


def citations(names, files, repo):
    """`name -> sorted list of files` that name the entry (a bare ID or a `runs/` path to it)."""
    if not names:
        return {}
    ordered = sorted(names, key=len, reverse=True)
    pattern = re.compile(r"(?<![\w.-])(" + "|".join(re.escape(n) for n in ordered) + r")(?![\w-])")
    cited = {}
    for file in files:
        text = read_small_text(file)
        if text is None:
            continue
        label = Path(file).relative_to(repo).as_posix() if repo else str(file)
        for name in set(pattern.findall(text)):
            cited.setdefault(name, set()).add(label)
    return {name: sorted(labels) for name, labels in cited.items()}


def build_index(root, files=(), repo=None, layout=None):
    """`(INDEX.md text, index.json text)` for the tree; deterministic (sorted, no timestamp)."""
    root = Path(root)
    layout = layout or load(root)
    entries = [e for e in iter_entries(root)]
    names = {e.name for e in entries}
    cited = citations(names, files, repo)
    external = (layout or {}).get("external_consumers", {})
    rows = []
    data = {}
    for e in entries:
        path = f"{e.group}/{e.name}" if e.group else e.name
        item = {"path": path, "group": e.group or "(root)", "kind": kind_of(e.name, e.group), "date": date_of(e.name),
                "status": status_of(e.path), "related": related_of(e, names)}
        data[e.name] = item
        by = sorted(set(cited.get(e.name, [])) | set(external.get(e.name, [])))
        rows.append((item, e.name, by))
    index_json = json.dumps({"version": 1, "entries": dict(sorted(data.items()))}, indent=1) + "\n"
    out = ["# Evidence index", "",
           "Generated by `python -m fleetmesh.run_layout index`; do not edit. Each run lives at "
           "`runs/<group>/<run ID>/`. Run IDs never change.", ""]
    for group in sorted({row[0]["group"] for row in rows}):
        out += [f"## {group}", "", "| Name | Date (UTC) | Kind | Status | Related run | Cited by |", "| --- | --- | --- | --- | --- | --- |"]
        for item, name, by in sorted((r for r in rows if r[0]["group"] == group), key=lambda r: r[1]):
            out.append(f"| {name} | {item['date']} | {item['kind']} | {item['status']} | {item['related']} | "
                       f"{', '.join(by) if by else '-'} |")
        out.append("")
    return "\n".join(out), index_json


def write_index(root, repo=None):
    root = Path(root)
    repo = repo if repo is not None else default_repo(root)
    files = tracked_files(repo) if repo else []
    md, js = build_index(root, files, repo)
    (root / INDEX_MD).write_text(md, encoding="utf-8", newline="\n")
    (root / INDEX_JSON).write_text(js, encoding="utf-8", newline="\n")
    clear_cache()
    return md, js


def index_names(md):
    return [line.split("|")[1].strip() for line in md.splitlines()
            if line.startswith("| ") and not line.startswith("| Name") and not line.startswith("| ---")]


def index_stale(root):
    """Problems with the stored index: it is missing, or its entries differ from the tree. The citation column is
    not compared, since tracked files change without any run changing."""
    root = Path(root)
    problems = []
    md_path, js_path = root / INDEX_MD, root / INDEX_JSON
    if not md_path.is_file() or not js_path.is_file():
        return [f"{INDEX_MD} or {INDEX_JSON} is missing"]
    md, js = build_index(root)
    if js_path.read_text(encoding="utf-8") != js:
        problems.append(f"{INDEX_JSON} is out of date")
    if index_names(md_path.read_text(encoding="utf-8")) != index_names(md):
        problems.append(f"{INDEX_MD} is out of date")
    return problems


def default_repo(root):
    parent = Path(root).resolve().parent
    return parent if (parent / ".git").exists() else None


def default_root():
    here = Path(__file__).resolve().parents[1]
    sibling = here.parent / "fleetmesh" / "runs"
    return sibling if sibling.exists() else here / "runs"


# ---------------------------------------------------------------- lint

def lint(root, repo=None):
    """Problems: strays at the root, unknown groups, duplicate IDs, a stale index, and flat paths to moved entries
    in tracked docs that are not on the layout's exclusion list."""
    root = Path(root)
    layout = load(root)
    if layout is None:
        return [f"{root} has no {MARKER}"]
    problems = []
    skip = set(layout["fixed_root"]) | _group_tops(layout) | set(layout.get("retiring", []))
    for p in sorted(root.iterdir()):
        if p.name not in skip:
            problems.append(f"stray at the root: {p.name}")
    seen = {}
    for e in iter_entries(root):
        seen.setdefault(e.name, []).append(e.path)
    for name, paths in sorted(seen.items()):
        if len(paths) > 1:
            problems.append(f"duplicate entry {name}: " + ", ".join(str(p) for p in paths))
    for top in sorted(_group_tops(layout)):
        problems += unknown_groups(root, layout, root / top)
    problems += index_stale(root)
    repo = repo if repo is not None else default_repo(root)
    if repo:
        problems += flat_citations(root, repo, layout)
    return problems


def is_container(layout, rel):
    """True when `rel` is a proper prefix of a group (a folder that only holds groups, such as `foundations`)."""
    parts = rel.split("/")
    for pattern in layout["groups"]:
        wanted = pattern.split("/")
        if len(wanted) > len(parts) and all(fnmatch.fnmatchcase(p, w) for p, w in zip(parts, wanted)):
            return True
    return False


def unknown_groups(root, layout, base):
    """Folders under a group container that are neither a group nor a container of groups."""
    rel = base.relative_to(root).as_posix()
    if not is_container(layout, rel) or not base.is_dir():
        return []
    problems = []
    for child in sorted(base.iterdir()):
        if not child.is_dir():
            problems.append(f"loose file in a group container: {child.relative_to(root).as_posix()}")
            continue
        child_rel = child.relative_to(root).as_posix()
        if group_matches(layout, child_rel):
            continue
        if is_container(layout, child_rel):
            problems += unknown_groups(root, layout, child)
        else:
            problems.append(f"unknown group: {child_rel}")
    return problems


def flat_citations(root, repo, layout):
    moved = {e.name: e.group for e in iter_entries(root) if e.group}
    if not moved:
        return []
    exclude = layout.get("lint_exclude", [])
    ordered = sorted(moved, key=len, reverse=True)
    pattern = re.compile(r"(?:fleetmesh/|\$RUNS/|\\\$RUNS\\)?runs[/\\](" + "|".join(re.escape(n) for n in ordered) + r")(?![\w-])")
    problems = []
    for file in tracked_files(repo):
        label = file.relative_to(repo).as_posix()
        if any(fnmatch.fnmatchcase(label, pat) for pat in exclude):
            continue
        text = read_small_text(file)
        if text is None:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            for match in pattern.finditer(line):
                problems.append(f"{label}:{number}: flat path to a moved entry: runs/{match.group(1)} (now {moved[match.group(1)]}/)")
    return problems


# ---------------------------------------------------------------- manifest

def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def manifest_rows(root):
    """One row per file under `root` (the generated and admin files excluded):
    entry, parent folder, path inside the entry, size, mtime_ns, sha256."""
    root = Path(root)
    layout = load(root)
    rows = []
    for current, dirs, files in os.walk(root):
        here = Path(current)
        if here == root:
            dirs[:] = sorted(d for d in dirs if d not in MANIFEST_SKIP)
            files = [f for f in files if f not in MANIFEST_SKIP]
        else:
            dirs.sort()
        for name in sorted(files):
            path = here / name
            parts = list(path.relative_to(root).parts)
            k = _group_split(root, layout, parts) if layout else 0
            if k >= len(parts):
                k = 0
            stat = path.stat()
            rows.append(("/".join(parts[:k]), parts[k], "/".join(parts[k + 1:]) if len(parts) > k + 1 else "",
                         stat.st_size, stat.st_mtime_ns, sha256_file(path)))
    return sorted(rows, key=lambda r: (r[1], r[2]))


def write_manifest(root, out):
    rows = manifest_rows(root)
    with open(out, "w", encoding="utf-8", newline="") as handle:
        handle.write("parent\tentry\trel\tsize\tmtime_ns\tsha256\n")
        for row in rows:
            handle.write("\t".join(str(c) for c in row) + "\n")
    return len(rows)


def read_manifest_file(path):
    with open(path, encoding="utf-8", newline="") as handle:
        return [tuple(line.rstrip("\n").split("\t")) for line in handle][1:]


def diff_manifests(a, b, ignore_parent=False):
    """Differences between two manifest files, as a list of text lines (empty when they match)."""
    cut = (lambda r: r[1:]) if ignore_parent else (lambda r: r)
    left, right = {cut(r) for r in read_manifest_file(a)}, {cut(r) for r in read_manifest_file(b)}
    return [f"only in {a}: {r}" for r in sorted(left - right)] + [f"only in {b}: {r}" for r in sorted(right - left)]


# ---------------------------------------------------------------- command line

def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m fleetmesh.run_layout", description=__doc__.split("\n")[0])
    parser.add_argument("--root", type=Path, default=None, help="the runs folder (default: the main checkout's runs/)")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", type=Path, default=argparse.SUPPRESS, help="the runs folder (also accepted before the command)")
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name, help_text):
        return commands.add_parser(name, parents=[common], help=help_text)

    p = add("locate", "print where an entry lives now")
    p.add_argument("name")
    p = add("index", "regenerate INDEX.md and index.json")
    p.add_argument("--check", action="store_true", help="fail when the index is out of date; write nothing")
    p.add_argument("--repo", type=Path, default=None, help="the repository whose tracked files are scanned for citations")
    p = add("lint", "report strays, unknown groups, duplicates, a stale index and flat paths in tracked docs")
    p.add_argument("--repo", type=Path, default=None)
    p = add("manifest", "write every file's entry, path, size, mtime_ns and sha256")
    p.add_argument("--out", type=Path, required=True)
    p = add("manifest-diff", "compare two manifests")
    p.add_argument("a", type=Path)
    p.add_argument("b", type=Path)
    p.add_argument("--ignore-parent", action="store_true")
    args = parser.parse_args(argv)
    root = (args.root or default_root()).resolve()
    try:
        return run_command(args, root)
    except LayoutError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


def run_command(args, root):
    cmd = args.command
    if cmd == "locate":
        found = locate(root, args.name)
        print(found if found else f"{args.name}: not found under {root}")
        return 0 if found else 1
    if cmd == "index":
        if args.check:
            problems = index_stale(root)
            print("\n".join(problems) if problems else "index is current")
            return 1 if problems else 0
        repo = args.repo if args.repo is not None else None
        write_index(root, repo)
        print(f"wrote {root / INDEX_MD} and {root / INDEX_JSON}")
        return 0
    if cmd == "lint":
        problems = lint(root, args.repo)
        print("\n".join(problems) if problems else "lint: no problems")
        return 1 if problems else 0
    if cmd == "manifest":
        print(f"wrote {write_manifest(root, args.out)} rows to {args.out}")
        return 0
    if cmd == "manifest-diff":
        lines = diff_manifests(args.a, args.b, args.ignore_parent)
        print("\n".join(lines) if lines else "manifests match")
        return 1 if lines else 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
