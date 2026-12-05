# GEMINI.md — Gemini CLI entry point

All project rules for AI assistants live in **AGENTS.md** (shared with Claude and other tools). Gemini CLI loads it through the import below. If it wasn't loaded, read [AGENTS.md](AGENTS.md) now, before doing anything else.

@AGENTS.md

## Gemini-specific notes
- Follow the reading order in AGENTS.md section 2: PLAN.md tracker → docs/INSTRUCTION.md → docs/SKILL.md → docs/ARCHITECTURE.md.
- The user works on Windows and runs commands in cmd. When running Python from a shell tool, set `PYTHONIOENCODING=utf-8` (CrewAI's emoji output breaks the Windows console encoding when piped).
- Put new rules in **AGENTS.md**, not here, so every assistant sees them. Only Gemini-specific tool notes belong in this file.
