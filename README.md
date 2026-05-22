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

## Disclaimer

This software is provided under the MIT License on an **“as is”** basis, without warranties of any kind. To the maximum extent permitted by applicable law, the authors and copyright holders shall not be liable for any claims, damages, losses, or other liability arising from the use of this software.

You are solely responsible for determining whether this software is suitable, safe, lawful, and appropriate for your intended use. Unless explicitly stated otherwise, this project is general-purpose software and is not designed, tested, certified, or approved for safety-critical, medical, automotive, aviation, industrial-control, life-support, cybersecurity-critical, financial-critical, or other high-risk use cases.

The authors and copyright holders make no guarantees regarding security, reliability, availability, correctness, compliance, non-infringement, or fitness for any particular purpose.

This notice is intended to clarify the nature of the project and does not impose additional restrictions beyond the MIT License.
