# Installed Stellaris modding tools

The toolkit is designed to run against a local Stellaris installation. Pass the
game and user-data roots explicitly when they are not detected automatically.

- The optional local Python environment may contain pyradox-txt-parser and
  Pillow. For Stellaris scripts, use `tools.stellaris_pyradox.parse_file(path)`
  from the game root. See the [pyradox skill](stellaris-skills/stellaris-pyradox/SKILL.md).
- PyYAML can be used for skill validation; use Python -X utf8 on Windows.
- Versioned skill copies are in `tools/stellaris-skills`.
- .tools is ignored: downloaded runtimes, packages and binary tools are intentionally local.

Optional validators such as CWTools can be installed separately. Their syntax
support and command-line layout depend on the installed version.

Local query toolkit: [commands, coverage, research and verification](stellaris_toolkit/README.md).
Entry point: `tools/Stellaris-Query.ps1`; installed skill: `stellaris-workflow`.
It provides an incremental SQLite index, bounded object/localisation/reference
queries, mod diagnostics, log grouping and structural save inspection with cached
summaries. Game, save and Launcher source data are read-only.
