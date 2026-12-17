# Stellaris query toolkit

Local read-only commands for this installation. Python 3.12 and the standard
library are sufficient; use the existing `.tools/pyradox/venv/Scripts/python.exe`.
No paid API, cloud service, or extra model is involved in data processing.

From the game root:

```powershell
./tools/Stellaris-Query.ps1 index
./tools/Stellaris-Query.ps1 search 'красные лазеры' --limit 3
./tools/Stellaris-Query.ps1 show tech_lasers_1 --limit 1
./tools/Stellaris-Query.ps1 refs tech_lasers_1 --limit 5
./tools/Stellaris-Query.ps1 loc tech_lasers_1 --language russian
./tools/Stellaris-Query.ps1 conflicts
./tools/Stellaris-Query.ps1 diff-mod BalanceTuning
./tools/Stellaris-Query.ps1 logs --limit 3 --since 0
./tools/Stellaris-Query.ps1 save-extract 'D:/path/to/save.sav' meta:date
./tools/Stellaris-Query.ps1 save-summary 'D:/path/to/save.sav'
./tools/Stellaris-Query.ps1 save-compare 'D:/path/to/old.sav' 'D:/path/to/new.sav'
```

The wrapper also works from another directory. Direct module invocation:
`python -X utf8 -m tools.stellaris_toolkit [global options] <command> [options]`.
Global options precede the command: `--pretty`, `--max-output-chars` (default
16000, range 2000–200000), `--game`, `--user-data`, `--db`.
`--limit` limits result rows, `show --chars` limits each object preview, and
`save-extract --chars` limits total extracted preview text. Generic output
compaction preserves valid JSON and marks `_output.truncated`; narrow a query
before increasing the output budget. Expected input errors return JSON and code 1.

## Questions about jobs, events, saves and reports

Run these examples from the game root:

```powershell
./tools/Stellaris-Query.ps1 job-output technician_drone --empire hive --compare-nomadic --energy-requisitorium no
./tools/Stellaris-Query.ps1 job-output miner --empire regular --mining-variant volcanic --material-requisitorium no
./tools/Stellaris-Query.ps1 job-output miner --empire regular --mining-variant volcanic --material-requisitorium no --resource alloys
./tools/Stellaris-Query.ps1 job-output fabricator --empire machine-intelligence --catalytic yes --material-requisitorium no
./tools/Stellaris-Query.ps1 event-options nomads.2005
./tools/Stellaris-Query.ps1 save-find 2269.02.05 --campaign 'mp_Hesukaran Hegemony'
./tools/Stellaris-Query.ps1 report-find 'Supporting jobs'
```

`job-output` uses the indexed definition for gross production of one resource.
For energy use
`technician` with `regular` or `machine` (individualist machines), and
`technician_drone` with `hive` or `machine-intelligence`. Omit
`--energy-requisitorium` when its presence is unknown. A null total flags an
incomplete calculation. Check the source and per-term conditions before using
a subtotal. `unresolved_production_sources` lists unresolved inline calls with
their locations and reasons. A call that can contribute unconditional production
also makes the base value null.

For minerals use `miner` or `mining_drone`. The `--mining-variant` option
describes a single mining setup with the other variant triggers inactive.
For example, `volcanic` models a volcanic colony, and `scrap` models a
habitable shattered ring. Select `--resource alloys` or `--resource food` to
inspect a by-product. For alloy production by metallurgists use `foundry`
or its gestalt counterpart `fabricator`. Supply `--catalytic yes|no` to
specify the production method. Set `--material-requisitorium yes|no` when the
colony context is known. Job upkeep and empire-wide modifiers fall outside these totals.

`event-options` lists direct localized choices, their conditions and effects.
When `options_complete` is false, check `unresolved_option_sources` for top-level
inline calls that may add choices. The two counts describe the result before JSON
truncation. Read
shared `immediate` and `after` blocks separately. Follow a target event with
another invocation of `event-options`. For either script query,
pass the reported `--source` selector to choose among duplicate definitions.

`save-find` reads dates from ZIP metadata in the user data directory. A campaign
filter matches a folder or a name in metadata. Equal dates can belong to
multiple files. Where an exact date is missing, the command returns the nearest
available dates on each side for that campaign.
The CLI stores ZIP metadata in `.tools/stellaris-toolkit/save-meta.sqlite`.
It inventories saves on each query and reuses metadata by path, size, mtime and
ctime. Check `cache_hits`, `cache_misses` and `metadata_reads` for reuse.
If the cache is unavailable, the command reports a warning and reads ZIP metadata directly.

`report-find` searches XLSX files under `outputs` by path, sheet name and text
in the first twelve rows. Check the reported cell for the matched heading.
The query `апкип` also matches `upkeep`.

## What is indexed

SQLite stores loose `common`, `events`, `prescripted_countries`, RU/EN
`localisation` and `localisation_synced` from vanilla and `enabled_mods` in
`dlc_load.json`. Scalar descriptor paths are resolved relative to user data.
Missing/archived mod sources are warned about. Packed DLC archives are excluded.
The 16 MiB file limit is reported as an indexing error rather than silently
omitting a file. Index version, parser version, file size/mtime and source are
tracked; deleted files and disabled sources are removed on refresh. `--force`
also handles modifications that preserve size and timestamps.

Definitions retain duplicates, source slices and line numbers. Events use their
direct `id`; component templates use `key`; most categories use top-level names.
The scanner handles quoted/commented braces and optional scopes without executing
scripts. FTS5 narrows textual reference queries. References also include exact
`$ID$` placeholders in indexed localisation. Searches handle Cyrillic case and
use `job_<ID>` for job titles, with an ID-keyed localisation fallback per language.
Localisation values are raw: `$references$`, colour codes and dynamic text are
not expanded. Displayed names are examples from indexed sources, not a complete
implementation of load-order precedence.

Refresh once at the start of a task and after game/mod changes. Queries use the
snapshot; `show` additionally reports stat changes for returned sources. Do not
run concurrent builders against the same DB. An interrupted build uses SQLite's
transaction rollback. Derived files live in ignored `.tools/stellaris-toolkit`.

## Diagnostics and save limitations

Conflicts reports identical/different files, repeated block IDs within exact
`common` categories, and `replace_path` declarations. It does not simulate engine
merge semantics, event IDs, localisation conflicts or replacement folder effects.
Component conflicts use the internal `key`. Both diagnostics include `fonts`
and report directories omitted from the inventory.
No automatic patch or load-order changes are made. ZIP mods are read without
extracting them. Reads are capped at 256 MiB per hashed file and 2 GiB per command,
including vanilla and text rereads; skipped files have warnings.

`diff-mod` compares against the currently installed vanilla, not a historical
baseline. Binary differences use hashes; UTF-8 text uses bounded unified diffs.
`logs` returns groups and a `next_page` token while groups remain. Use
`logs --page <token>` until `next_page` is null, then poll for new records with
`logs --since <next_offset>`. Appends preserve existing pages. If the selected
bytes change, restart with `logs --since 0`. Offset polling detects truncation when the
file shrinks, but not same-size or larger replacements. Reset to 0 at a new game
session. Only the latest 8 MiB is read; partial lines are retained for the next
call, while a continuation without its previous header is ambiguous.

Text and ZIP saves are scanned structurally, preserving duplicate sections and
comparing token hashes (whitespace/comments ignored). ZIP members are not
extracted. Bounds: 512 MiB uncompressed input, 16 MiB per token, 10000 sections,
200 detailed section results before the global output budget. `meta:date` reads
only `meta`; other requests can scan the entire gamestate. Previews normalize
tokens and are not verbatim source. `child_assignments` is structural, not a
verified count of empires/planets. Economy, fleet power and game-schema-aware
advice are not computed. Binary saves are unsupported.

`save-summary` caches by absolute path, size, mtime_ns and ctime_ns; it checks
that the file did not change during scanning. This is not a content-integrity
hash. A stat-preserving modification requires invalidating the corresponding
derived cache. `save-compare` currently scans both files without this cache.

## Ready-made alternatives considered

Inspected on 2026-11-25. No third-party source was copied into this toolkit.

| Project | Fit and decision |
| --- | --- |
| [Irony Mod Manager](https://github.com/bcssov/IronyModManager) | Established graphical mod/conflict workflow; useful for manual conflict resolution. A small bounded read-only CLI avoids introducing another launcher here. |
| [SCModManager](https://github.com/WojciechKrysiak/SCModManager) | File conflict preview and merge UI; not the headless JSON workflow needed here. |
| [Error Log Inspector](https://github.com/non-npc/Stellaris-Error-Log-Inspector) | Graphical log-to-mod inspection; implemented grouping/cursors locally for repeated agent queries. |
| [Stellaris Companion](https://github.com/gitmaan/stellaris-companion) | Promising deeper save analytics and MCP relay. Latest inspected release v1.1.3 provides a full Windows installer, not a standalone Windows parser asset; source parser requires Rust. Full Electron/AI client was not installed. |
| [paradox-script-parser](https://github.com/106-/paradox-script-parser) | Rust/PyO3 parser preserving duplicate keys; requires a Rust build. Consider if local scan time becomes the bottleneck. |
| [PyPDX clausewitz](https://github.com/PyPDX/clausewitz) and [save converter](https://github.com/PyPDX/stellaris-save-converter) | Generic parser and web/AWS-oriented conversion; not needed for section-level local inspection. |
| [stellaris-save-parser](https://github.com/nthmost/stellaris-save-parser) | Domain-oriented Python analysis; correctness against this 4.6 save schema has not been established. |

Existing pyradox and CWTools remain available for deeper script parsing and
validation. This toolkit adds indexing, bounded queries and reuse of results.

## Verification

```powershell
.tools/pyradox/venv/Scripts/python.exe -X utf8 -m unittest discover -s tools/stellaris_toolkit/tests -v
.tools/pyradox/venv/Scripts/python.exe -X utf8 -m unittest discover -s tests -v
```

Tests cover source slices, duplicate keys, quoted braces/comments, event and
component IDs, Cyrillic search, refresh/removal/staleness, save chunk boundaries,
ZIP ambiguity/size bounds, hash budgets, log cursors, cache invalidation and JSON
output bounds. Real installation checks and measurements are stored locally in
`.tools/stellaris-toolkit/verification.json` when generated.

This installation passed 24 tests and independent code/scenario review. The
4.6.0 index contains 2849 files, 47841 definitions and 312869 localisation rows,
with zero indexing errors. An unchanged refresh took 2.7–3.2 seconds. Measured
queries: RU search 0.17 seconds, object lookup 0.003 seconds, three references
0.007 seconds. One technology lookup returned 655 JSON characters instead of
reading a 20772-character source file. This is a character-count comparison,
not a measured model-token or API-cost reduction.

For the smallest available real save, meta date lookup took 0.018 seconds;
structural summary took 0.30 seconds cold and 0.015 seconds from cache. Larger
real saves took tens of seconds on initial scans; cache reuse is the important
improvement for repeated summary queries. Times vary with save size and disk.
