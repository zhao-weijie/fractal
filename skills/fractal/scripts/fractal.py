#!/usr/bin/env python3
"""
fractal.py — Recursive predicate tree for goal decomposition.

Single JSON file per tree. Seven operations. File-locked for parallel safety.
Zero dependencies beyond Python 3.8+ stdlib.

Usage:
    fractal.py init <tree-name> <predicate> [--max-depth N]
    fractal.py read [tree-name]
    fractal.py add <parent-id> <predicate> [--risk N]
    fractal.py update <node-id> [--status S] [--conclusion T] [--context T] [--risk N] [--predicate T]
    fractal.py prune <node-id> <reason>
    fractal.py reset <node-id> [--deep]
    fractal.py unlock [tree-name]

Tree name auto-resolved when only one tree exists.
All output is JSON to stdout. Errors to stderr with non-zero exit.
State lives in .fractal/<tree-name>.json relative to cwd.
"""

import sys
import os
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def _find_fractal_dir():
    """Locate .fractal/ dir: $FRACTAL_ROOT > git root > cwd."""
    env = os.environ.get("FRACTAL_ROOT")
    if env:
        return Path(env) / ".fractal"
    try:
        root = subprocess.check_output(
            ["git", "rev-parse", "--show-toplevel"],
            stderr=subprocess.DEVNULL, text=True
        ).strip()
        return Path(root) / ".fractal"
    except (subprocess.CalledProcessError, FileNotFoundError):
        pass
    return Path(".fractal")


FRACTAL_DIR = _find_fractal_dir()
LOCK_TIMEOUT_SEC = 5


def fail(msg):
    print(json.dumps({"error": msg}), file=sys.stderr)
    sys.exit(1)


def ok(data):
    print(json.dumps(data, indent=2))
    sys.exit(0)


def tree_path(name):
    return FRACTAL_DIR / f"{name}.json"


def lock_path(name):
    return FRACTAL_DIR / f".{name}.lock"


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def next_id(nodes):
    if not nodes:
        return "n_001"
    max_num = max(int(k.split("_")[1]) for k in nodes)
    return f"n_{max_num + 1:03d}"


def _current_path():
    return FRACTAL_DIR / ".current"


def _set_current(name):
    try:
        _current_path().write_text(name)
    except OSError:
        pass


_tree_override = None  # Set by --tree flag in main()


def resolve_tree(explicit=None):
    if explicit:
        return explicit
    if _tree_override:
        return _tree_override
    if not FRACTAL_DIR.exists():
        fail("No .fractal/ directory. Run 'fractal.py init' first.")
    trees = [f.stem for f in FRACTAL_DIR.glob("*.json")]
    if len(trees) == 0:
        fail("No trees found.")
    if len(trees) == 1:
        return trees[0]
    # Multiple trees — check .current marker
    try:
        current = _current_path().read_text().strip()
        if current in trees:
            return current
    except OSError:
        pass
    ok({"trees": trees, "hint": "Multiple trees. Pass --tree <name> or read a specific tree first."})


class LockedTree:
    """File-lock using a separate .lock file. Non-blocking with timeout."""

    def __init__(self, name, readonly=False):
        self.name = name
        self.data_path = tree_path(name)
        self.lock_file = lock_path(name)
        self.readonly = readonly
        self._lock_fh = None
        self.data = None

    def __enter__(self):
        # Acquire lock on separate lockfile (non-blocking with retries)
        self._lock_fh = open(self.lock_file, "w")
        self._acquire_lock()
        # Read data from the actual file
        with open(self.data_path, "r") as f:
            self.data = json.load(f)
        return self.data

    def __exit__(self, et, ev, tb):
        try:
            if not self.readonly and et is None:
                self.data["last_modified"] = now_iso()
                # Write to temp file, then rename for atomicity
                tmp = self.data_path.with_suffix(".tmp")
                with open(tmp, "w") as f:
                    json.dump(self.data, f, indent=2)
                    f.flush()
                    os.fsync(f.fileno())
                # On Windows, need to remove target first
                if os.name == "nt" and self.data_path.exists():
                    self.data_path.unlink()
                tmp.rename(self.data_path)
        finally:
            self._release_lock()
            self._lock_fh.close()
            # Clean up lockfile (best-effort)
            try:
                self.lock_file.unlink()
            except OSError:
                pass
        return False

    def _acquire_lock(self):
        import time
        deadline = time.monotonic() + LOCK_TIMEOUT_SEC
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(self._lock_fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self._lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except (OSError, IOError):
                if time.monotonic() >= deadline:
                    fail(
                        f"Tree '{self.name}' is locked by another process. "
                        f"If this is stale (e.g. a crashed session), run: "
                        f"fractal.py unlock {self.name}"
                    )
                time.sleep(0.2)

    def _release_lock(self):
        try:
            if os.name == "nt":
                import msvcrt
                self._lock_fh.seek(0)
                msvcrt.locking(self._lock_fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._lock_fh.fileno(), fcntl.LOCK_UN)
        except (OSError, IOError):
            pass


def extract_flags(args, flag_defaults):
    values, remaining = {}, []
    i = 0
    while i < len(args):
        if args[i] in flag_defaults and i + 1 < len(args):
            values[args[i].lstrip("-")] = args[i + 1]
            i += 2
        else:
            remaining.append(args[i])
            i += 1
    for flag, default in flag_defaults.items():
        key = flag.lstrip("-")
        if key not in values:
            values[key] = default
    return values, remaining


# --- Commands ---

def cmd_init(args):
    if len(args) < 2:
        fail("Usage: init <tree-name> <predicate> [--max-depth N]")
    name = args[0]
    flags, remaining = extract_flags(args[1:], {"--max-depth": None})
    predicate = " ".join(remaining)
    if not predicate:
        fail("Predicate cannot be empty")
    FRACTAL_DIR.mkdir(exist_ok=True)
    path = tree_path(name)
    if path.exists():
        fail(f"Tree '{name}' already exists")
    tree = {
        "version": 2,
        "created": now_iso(),
        "last_modified": now_iso(),
        "root": "n_001",
        "max_depth": int(flags["max-depth"]) if flags["max-depth"] else None,
        "nodes": {
            "n_001": {
                "predicate": predicate,
                "status": "pending",
                "parent": None,
                "children": [],
                "risk": 1.0,
                "context": "",
                "conclusion": None,
            }
        },
    }
    with open(path, "w") as f:
        json.dump(tree, f, indent=2)
    _set_current(name)
    ok({"created": name, "root": "n_001", "predicate": predicate,
         "max_depth": tree["max_depth"]})


def cmd_read(args):
    name = resolve_tree(args[0] if args else None)
    path = tree_path(name)
    if not path.exists():
        fail(f"Tree '{name}' not found")
    with LockedTree(name, readonly=True) as data:
        nodes = data["nodes"]
        stats = {s: sum(1 for n in nodes.values() if n["status"] == s)
                 for s in ("pending", "resolved", "pruned")}
        stats["total"] = len(nodes)
        _set_current(name)
        print(json.dumps({**data, "_stats": stats, "_name": name}, indent=2))


def cmd_add(args):
    if len(args) < 2:
        fail("Usage: add <parent-id> <predicate> [--risk N]")
    parent_id = args[0]
    flags, remaining = extract_flags(args[1:], {"--risk": "0.5"})
    predicate = " ".join(remaining)
    if not predicate:
        fail("Predicate cannot be empty")
    name = resolve_tree()
    path = tree_path(name)
    if not path.exists():
        fail(f"Tree '{name}' not found")
    with LockedTree(name) as data:
        nodes = data["nodes"]
        if parent_id not in nodes:
            fail(f"Parent '{parent_id}' not found")
        if nodes[parent_id]["status"] == "pruned":
            fail(f"Cannot add to pruned node")
        # Enforce max depth
        max_depth = data.get("max_depth")
        if max_depth is not None:
            depth = 1
            nid = parent_id
            while nodes[nid]["parent"] is not None:
                depth += 1
                nid = nodes[nid]["parent"]
            if depth >= max_depth:
                fail(f"Max depth {max_depth} reached. This node is at depth {depth} — resolve it directly instead of decomposing further.")
        new_id = next_id(nodes)
        nodes[new_id] = {
            "predicate": predicate,
            "status": "pending",
            "parent": parent_id,
            "children": [],
            "risk": max(0.0, min(1.0, float(flags["risk"]))),
            "context": "",
            "conclusion": None,
        }
        nodes[parent_id]["children"].append(new_id)
    ok({"added": new_id, "parent": parent_id, "predicate": predicate})


def cmd_update(args):
    if len(args) < 2:
        fail("Usage: update <node-id> [--status S] [--conclusion T] [--context T] [--risk N] [--predicate T]")
    node_id = args[0]
    flags, _ = extract_flags(args[1:], {
        "--status": None, "--conclusion": None, "--context": None,
        "--risk": None, "--predicate": None
    })
    updates = {k: v for k, v in flags.items() if v is not None}
    if not updates:
        fail("No updates provided")
    name = resolve_tree()
    path = tree_path(name)
    if not path.exists():
        fail(f"Tree '{name}' not found")
    with LockedTree(name) as data:
        nodes = data["nodes"]
        if node_id not in nodes:
            fail(f"Node '{node_id}' not found")
        node = nodes[node_id]
        if node["status"] == "pruned":
            fail("Cannot modify pruned node")
        if updates.get("status") == "resolved":
            conc = updates.get("conclusion") or node.get("conclusion")
            if not conc:
                fail("Cannot resolve without --conclusion")
            pending = [c for c in node["children"] if nodes[c]["status"] == "pending"]
            if pending:
                fail(f"Has pending children: {pending}")
        if updates.get("status") == "pruned":
            fail("Use 'prune' command instead")
        # If predicate is changing, reset all descendants to pending
        if "predicate" in updates:
            invalidated = []
            def _invalidate(nid):
                for cid in nodes[nid]["children"]:
                    if nodes[cid]["status"] != "pruned":
                        nodes[cid]["status"] = "pending"
                        nodes[cid]["conclusion"] = None
                        invalidated.append(cid)
                    _invalidate(cid)
            _invalidate(node_id)
            node["predicate"] = updates["predicate"]
            if invalidated:
                updates["_invalidated"] = invalidated
        for key in ("status", "conclusion", "context"):
            if key in updates:
                node[key] = updates[key]
        if "risk" in updates:
            node["risk"] = max(0.0, min(1.0, float(updates["risk"])))
    ok({"updated": node_id, "changes": list(updates.keys())})


def cmd_prune(args):
    if len(args) < 2:
        fail("Usage: prune <node-id> <reason>")
    node_id, reason = args[0], " ".join(args[1:])
    name = resolve_tree()
    path = tree_path(name)
    if not path.exists():
        fail(f"Tree '{name}' not found")
    with LockedTree(name) as data:
        nodes = data["nodes"]
        if node_id not in nodes:
            fail(f"Node '{node_id}' not found")
        if node_id == data["root"]:
            fail("Cannot prune root")
        if nodes[node_id]["status"] == "resolved":
            fail("Cannot prune resolved node")
        pruned = []
        def _prune(nid):
            if nodes[nid]["status"] != "resolved":
                nodes[nid]["status"] = "pruned"
                pruned.append(nid)
                for cid in nodes[nid]["children"]:
                    _prune(cid)
        _prune(node_id)
        nodes[node_id]["conclusion"] = f"Pruned: {reason}"
    ok({"pruned": pruned, "reason": reason})


def cmd_reset(args):
    if not args:
        fail("Usage: reset <node-id> [--deep]")
    node_id = args[0]
    deep = "--deep" in args[1:]
    name = resolve_tree()
    path = tree_path(name)
    if not path.exists():
        fail(f"Tree '{name}' not found")
    result = None
    with LockedTree(name) as data:
        nodes = data["nodes"]
        if node_id not in nodes:
            fail(f"Node '{node_id}' not found")
        node = nodes[node_id]
        # Reset this node
        node["status"] = "pending"
        node["conclusion"] = None
        if deep:
            # Delete all descendants entirely
            removed = []
            def _collect(nid):
                for cid in list(nodes[nid]["children"]):
                    _collect(cid)
                    del nodes[cid]
                    removed.append(cid)
                nodes[nid]["children"] = []
            _collect(node_id)
            result = {"reset": node_id, "removed": removed}
        else:
            # Reset all descendants to pending
            reset_ids = [node_id]
            def _reset(nid):
                for cid in nodes[nid]["children"]:
                    nodes[cid]["status"] = "pending"
                    nodes[cid]["conclusion"] = None
                    reset_ids.append(cid)
                    _reset(cid)
            _reset(node_id)
            # Also reset ancestors back to pending (since child is no longer resolved)
            parent_id = node["parent"]
            while parent_id is not None:
                p = nodes[parent_id]
                if p["status"] == "resolved":
                    p["status"] = "pending"
                    p["conclusion"] = None
                    reset_ids.append(parent_id)
                parent_id = p["parent"]
            result = {"reset": reset_ids}
    ok(result)


def cmd_unlock(args):
    name = resolve_tree(args[0] if args else None)
    lp = lock_path(name)
    if not lp.exists():
        ok({"unlocked": name, "note": "No lockfile found — tree was not locked."})
    try:
        lp.unlink()
        ok({"unlocked": name})
    except OSError as e:
        fail(f"Could not remove lockfile: {e}")


def main():
    cmds = {"init": cmd_init, "read": cmd_read, "add": cmd_add,
            "update": cmd_update, "prune": cmd_prune, "reset": cmd_reset,
            "unlock": cmd_unlock}
    args = sys.argv[1:]
    # Global --version flag
    if "--version" in args:
        ok({"version": "1.1.0", "python": sys.version, "fractal_dir": str(FRACTAL_DIR)})
    # Global --tree flag: extract before dispatching
    _TREE_OVERRIDE = None
    if "--tree" in args:
        idx = args.index("--tree")
        if idx + 1 < len(args):
            _TREE_OVERRIDE = args[idx + 1]
            args = args[:idx] + args[idx + 2:]
        else:
            fail("--tree requires a name")
    if _TREE_OVERRIDE:
        global _tree_override
        _tree_override = _TREE_OVERRIDE
    if not args or args[0] not in cmds:
        print(f"Commands: {', '.join(cmds)}", file=sys.stderr)
        sys.exit(1)
    cmds[args[0]](args[1:])


if __name__ == "__main__":
    main()
