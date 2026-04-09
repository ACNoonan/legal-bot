# legal-bot

[![CI](https://github.com/ACNoonan/legal-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/ACNoonan/legal-bot/actions/workflows/ci.yml)

Personal legal research agent project, currently in planning and architecture phase.

## Repository layout

- `docs/plan.md`: MVP architecture, data model, retrieval strategy, and milestone plan.

## Contributor workflow

1. Create a branch from `main`.
2. Make focused changes and keep docs/templates aligned with project goals.
3. Run local checks before opening a PR.
4. Open a pull request using the repo template and link related issues.

## Local development checks

The current CI baseline validates markdown files. Run the same check locally:

```bash
npx markdownlint-cli2 "**/*.md"
```
