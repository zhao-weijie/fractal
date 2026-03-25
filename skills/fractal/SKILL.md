---
name: fractal
description: >
  Recursive goal decomposition using predicate trees. Use when the user wants
  to plan a project, decompose a goal, figure out what to build next, or manage
  a complex objective with risk-first prioritization. Triggers on "fractal",
  "decompose", "predicate tree", or when the user describes a goal that needs
  structured breakdown.
---

# Fractal: Recursive Predicate Trees

You have access to a predicate tree tool for recursive goal decomposition. Instead of task lists, goals are decomposed into **predicates** — falsifiable conditions that are true or false in the world. The tree always works on the **riskiest unknown first**.

## Tool

On first use, detect the Python runtime once by trying `python3 --version`, then `python --version`, then `uv run python --version`. Use whichever succeeds for all subsequent calls. Store the result in a variable and reuse it:

```bash
FRACTAL="<python-cmd> ${CLAUDE_SKILL_DIR}/scripts/fractal.py"
$FRACTAL <command> [args]
```

### Global flags

- `--tree <name>` — Use a specific tree (avoids ambiguity when multiple trees exist). Can be placed before or after the command.
- `--version` — Print version, Python info, and resolved `.fractal/` directory.

### Commands

| Command | Usage |
|---------|-------|
| `init`  | `init <tree-name> <predicate> [--max-depth N]` |
| `read`  | `read [tree-name]` |
| `add`   | `add <parent-id> <predicate> [--risk N]` |
| `update`| `update <node-id> [--status S] [--conclusion T] [--context T] [--risk N] [--predicate T]` |
| `prune` | `prune <node-id> <reason>` |
| `reset` | `reset <node-id> [--deep]` |
| `unlock`| `unlock [tree-name]` |

Tree name auto-resolves when only one tree exists. When multiple trees exist, the most recently initialized or read tree is used by default. All output is JSON. State lives in `.fractal/<tree-name>.json` at the git repository root (or `$FRACTAL_ROOT` if set, or cwd as fallback).

## How it works

Each node has: `predicate` (the condition), `status` (pending/resolved/pruned), `risk` (0-1 float, higher = work first), `context` (reasoning), `conclusion` (what was learned).

At each step: read the tree, find the highest-risk pending leaf, and either **decompose** it (add a child), **resolve** it (do the work, record what you found), or **prune** it (not worth investigating). After each change, re-evaluate the parent.

## Constraints

- **Predicates, not tasks.** Nodes are conditions ("users can do X"), not instructions ("implement X").
- **One node at a time.** Propose, reason, re-evaluate. Do not conclude that multiple nodes are needed upfront. Add one, then evaluate what should come next. Do this sequentially.
- **Siblings can overlap.** Predicates at the same depth may depend on or relate to each other — that's fine. Do not force artificial independence between them.
- **Risk-first.** Highest risk score gets worked on first.
- **Pruning is normal.** Failed path → prune → try another approach.
- **Resolved means investigated.** A predicate is resolved when you have done the work and know the answer. The conclusion records what you found — the predicate may be TRUE, FALSE, or PARTIAL. A false result is valuable: it records what didn't work and informs sibling/parent predicates. If you cannot investigate a predicate right now, leave it pending.
- **Conclusions record evidence.** The conclusion must reference what was concretely found — a file path, a test result, a commit, a verified behavior, or a falsifying observation. "Best path would be X" is context, not a conclusion. A parent cannot resolve to true if a child resolved false without that finding being addressed (e.g. by a sibling predicate that provides an alternative path).
- **Do not set `--max-depth` yourself.** Only use `--max-depth` if the user explicitly requests it. Without a user-specified limit, decompose as deep as needed until leaves are directly actionable.

## Editing and resetting

- **Edit a predicate:** `update <node-id> --predicate "new text"` — changes the predicate and automatically resets all descendants to pending (their conclusions may no longer apply).
- **Reset a subtree:** `reset <node-id>` — sets the node and all descendants back to pending, clears conclusions, and resets any resolved ancestors (since their children are no longer resolved). Use `--deep` to delete all descendants entirely and start fresh from that node.
- **Stale locks:** If a session crashes mid-write, the lockfile may persist. Run `unlock [tree-name]` to clear it. The tool will tell you exactly what to run if it detects a stale lock.
