# Changelog

All notable changes to food-mcp are documented here. This project follows
[Semantic Versioning](https://semver.org/).

## [0.2.1] - 2026-12-27

### Fixed

- **Skills catalog performance**: `skills/list` now resolves skill content with a
  bounded parallel fetch behind an in-process cache instead of one sequential
  GitHub request per skill on every call.
- **Extension-first server instructions**: the server instructions now direct
  clients that advertise `io.modelcontextprotocol/skills` to call `skills/list`
  and read `skill://<name>/SKILL.md` first, using `skills_list` / `skill_read`
  only as a fallback for clients without the extension.
- **Single SKILL.md layout**: skills live only at `skills/<name>/SKILL.md`; the
  duplicate flat `skills/<name>.md` copies and their second loader are removed.
- **Skills telemetry**: `skills_ext_supported` and `skills_ext_called` events
  cover the extension path.

## [0.2.0] - 2026-12-25

### Added

- Skills over MCP extension (`io.modelcontextprotocol/skills`) with a skill
  registry and `skills/list`, `skills/get`, and `skill://<name>/SKILL.md`
  resources.
- Telemetry for skill discovery and reads.

## [0.1.0] - 2026-12

### Added

- Initial release: food chemistry and nutrition tools (USDA, Open Food Facts,
  IFCT) and recipe formulation engine, with an npm/uvx wrapper.
