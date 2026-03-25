# Fractal

Recursive goal decomposition for Agents.

## The problem

LLM agents are fast at execution but bad at deciding what to execute next. Task lists go stale. Your decisions become the bottleneck. 

## The idea

Inspired by [github.com/rmolines/fractal-loop](https://github.com/rmolines/fractal-loop) but re-written from scratch - Claude Plugin with 1 skill and 1 script. Decompose goals into **predicates** (falsifiable conditions/assumptions) instead of tasks. Always work on the **riskiest predicate** first. Propose one node at a time, resolve it, re-evaluate. When a path fails, **prune** and try another. Learn from failures as well as successes.

```
fractal(predicate):
  → decompose   (too big — propose one child, recurse)
  → resolve     (investigated — record what you found: true, false, or partial)
  → prune       (not worth investigating — back up, try another path)
```

Same operation at every scale.

## Usage

```
/fractal <goal>   #One command. The agent handles everything else.
```

## State

One JSON file per tree in `.fractal/` at the git repository root (override with `$FRACTAL_ROOT`). Designed to fit easily into context. Each node:

```json
{
  "predicate": "users can subscribe via Stripe",
  "status": "pending | resolved | pruned",
  "risk": 0.8,
  "context": "why this decomposition was chosen",
  "conclusion": "what was learned (on resolution/pruning)"
}
```

File-locked for parallel session safety.

## CLI

The agent calls these. You can too:

```
fractal.py [--tree <name>] init <tree-name> <predicate> [--max-depth N]
fractal.py [--tree <name>] read [tree-name]
fractal.py [--tree <name>] add <parent-id> <predicate> [--risk N]
fractal.py [--tree <name>] update <node-id> [--status S] [--conclusion T] [--context T] [--risk N] [--predicate T]
fractal.py [--tree <name>] prune <node-id> <reason>
fractal.py [--tree <name>] reset <node-id> [--deep]
fractal.py [--tree <name>] unlock [tree-name]
fractal.py --version
```

`--tree` is optional — when only one tree exists it auto-resolves. With multiple trees, the most recently used tree is remembered.