# CLAUDE.md

## Review

These add to any review or model-routing rules above (for example a local inference stack or a deep-review tier); follow those first.

- **Scrutinize (`/scrutinize`).** Skill at `.claude/skills/scrutinize/SKILL.md`. Use it for every review, audit, sanity check or second opinion on a plan, PR, diff or design, and run it on your own non-trivial changes before reporting them done.

## Qt5 UX/UI Design & Review

- **Qt5 Automotive UI (`/qt5-automotive-ui`).** Skill at `.claude/skills/qt5-automotive-ui/SKILL.md`. Follow it for any layout, styling, HUD, settings, theme token, or QSS change under `selfdrive/ui/` or `selfdrive/assets/qss/`. See `exopilot/docs/UXUI_MIGRATION_LINEAGE.md` for the gradual `EDP10 → NGP10 → EOP10 → 01M → 02M → Nagasware` migration contract.
- **Qt5 C++ Review (`/qt5-cpp-review`).** Skill at `.claude/skills/qt5-cpp-review/SKILL.md`. Run its deterministic linter (`python3 .claude/skills/qt5-cpp-review/references/lint-scripts/qt5_ui_lint.py`) and checklist before committing UI changes.

