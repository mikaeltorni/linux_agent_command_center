# Agent Command Center

A collection of reusable skills, guidelines, and tools for managing AI agent workflows across projects.

## Contents

### Skills (`.agents/skills/`)

- **commit** — Cautious git commit composer that inspects diffs, groups changes by feature, and stages commits one at a time.
- **refactoring** — Systematic refactoring workflow following TDD principles with modular code organization.
- **programming_guidelines** — Universal programming guidelines for writing clean, well-structured code. Portable version of AGENTS.md universal guidelines; apply directly when a repo doesn't have its own AGENTS.md or `programming.md` file.

### Files

- **AGENTS.md** — Full agent instructions (universal programming guidelines + project-specific rules).
- **LICENSE** — MIT License (copied from [programming_prompts](https://github.com/mikaeltorni/programming_prompts)).

## Usage

When working on a project that doesn't have AGENTS.md, apply the `programming_guidelines` skill directly to ensure consistent coding standards across all repositories.

For projects with their own AGENTS.md or `programming.md`, those take precedence.
