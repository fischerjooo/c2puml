# Quality log

## Piped C input · baseline 7628671

The installed CLI failed on a Windows-1252 comment before a valid declaration
when piped to `--stdin api.h`. File input accepted the same bytes. Both paths
now share the source decoder. Text-only streams still work. Added five
encoding cases and documented the fallback order.

- Python 3.12.16 on Linux, AMD EPYC 9V45. Baseline 551 tests passed, candidate
  556. Built from sdist, checked wheel metadata and dependencies, then compared
  clean-wheel CLI output with Python `convert` for UTF-8 with and without BOM,
  Windows-1252, UTF-16 and UTF-32.
- Fresh processes running `python -m c2puml --stdin api.h` on
  `int Api_Init(void);` plus newline, one warm-up then 11 runs. Median wall
  time 71.0 → 71.4 ms, maximum child RSS 15648 → 14196 KiB (getrusage).
- `python scripts/benchmark.py --files 50 --functions 20 -j 1 --runs 7`
  including warm-up and startup took 433 → 495 ms, peak RSS 17028 → 17112 KiB.
  Median parse time 27.25 → 38.58 ms. Shared host, single batch, different
  install environments. Repeat before drawing performance conclusions.

Keep beta status. Next investigate silent loss of declarations under C
digraph directives (`%:if`, `%:else`, `%:endif`) against a C preprocessor.

## Directive digraphs · baseline 44cd2c1

The CLI and Python API silently omitted both declarations for `%:if FEATURE`
with FEATURE=0. GCC cpp and the equivalent `#if` selected the fallback.
Recognize the marker in the existing scanner, including splices, and normalize
only directive prefixes. Added five tests and a configuration guide note.

- 561 tests passed. Clean wheel, dependency and metadata checks passed.
  For TRACE=0 and 1, three repeated CLI runs per spelling (hash, digraph,
  spliced digraph) matched Python output and selected the cpp declaration.
  An active digraph error returned 1 with the correct file and line.
- Same hardware and benchmark arguments as above. Same interpreter and
  dependencies, PYTHONHASHSEED=0, alternate source trees and reverse order
  each pair. Two batches of ten pairs after two warm-up pairs each.
  Median process wall ms 358 → 375 and 321 → 317. Median parse ms
  24.39 → 24.93 and 22.47 → 22.56. Median peak RSS 17126–17128 KiB.
  Shared host variability precludes a speed claim.

Scope is directive markers only. Keep beta status. Next investigate Studio
YAML diagnostics that report column 9 but position the caret at column 1.

## Studio 1.1.2 diagnostics · baseline a17b8c5

Desktop and touch Chromium opened `render: ]` at 2:1 despite a YAML mark
at 2:9. The CLI already reported the column. Studio now carries YAML and
JSON parser coordinates to CodeMirror, converts Unicode code points to
UTF-16 offsets, and omits redundant parser filenames and excerpts.

- Tested with released c2puml 2026.3.0. Checked tabs, indentation, inherited
  configuration, filenames in excerpts, desktop navigation and stale output.
  At 390×844 with touch emulation, Delete removed the intended character
  after an emoji at column 18 and Undo restored generation.
- 561 Python tests passed. Browser wheel output matched native CLI fixtures.
  No physical device or input latency measurements.

Next address duplicate YAML keys. The CLI rejected a repeated TRACE on line 3
without a location. The library must retain the duplicate key's mark for
Studio to navigate reliably.

## YAML key locations · baseline 4c8557f

Repeated keys now raise a marked PyYAML error at the second occurrence.
For potential aliases, use PyYAML's Python composer to retain the location
of a key alias without moving its anchor or switching parsers. ConfigError carries the filename
and available 1-based line and column for configuration and rules files.

- 570 tests passed. Built wheel from sdist, checked metadata and dependencies.
  Clean Project.load, check, check --json and --stdout reported 3:3 for the
  repeated TRACE. Verified controller golden output and CLI/API stdin parity.
- Local Chromium, Studio 1.1.2. With the published 2026.3.0 wheel a duplicate
  named very-long-header.h opened that header at 1:1. Substituting only the
  candidate wheel selected p.yaml at 3:3 for that key and an aliased key.
  Both wheels generated Ready from C after correction. Public Studio still
  uses the released wheel.
- Python 3.12, same shared host. Six alternating pairs of 200 warmed loads.
  Median microseconds per load for controller config 165 → 168, duplicate
  TRACE 36 → 37. Different source paths, no speed claim.

Next investigate duplicate JSON keys. The standard pairs hook identifies
the duplicate but supplies no coordinates. Do not guess a location.

## Macro includes · baseline 3f7eba9

Explicit builds dropped the driver edge for `#include DRIVER` even after
`#define DRIVER "driver.h"`. Resolve active object-like aliases in source
order, up to 64 substitutions. Leave unknown and compound operands unresolved.
Angle replacements requiring further substitution are skipped.
No cross-file macro imports. Documented that duplicate JSON keys are rejected
without positions. The decoder returns decoded pairs without offsets, even
for differently escaped keys.

- 575 tests passed. Clean wheel, sdist metadata and dependencies passed.
  For FEATURE=0 and 1 the installed CLI and Project.run matched each other
  and cpp -MM dependency selection for literal, single and chained headers.
  Verified a command-line header definition and controller golden output.
- Python 3.12, same EPYC host and interpreter. Project.render_sources,
  jobs=1, FEATURE=1, hash seed 0. 100 C files each with 20 int functions
  and a shared driver.h under nested FEATURE and defined DRIVER guards.
  Rotate baseline literal, candidate literal and candidate two-hop alias
  across nine rounds, one warm-up and five timed renders per process.
  Median wall ms 29.6 / 28.4 / 28.6, median peak RSS KiB 17864 / 17856 /
  17856. All 100 edges present. Timing ranges overlapped.

Next investigate missing uses edges when `typedef struct Node Node;`
precedes the full struct definition. The CLI emits two Node classes.

## Forward typedefs · baseline e274658

The model retained Node uses, but the renderer treated a direct same-tag
typedef and its definition as competing nodes. Bind them only when the
selected roots that see the alias agree on one visible definition. Keep
opaque and distinct types and preserve the saved model. Consumers that can
see a definition still link to it when others see only the opaque typedef.

- 583 tests passed. Clean wheel from sdist, metadata and dependencies passed.
  Seven strict C11 inputs matched across API and CLI with three hash seeds.
  A split header and alias chain produced one Node and four uses. Verified
  inline/forward diagram equality and unchanged controller golden output.
- Python 3.12, same EPYC host and interpreter. Project.render_sources,
  project scope, depth 2, jobs 1, hash seed 0. 100 independent app.c → node.h
  → fwd.h groups with indexed filenames, each with a list and recursive Node.
  Rotate inline/forward and baseline/candidate for eight rounds, one warm-up
  and five timed renders per process. Forward Node classes 200 → 100 and
  uses 100 → 200, matching inline. Median wall 11.8 → 12.0 ms, median peak
  RSS 18000 → 18012 KiB. Inline wall 12.6 → 11.2 ms. Ranges overlapped.

Next address a separate parser collision. In valid C, `struct Node { int raw; };`
and `typedef struct { float value; } Node;` denote distinct types. The latter
overwrites the former in the file's structs mapping before rendering.

## Distinct tags and record typedefs · baseline fe6740d

Strict C11 accepted both orders of a tag and an unrelated anonymous typedef
named Node. The last declaration replaced the first. Keep the typedef key
Node and qualify the competing tag as struct Node. Store the optional
is_anonymous_typedef flag so reloaded models do not index a typedef as a tag.
Use shared translation units to limit cross-file qualification. A separate
consumer can still complete a direct forward alias with that tag.

- 592 tests passed. Clean wheel from sdist, dependencies, metadata and
  controller golden output passed. Struct, union and enum fixtures passed
  strict C11, raw parser checks, API/CLI comparison in both orders with
  three hash seeds, split headers and model reload. Review added nested
  struct/union ownership and qualified rename verification.
- Python 3.12 on the same EPYC host, jobs 1, hash seed 0, depth 2.
  100 indexed app.c → api.h → tag.h groups with Pair using both types.
  Rotate baseline/candidate and distinct/colliding names across eight rounds.
  Median of five render_sources calls per process after one warm-up.
  Collision uses 0 → 200, wall 13.2 → 14.7 ms, peak RSS 17518 → 17692 KiB.
  Distinct-name control 13.0 → 13.1 ms. Timing ranges overlapped.

Next investigate same-name callback typedefs and tags. Both survive but the
unqualified uses entry cannot distinguish them. Older JSON cannot recover
declarations already overwritten. Reparse original C.

## Callback and tag references · baseline 001c36d

A callback Action taking struct Action * and an Owner using both produced
zero of three links. The existing tag resolver now considers ordinary
aliases too. It shares the direct forward typedef rule with the renderer.
No schema change. Reparse older ambiguous uses from C.

- 593 tests passed. Clean wheel from sdist, strict metadata and pip checks,
  controller golden, strict C11 struct/union/enum examples, API and CLI
  agreement across three hash seeds, split headers and JSON reload passed.
- Same EPYC host and eight-round protocol as above. Replace the anonymous
  typedef with a callback taking the tag pointer, used alongside the tag
  in Pair. Uses 0 → 300, median wall 15.1 → 15.9 ms, median peak RSS
  17588 → 17740 KiB. Distinct-name control 15.3 → 15.7 ms and 300 links
  throughout. Timing ranges overlapped.

Next fix false dependencies from parameter names. In valid C11
`typedef int Status; typedef void (*Notify)(int Status);` the diagram
links Notify to Status even though its parameter type is int.

## Callback parameter names · baseline 396abdb

Use the existing C grammar on parenthesized model spellings to protect
parameter names and their bound references during dependency lookup and
renames. The same path handles loaded JSON, nested callbacks and members.
Ordinary function parameters already store simple names separately.

- 605 tests passed. Built wheel from sdist, checked metadata and clean
  dependencies. Fourteen strict C11 cases matched CLI and API across three
  hash seeds, including JSON recomputation. Controller golden passed.
- Same 300-file EPYC protocol as above. Each group defines Status and Code,
  a Run callback accepting Code *Status and a Pair using Code and Run.
  Links 400 → 300, median wall 14.9 → 16.6 ms, peak RSS 17616 → 17698 KiB.
  Control with parameter value retained 300 links, 14.8 → 17.7 ms and
  17642 → 17744 KiB. Budget for added signature parsing.
  Shared host ranges overlapped. Review added tests
  for typedef scope inside array bounds and nested parameter shadowing.

Next investigate ordinary array bounds. In strict C11
`struct State { int n; }; enum { State = 3 }; typedef int A[State];`
the enumerator still creates a false link to the tag.

## Array bounds · baseline 503abe5

The shared type index now checks visible enum constants, objects and
functions before linking or renaming ordinary names. Explicit tags remain
distinct. Reused the include graph without extra array parsing or caching.

- 614 tests passed. Clean wheel from sdist, metadata, pip check and controller
  golden passed. Strict C11 struct, union and enum fixtures matched CLI and
  API across two orders and three hash seeds. Split-header renames, JSON
  recomputation, object and function controls passed. Review added checks
  for tag renames combined with value and include filtering in one stage.
- Same EPYC 300-file eight-round protocol. Each group declares a status tag,
  an enum constant and Code, then a Run array of Code bounded by the constant
  plus one, and Pair using Code and Run. Colliding names produced 400 → 300
  links, median wall 17.2 → 17.4 ms, peak RSS 17972 → 17812 KiB. Distinct
  names retained 300 links at 16.8 → 16.8 ms. Timing ranges overlapped.

Next assess include order across sibling headers. If main.c includes defs.h
(tag and constant) before rows.h (array) and rows.h omits its own include,
the file-level model still links Row to the tag. Different consumers may
supply different meanings, so project-wide suppression would be unsafe.

## Earlier sibling headers · baseline 7dbfa1d

Preserve first active include order separately from the public set. The
shared graph now checks preceding sibling subtrees through consumer paths
for values and ambiguous tags. Legacy JSON without order stays unordered.

- 620 tests passed. Clean wheel from sdist, metadata, pip check, controller
  golden and strict C11 passed. CLI and API agreed for two roots with
  distinct tags and both conditional builds (three seeds, JSON replay).
- Same EPYC eight-round protocol as above, now with app including tag.h
  before api.h instead of api including tag. Collision links 400 → 300,
  wall 38.7 → 39.0 ms, peak RSS 17844 → 17790 KiB. Control 34.7 → 33.4 ms.
- One root with 500 alternating tag/array header pairs exposed quadratic
  sibling scans. Walking back from declarations cut visible calls from
  250500 in the draft to 500. False links 500 → 0 vs main. Two processes
  each, three warm samples per process, wall ranges 69–193 → 100–188 ms,
  peak RSS 24304 → 24216–24400 KiB. Shared load precludes a speed claim.

Next address mixed consumers of one header. When sizeof(State) names a value
in one root and a typedef in another, one saved spelling cannot carry both
bindings. We preserve it and omit the ordinary edge in both. Separate builds
retain the type edge. Include order does not encode declaration positions.

## Explicit source directories · baseline 2b4bdae

An AUTOSAR Demo build with a mistyped second -s path exited 0 without its
Csm edge. Explicit CLI and Project.load sources now fail during discovery
before partial output. Configured folders retain the tested warning policy
for regular builds. Use check to require them all. Saved stages stay offline.

- 624 tests passed, including the new consumer-selection guide. File filters
  isolate type/value builds before parsing. Roots alone act too late.
  Clean wheel from sdist, metadata, pip check, strict C11, API/CLI across
  three hash seeds, JSON replay and controller golden passed. AUTOSAR typo
  failed in build, parse, check, diagrams-only and stdout with outputs intact.
- Linux EPYC, Python 3.12, jobs 1, seed 0. Six alternating disk check pairs,
  median of three warm calls after one warm-up. Two source folders with
  indexed tag/array headers and Pair consumers. 100 roots / 300 files,
  300 links, 18.65 → 19.1 ms, peak RSS 18294 → 18270 KiB. One root / 1001
  files, 1500 links, 80.3 → 79.15 ms, 28082 → 28024 KiB. Both wide profiles
  made 500 visible calls. Ranges overlap.

Next verify release parity. Published 2026.3.0 still misses macro includes
and legacy piped encodings. Guides distinguish development behavior.

## Redirected diagrams · baseline 4f22980

With a café macro, cp1252 stdout exited 0 but differed from the UTF-8 file.
ASCII exited 1. Stdin, build and generate now share one diagram writer.
Redirects use UTF-8 bytes. Terminals and text-only streams keep text I/O.

- 628 tests, wheel from sdist, metadata and pip check passed. Installed CLI
  and API matched files across 12 redirects (ASCII, cp1252, UTF-8, UTF-16).
  Five AUTOSAR profiles, controller golden, unchanged mtime and read-only
  stale detection passed. Live Studio 1.1.2 on 390×844 touch Chromium
  imported C and YAML, applied rules, edited, zoomed, panned and exported
  SVG. Proxy certificate checks disabled for that run. No physical device.
- Same paired disk check protocol. 300 files 29.9 → 33.0 ms, RSS 18120 →
  18252 KiB. 1001 files 114.95 → 115.0 ms, 27418 → 28028 KiB. Timing ranges
  overlapped. Wide cProfile showed 500 visibility calls and no single hot
  function over 4% self time. No evidence to justify another cache.

## Restored snapshots · baseline 77c9cae

After a same-size edit, parse and timestamp normalization, generate exited
0 with an obsolete function. New transformed snapshots fingerprint the raw
JSON bytes already staged or read. Generate streams raw bytes for a paired
transformed winner and rejects mismatches before writing. Newer raw models
still win. Legacy pairs warn. Single models remain usable offline.

- 631 tests, wheel from sdist, metadata, pip check and controller golden
  passed. Installed CLI/API covered tied saves, same-mtime header and rule
  edits, read-only stale checks, recovery, corrupt JSON and byte parity.
- Same EPYC 1001-file fixture, seed 0, jobs 1. Six alternating fresh processes
  per revision, new output directories, then four warm runs each. Medians
  in ms for first/warm build 98.08/109.24 → 100.69/105.98 and first/warm
  generate with tied models 49.82/52.90 → 55.53/52.95. All 1500 links
  retained. Peak RSS 34382 → 36360 KiB. Ranges overlap for wall times.
  First calls include no OS cache flush.

Remaining limit: matching snapshots can both be out of date. Generate
intentionally does not read C sources or reapply transformations. Use full
build/check in CI. Next verify release and Studio package parity.

## Live checks and snapshot cost · baseline 370be77

Importing hashlib accounted for about 2 MiB even without snapshots.
One lazy digest helper now handles staged bytes and streamed verification.
No new cache. Diagram-only writes and checks skip model serialization.

- 634 tests passed. Clean wheel from sdist, metadata, pip check, CLI/API
  same-mtime edits, stale pair recovery, offline generation, corrupt input
  and controller golden passed. Fresh checks caught visible source and
  config edits. Reload Project after editing its settings. Generate does
  not establish source freshness.
- Same EPYC disk check protocol, two sets of six alternating pairs. Median
  peak RSS fell by 2210/2140 KiB at 300 files and 2070/2026 at 1001.
  Wide wall medians 109 → 121.7 and 82.45 → 82.1 ms. Twenty paired stdin
  starts 61.03 → 61.23 ms. No consistent speed change. Paired snapshot
  builds still load hashing support (36320 → 36006 KiB peak over build
  and generate, warm generation 67.69 → 69.38 ms).

Next verify the release bundle against Studio and pinned CI examples.
Snapshot-only generation remains unsuitable as a live source check.

## Component filters · baseline e7b682b

AUTOSAR Demo with includes ^Demo/ and ^Csm/[ returned check status 0 and
two files instead of four, losing the Csm link. Invalid include regexes
now fail with their indices even alongside valid patterns. This replaces
warning-and-skip behavior. Valid legacy globs still work.

- 637 installed tests, clean wheel from sdist, metadata and pip check passed. Broken
  settings failed across CLI/API without changing outputs. Five AUTOSAR
  profiles (12 files, eight diagrams), defines, standalone type renames,
  CI comparison, saved generation and controller golden passed. Single
  outputs matched across three hash seeds.
- Same six-pair EPYC disk checks with *.c and *.h filters. 300 files
  21.8 → 23.85 ms and 18272 → 18296 KiB. 1001 files 92.05 → 94.30 ms
  and 27532 → 27948 KiB. Timing ranges overlapped. Link counts unchanged.

Live Studio telemetry and AUTOSAR recipes passed with 2026.3.0. Next fix
the Layered firmware example. Depths 1 and 2 currently yield identical
diagrams because the headers do not include each other.

## Studio include depth · baseline 3b30623

Layered firmware showed the same four include links at depths 1 and 2.
Rooting at main.c and using the sensor temperature type in service.h
gives one direct link at 1 and adds service.h → sensor.h at 2. Strict
C11 compile and execution, released 2026.3.0 CLI and Chromium example
sweep passed. The browser test changes depth through the form.

Pump API renamed operations and excluded an injected helper. Its stock
header has only public operations. Next verify the examples against the
next wheel before updating the Studio pin.

## Candidate and Studio · baseline 51fdb67

The release script's distribution check built a local wheel from the
sdist (SHA-256 prefix e1d852ac, unchanged version). All 637 installed
tests passed. Across 15 example/profile cases, 137 diagrams matched
byte for byte in native Python and Chromium with both the candidate
and published 2026.3.0 (e6665c64). Candidate touch emulation passed
import, editing, filtering, zoom, pan and export.

Studio now locates unresolved headers using active preprocessor tokens.
Both wheels reported line 4 instead of disabled line 2. Only the candidate
resolves the macro include and now warns at line 6. Recheck this internal
preprocessor integration with the final versioned wheel before deployment.

## Configuration write safety · baseline 3797959

Project(Config.load(path)) passed check and replaced its own model.json
configuration during a build. Both loaders now retain input paths outside
serialized settings for the shared write preflight. Direct files, parents,
fragments and reused project settings reject collisions before writing.

The sdist-built wheel passed 641 tests, Ruff and mypy passed. Installed
CLI and API preserved inputs under a Unicode path and produced unchanged
output elsewhere. AUTOSAR architecture matched across three hash seeds.
All 137 native and Chromium diagrams matched the prior candidate. Plain
settings dictionaries carry no file history.

## Standalone model writes · baseline bdae96f

Parser.parse and Transformer.transform overwrote loaded settings through
direct paths, symlinks and hard links in all six POSIX probes. All now
preserve the inputs. Direct writes check file identity because they can
truncate linked files. Parsing also protects source files. Omit the output
for in-place transformation. An empty string now fails.

645 installed tests passed. All 137 native diagrams and AUTOSAR CLI output
at three hash seeds matched baseline. Six alternating warm pairs on EPYC
9V45, one worker, 1,000 C files plus shared header, parse and transform
in place, median 94.08 → 89.93 ms. Ranges overlapped, model bytes matched.
Preflight assumes paths stay stable during the write.

## Interrupted model saves · baseline b1187d4

A 64-byte POSIX file limit truncated a 447-byte model during in-place
transformation. Shared staging now preserves all 447 bytes. Short writes,
KeyboardInterrupt and blocked replacement left no temporary files. The
CLI preserved both snapshots and the diagram under a 2 KiB limit.

650 installed tests passed. All 137 native diagrams and three AUTOSAR
hash seeds matched baseline. Same six-pair EPYC 1,001-file benchmark
63.10 → 63.02 ms median, identical model bytes. Replacement is per file.
No crash durability or multi-file atomicity guarantee. Hard links retain
old data and ownership or ACLs may change.

## Batch permissions · baseline 8916974

As Linux UID 1000, check passed and build replaced 0444 snapshots and
a changed diagram. Both also missed a 0555 staging directory at preflight.
CLI and API now reject these before staging, preserving bytes, timestamps
and directory contents. Identical diagrams skip replacement. Comparison
with --up-to-date remains usable in read-only checkouts. Locks, ACLs,
free space and concurrent changes can still affect actual writes.

654 installed tests passed, 137 native diagrams and three AUTOSAR seeds
matched. Six alternating warm pairs on EPYC 9V45, one worker, 1,000 C
files plus a header. Median check 76.38 → 79.98 ms, build 95.13 → 96.73 ms.
Ranges overlapped. Plain check now reads existing diagrams to detect skips.

## Interrupted batch recovery · baseline 4c2098a

SIGINT before the last replacement left new models beside an old diagram.
The installed CLI now restores all three original files for SIGINT just
before or after that move. A blocked restore previously discarded backups
and stopped recovery. The writer now continues, reports both failures and
retains the staging directory for manual recovery. Crashes or repeated
interruptions can still leave a partial batch.

657 installed tests passed. All 137 diagrams and three AUTOSAR seeds matched.
Three runs of six alternating warm pairs on EPYC 9V45, 1,001 files, one
worker. Build medians ranged 84.59–89.51 ms before and 85.76–94.62 ms
after, with mixed direction and substantial timing noise.

## Function-type declarations · baseline 8b095a9

GCC 14 strict C11 and object symbols confirmed that an ISR typedef can
declare functions as well as pointer objects. The same-file typedef table
now retains signatures through aliases. Across 300 synthetic driver
header/source pairs with TRACE enabled, 1,200 misclassified functions
moved out of globals, leaving the expected 600 pointer objects.

659 installed tests passed. Chromium and native output matched for all
137 baseline diagrams plus the IRQ fixture. CLI bytes matched across three
seeds. Six alternating pairs on EPYC 9V45, one worker, 600 files, 300
diagrams. Median render run 203.35 → 203.87 ms, peak RSS medians 20,636 →
20,764 KiB. Ranges overlapped. Typedefs in other headers remain ambiguous.

## Register qualifiers · baseline 87b4d1f

Explicit builds now expand short const, volatile and restrict qualifier
lists through active object-like aliases. In 300 GCC-checked UART modules,
CTRL fields and Channel links went from zero to 300 each. Nested fields,
bit widths, spliced identifiers and overrides matched GCC 14 C11 checks. Definitions remain
file-local. Supplying __IO in YAML cleared the consumer's syntax warning.

664 installed tests passed. Chromium matched native output for 137 unchanged
diagrams and three register variants. Six alternating pairs, EPYC 9V45,
one worker, 601 files, 300 diagrams. Median run 129.63 → 133.73 ms, peak
RSS medians 20,000 → 20,126 KiB. Timing ranges overlapped.

## Composed register qualifiers · baseline 0eb566f

GCC C11 gave the same nested header different IO definitions in two
translation units. Each file has one model, so configure IO per target.
With IO configured, `#define READ IO const` now preserves STATUS and its
Channel link through local redefinitions. Without IO, the parser can still
report a misleading missing semicolon.

666 installed tests passed. Chromium matched native output on 137 unchanged
diagrams and three register variants. Six alternating pairs on EPYC 9V45,
one worker, 601 GCC-checked files, 300 diagrams. STATUS and Channel links
each rose from 0 to 300. Median time 106.32 → 107.15 ms, peak RSS medians
20,126 → 20,128 KiB. Timing ranges overlapped.

## Studio field warnings · baseline 950d357

Studio now flags ambiguous fields by prefix and source line, suggesting
a semicolon check and conditional qualifier guidance. Three genuine missing
semicolons and an unrelated syntax error kept their diagnostics. Five
Chromium runtime tests passed on the published wheel. GCC C11 accepted
both targets. Candidate wheel API, CLI and Chromium matched on three UART
variants. Configuring IO cleared both warnings on the candidate. The
published wheel still needs expanded C. Native parsing remains unchanged
and does not emit Studio syntax warnings.

All 137 diagrams matched. Twelve alternating warm Chromium pairs over 15
examples with the released wheel, swapping worker order halfway, measured
median 229.7 → 242.7 ms (ranges 214–310 and 215–391 ms). The new check only
runs on parser errors. No speedup claimed.

## Diagram runner · baseline ba17aad

In job 161767217429, apt fetched 82.5 MB in 369 s, including 46.7 MB
of OpenJDK. Four successful jobs (161754038458, 161760150738,
161765146205, 161774752150) took 2–15 s for the same transfer. CI now
uses runner Java and a SHA-256 pinned Maven Central PlantUML 1.2026.10
jar (~27 MiB), matching Studio's renderer version. Local secure rendering
produced 26 PNG/SVG pairs, four unchanged goldens and 4,281 GCC checks.
The 12-minute limit and Playwright dependency checks remain. Mirror speed
and the separate 22.7 MB browser dependency transfer still vary.

## Studio header projects · baseline 1a910e1

Adding an unrelated demo.c outside the selected folders broke automatic
header diagrams. Studio now uses the parser's file discovery and filters
before choosing default roots. Six runtime tests passed on the released
wheel, including exclusions, recursion, multiple folders and explicit
roots. Both released and candidate workers matched 137 native diagrams.
The installed CLI and API matched with an explicit header root.

Six alternating warm Chromium pairs over 15 projects measured medians
306 → 331 ms with overlapping ranges. Automatic selection adds a discovery
pass that stops at the first selected .c file. Recheck the internal
discovery helper against the final wheel before updating Studio.

## Overlapping source folders · baseline 2dadc46

An explicit disk path now uses the first folder that discovers it after
recursion and filters. Previously a parent could hide a nested folder's
valid selector. The installed API, CLI and candidate Chromium worker agreed
on four GCC-valid variants with the header link intact. 671 installed
tests passed and all 137 baseline diagrams matched. Until release, use
the unique basename in Studio when a nested path fails.

Six alternating warm pairs on EPYC 9V45, one worker, 601 files, 300
explicit roots in overlapping folders. Median load and run 180.34 → 171.85
ms, peak RSS medians 20,524 → 20,590 KiB. Timing ranges overlapped and
output hashes matched.

## Saved-stage overrides · baseline 6904e3b

After saving DMA=0, `generate -DDMA=1` silently returned Poll instead of
StartDMA. The CLI now rejects explicit defines on transform/generate and
external transformation rules on generate (exit 2, no output changes).
Shared configs still work. A changed project_name still requires a full
build, as verified with Alpha → Beta. Ten alternating installed CLI pairs
for unchanged generate --stdout on a three-file project measured medians
63.64 → 65.96 ms (ranges 60–77 and 58–75 ms).

675 installed tests passed. Candidate wheel SHA-256
`944883e87e584abf9dbb12274e2a89a884fb7284223efa54bf789a09c15eb81b`
matched native output in Chromium on 137 baseline diagrams, two GCC-checked
DMA builds, four overlapping-root and three register variants. Unconfigured
qualifiers still warn. This local wheel has the development version label.

## Saved project names · baseline db0b121

Offline generate after Alpha → Beta previously kept Alpha in the filename,
start directive and title. Explicit names now match a fresh build on raw
and transformed snapshots. Omitted names retain saved metadata. Generate
leaves both JSON inputs intact. Transform persists the override and keeps
the raw input. Unsafe template output paths still fail before writes.
Ten alternating offline CLI pairs on a two-file project measured medians
106.40 → 108.53 ms (ranges 99–119 and 95–133 ms).

678 installed tests passed. Candidate wheel SHA-256
`b47b70bab502079557930f482561462469e4d0782777b78cd9deb50ee2affc7c`
matched native diagrams in Chromium for 137 baseline diagrams and 11
variants including both names. Studio runs full builds only.

## Reused file filters · baseline b88640d

A reused Project kept rendering internal.c after exclusion. The matcher
now refreshes both compiled lists on edits and rejects invalid patterns
before writing. Disk and memory matched fresh runs through four changes.
679 installed tests passed. CLI bytes matched across three hash seeds.
Candidate Chromium matched native output on all 137 baseline diagrams
and 15 further variants. The deliberately excluded header warned as expected.

EPYC 9V45, one worker, 601 GCC-checked files, 300 explicit roots, identical
hashes. Six alternating pairs measured medians 117.22 → 127.95 ms, a
20-pair repeat 111.38 → 107.45 ms (median peak RSS 22,062 → 22,076 KiB).
No consistent speed change. Next issue: parse accepts --transform but
does not persist its rules for the later transform command.

## Explicit stage options · baseline e524218

Parse previously accepted a rules file, and later stages silently showed
run instead of Public_Run. Both rule aliases now fail on parse and
generate before opening valid, malformed or missing rules. Misplaced
layout and worker options also fail with exit 2. Existing files stayed
byte-identical. Shared configuration and inspection still work. Applying
rules during transform matched a full build and the Python API.

689 installed tests passed, including the guide commands. Candidate
Chromium matched native output on 137 baseline diagrams and 16 variants.
Ten alternating full CLI pairs on a single C file with a define, rules,
template and variable measured medians 99.41 → 103.20 ms (ranges 87–115
and 85–179 ms). No reliable performance change.

## Source global definitions · baseline d8783d7

GCC C11 and nm confirmed one initialized ready, one local ticks and an
imported remote. Source sections previously listed four ready entries,
two ticks and a remote definition. They now show each matching definition
once, retain initializers and distinguish array parameter static from
object storage. Headers and model declarations remain available.

691 installed tests passed. CLI bytes matched across three seeds, saved
generation and API. Chromium matched 137 unchanged diagrams and 19 variants.
Ten alternating pairs on EPYC 9V45, one worker, 601 GCC-checked files.
All 300 diagrams now omit the import and show one counter (previously zero
correct). Median 173.93 → 168.63 ms, overlapping ranges, median peak RSS
20,652 KiB both. Distinct type spellings remain separate. Next: a static
header prototype can mark an unrelated same-name source function public.

## Internal linkage · baseline 98b7e01

Static header names no longer publish unrelated source functions or globals.
The project index checks inherited linkage through recorded includes even
at diagram depth zero. External declarations still match by C symbol name,
independent of argument names. This does not validate C type compatibility
or distinguish mutually exclusive branches without configured defines.

GCC C11 and nm confirmed local and external reset/count pairs. 693 installed
tests passed. Three projects matched saved regeneration, API, CLI across
three hash seeds and Chromium. Studio also matched 137 unchanged diagrams
and 19 earlier variants. Ten alternating pairs on EPYC 9V45, one worker,
601 UART files plus an unrelated private header with 300 static prototypes.
Correct source visibility 0 → 300 of 300. Median 116.76 → 115.80 ms,
median peak RSS 20,652 → 20,780 KiB. No speed claim. Next check linkage
when an umbrella header supplies prototypes to a shared child.

## Nested declarations · baseline 51c8759

An extern in a child header no longer publishes unrelated definitions when
all its consumers supply internal linkage. Any independent public consumer
preserves the export. GCC C11 and nm confirmed both local and external
reset/count pairs. GCC rejected the reversed extern then static order.
This assumes valid C and complete active includes. No model change.

694 installed tests passed. API, saved generation, CLI across three hash
seeds and Chromium agreed on three cases. Studio retained 137 baseline
diagrams and 22 other variants. Ten alternating pairs on shared EPYC
9V45, one worker, 604 files (300 UART modules and a private consumer).
Correct source visibility 0 → 300 of 300. Median 289.07 → 251.58 ms,
median peak RSS 21,306 → 21,180 KiB. Load varied too much to infer speed.
Next check active include records under conditional builds.

## Active undef in overview · baseline f0e30f1

GCC -MM showed a shared header needs different dependencies in two targets.
One model per file cannot preserve both. Use separate source selections and
explicit flags. No cross-file macro import. Fixed a local error where the
default overview selected debug after #undef TRACE. GCC C11 and nm showed
release and restored. Unknown guards retain their existing overview behavior.

696 installed tests passed. CLI across three hash seeds, saved generation,
API and Chromium matched for three configurations. Studio retained 137
baseline diagrams and 25 earlier variants. Ten alternating pairs on EPYC
9V45, one worker, 601 GCC-checked files. Correct release diagrams 0 → 300,
median 71.57 → 77.73 ms with added record output, median peak RSS 19,758 →
19,760 KiB. Identical-output defined(TRACE) control 78.18 → 76.32 ms,
19,764 KiB both. No speed claim. Next investigate false source definitions
when a local macro expands to extern.

## Storage macros · baseline 5d9da0e

Explicit builds resolve one extern or static in existing three-word
specifier lists. Alias conflicts and unknown lists remain unexpanded.
GCC C11 and nm confirmed an imported remote, initialized ready (GCC
warns on initialized extern) and local symbols with API=static.
No cross-header state. Next assess the unsupported static inline idiom.

699 installed tests passed. CLI across three hash seeds, saved generation,
API and Chromium agreed on three configurations. Studio retained 137
baseline diagrams and 28 earlier variants. Ten alternating pairs on EPYC
9V45, one worker, 601 GCC-checked UART files. Correct import omission
0 → 300 diagrams. Median 141.38 → 136.37 ms, literal extern control
127.83 → 119.67 ms. Median peak RSS 20,652 KiB throughout. Candidate
output matched the literal control byte for byte. No speed claim.

## Inline helpers · baseline d8ee978

Explicit builds expand inline spellings and _Noreturn within existing
three-word declaration lists. GCC C11 preprocessing and nm confirmed local
and external add variants. 708 installed tests passed. API, regeneration,
CLI across three seeds and Chromium agreed on three profiles. Studio kept
137 baseline diagrams and 31 earlier variants.

602 GCC-checked UART files, EPYC 9V45, one worker, two ten-pair alternating
runs with reversed starting order. Correct private helpers 0 → 300. Pooled
median 177.85 → 177.35 ms, median peak RSS 20,920 → 21,048 KiB. Candidate
matched literal output. Literal code retaining an unused inline macro
took 163.32 → 183.27 ms, RSS 21,048 KiB both. Removing that macro gave
214.34 → 197.75 ms over ten pairs. Shared load varied, no speed claim.
Next profile scanning when supported macros are defined but unused.

## Unused declaration macros · baseline d279824

Skip word scanning only for regions without backslashes or any current
macro name, with at most 16 definitions. The full scanner handles possible
matches, splices and larger tables. 711 installed tests passed. Saved
generation, CLI across three seeds, API and Chromium agreed at 3, 16 and
17 names. Studio retained 137 baseline diagrams and 34 prior variants.

GCC-checked 100 device pairs (.c/.h), 100 status-bit updates per function,
LOCAL=static inline, TRACE=0, HW_REV=2. Installed Project.run, one worker
pinned to CPU 5 on shared EPYC 9V45. Two ten-pair alternating runs with
opposite starts after warmup. Median ms with literal helpers 80.20 → 36.49
and 79.97 → 33.79. Median peak RSS 18,376 → 18,244 and 18,376 → 18,242 KiB.
Used LOCAL control 81.69 → 80.99 and 70.11 → 71.42 ms, RSS within 2 KiB.
Sorted diagram JSON SHA-256 in every case:
`5c801805deaf45870c6d6da62e1fbcba9d5ce71881468ce35b139691fe1507e3`.
Next assess representative large profiles before expanding the probe limit.

## Numeric build flags · baseline 49105cb

Keep 16 probes. Count identifier-led replacements, including aliases, so
numeric flags still select conditions without forcing declaration scans.
714 installed tests passed. Saved generation, CLI across three seeds, API
and Chromium matched at 17, 64 and 256 names plus 137 baseline diagrams
and 37 prior variants.

Same 200-file device workload and hash as above, CPU 5, eight alternating
pairs after warmup per profile. Two specifier names, remaining flags numeric.
Median Project.run ms (unused / 25% of sources using LOCAL / all using it).
Mixed profiles passed numbers as strings.

| Names | Unused | Mixed | Used |
| --- | --- | --- | --- |
| 15 | 33.9 → 35.0 | — | 76.7 → 75.5 |
| 16 | 33.8 → 29.7 | — | 82.4 → 79.9 |
| 17 | 87.4 → 44.9 | 69.7 → 41.6 | 71.4 → 71.3 |
| 64 | 70.7 → 30.7 | 75.2 → 43.8 | 70.7 → 70.8 |
| 256 | 82.4 → 34.4 | 77.3 → 48.5 | 77.5 → 69.6 |

Median peak RSS changes ranged from −134 to +32 KiB. 602-file UART control
with 96 numeric strings and active inline helpers, ten pairs, identical
SHA-256 44ff66c6…e02cc32eb, 144.4 → 143.5 ms and 21,184 → 21,176 KiB.
No consistent all-used gain. More than 16 candidate names still fall back.
Next revisit downstream integration with the accumulated release candidate.

## Downstream smoke test · baseline e02031f

Temporary four-file littlefs v2.11.3 (6cb4e865), no vendored code. PyPI
2026.3.0 wheel e6665c64 and candidate ad48103c (SHA-256 prefixes) matched
GCC for read, write only outside LFS_READONLY, and lfs.h → lfs_util.h.
With LFS_DEFINES=board.h, GCC -MM also listed board.h. Both release and
baseline omitted it. Explicit builds now resolve two-step stringification
of a whole unquoted header path. General function macros remain unsupported.

719 installed tests passed. CLI, API, saved generation and Chromium matched
eight variants (two profiles × optional header × rename), 137 baselines
and 40 prior variants. Staged CLI and check --up-to-date passed. Candidate
read released snapshots with a legacy warning. Rebuild on downgrade because
2026.3.0 rejects include_order. Ten alternating pairs, EPYC 9V45 CPU 5,
read-only rename Project.run median 24.83 → 23.87 ms, median peak RSS
20,040 → 20,054 KiB, unchanged hash. No speed claim. Next assess diagnostics
for active includes outside the supported subset.

## Skipped includes · baseline 9fd56e3

GCC -MM resolved a function macro returning "board.h". The installed CLI
silently omitted it. Explicit builds now log skipped active operands with
source and line during existing include collection. No extra scan. Unresolved
literal headers keep their previous behavior. Overview mode cannot reliably
select nested branches. Studio uses the location when the package supplies it.

721 installed tests passed. API logs, CLI JSON and diagram stdout verified.
Chromium placed separate unsupported and missing warnings on lines 6 and 7
of src/é.c and cleared them after correction. 137 baseline diagrams and 48
variants matched, including eight littlefs cases. Released wheel retained
the four ordinary littlefs variants. Ten alternating littlefs read-only rename
pairs on EPYC 9V45 CPU 5, median 17.10 → 16.30 ms and median peak RSS
20,056 → 20,058 KiB. Unchanged hash, no speed claim. Next check warning
delivery across parallel worker start methods.

## Worker diagnostics · baseline 2b1407c

Skipped includes travel with each file result. The caller logs in discovery
order without changing handlers. Per file, 50 details then one suppression
notice. Failed chunks can lose pending notices. 723 installed tests passed.
Two workers, fork and spawn: parent received 2,000 ordered warnings versus
zero before. Sandbox denied forkserver startup, serial recovery delivered
all 2,000. CLI JSON, diagram stdout and warning streams matched jobs=1.
Chromium matched 137 baselines and 48 variants plus warning recovery.

Project.run on 100 device pairs as above, 0 or 20 skipped includes per C
file. EPYC 9V45 CPUs 4–6, two eight-pair series with reversed starts.
Same diagram hash 5c801805…1507e3. Median ms before → after, both series:

| Workload | Serial | Two fork workers |
| --- | --- | --- |
| Ordinary | 33.8 → 37.0, 36.3 → 38.1 | 51.3 → 53.5, 40.5 → 39.6 |
| Warnings | 59.7 → 63.2, 49.3 → 49.2 | 66.7 → 61.1, 52.9 → 50.6 |

Median peak parent RSS rose by up to 382 KiB and largest child by up to
82 KiB. Timing varied, no speed claim. Next verify real forkserver delivery
in an environment that supports it.

## Studio warning overflow · baseline 3510b50

Studio now reports 50+ only after observing another warning. It preserves
50 navigable details, shows errors first and resets the panel on rerun.
Released and candidate workers in Chromium covered 0/1/49/50/51/1,000
warnings and recovery. Candidate kept the error after 50 and 51 warnings.
Desktop and 390 × 844 touch navigation reached line 50. 16 Node tests,
30 browser tests and candidate parity with 137 baselines and 48 variants
passed. No Python library change.

Two opposite-order trials, 11 warm runs each on the shared EPYC host.
Median worker time for 1,000 missing headers with the released wheel
18 → 23 and 24 → 22 ms. Candidate skipped include expressions 16 → 15
and 15 → 13 ms. Clean builds 3–5 ms. No throughput claim. Failed parallel
batches can still lose pending notices. Preserve the original parse error.
Next check downstream CI dependency resilience after the Maven 429.

### 47 · Verify cached PlantUML before rendering

Main runs 52344796549 and 52349264006 hit Maven HTTP 429. Workflow 02
now caches just the jar by version and digest, without fallback keys.
Local Linux shell step, one sample excluding Actions cache transfer:
4.877 s cold from Maven, 0.039 s warm with curl disabled. Injected downloads
replaced corrupt bytes and a symlink with the verified jar. A bad replacement
failed before installation. Cold runs still depend on Maven. No package
change. Next check a main-to-PR cache restore and the usual release gates.

### 48 · Incomplete C input

A sensor driver with an unfinished block comment on line 3 failed GCC,
yet the prior CLI published a function inside it and replaced both models
and the diagram. Check suspect endings with the existing lexer before
branch selection. The installed CLI now preserves all three files. Both
Python entry points and candidate Chromium report line 3, and the worker
recovers on the next build. 731 installed tests passed. All 137 baseline
diagrams and 48 browser variants matched. Eight paired single-worker runs
on 100 device pairs (median ms, peak RSS KiB): ordinary 24.0→25.4,
19184→19176, with 2000 warnings 41.8→43.0, 19856→19816. Identical hashes.
This catches incomplete comments, not arbitrary C syntax errors. Recheck
the released Studio wheel after publication.

### 49 · Escapes across physical lines

The previous wheel lost ok() in 12 GCC C11 cases (escaped quotes and
comment markers, LF/CRLF, legacy and explicit builds). Shared literal
matching now handles a splice inside an escape. The grammar receives
the logical literal with line padding for later diagnostics. Ordinary
continuations retain their spelling. All 12 passed via installed API,
CLI and candidate Chromium. 748 installed tests passed, 137 baseline
diagrams and 48 prior browser variants matched. Two sets of eight paired
200-file builds, median ms: 40.2→39.4 and 40.5→41.2, peak RSS 19176 KiB
both. With 2000 warnings: 97.6→84.8 and 68.3→69.6. Identical hashes,
no consistent speed change. Recheck the release wheel in Studio.

### 50 · GCC continuation whitespace

The prior wheel retained ok() in 24/48 cases. Normalizing only spaces
and tabs between a backslash and newline restored 48/48 via installed
API, CLI and candidate Chromium, including escaped quotes and CRLF.
GCC gnu11 accepts these extensions with warnings. C11 with -Werror
rejects them. Checked character literals and real unterminated comments
at line 4. 761 installed tests passed. All 137 baseline diagrams and
60 previous browser variants matched. Two sets of eight paired 200-file
builds (median ms): 28.7→28.4 and 24.0→24.5, peak RSS 19176 KiB both.
With 2000 warnings: 44.4→46.9 and 41.2→42.1. Output hashes matched.
Recheck the versioned wheel against Studio and confirm the daily gate
before any milestone release.

### 51 · Unfinished literals in selected code

GCC rejected three sensor edits that the prior CLI published. On grammar
errors, check selected C text for unmatched string or character quotes.
The installed API and CLI report the opening line and preserve prior CLI
models and diagram. Disabled branches still build. Candidate Chromium
at 390×844 navigated to line 2 and recovered after both edits. 782 installed
tests passed. All 137 baseline diagrams and 108 browser variants matched.
Two sets of eight paired 200-file builds (median ms): 36.9→37.8 and
42.4→44.2, peak RSS 19170–19176 KiB. With 2000 warnings: 62.8→62.6 and
62.9→63.6. Identical hashes. This does not validate discarded directives
or opaque function bodies. Repeat editing checks on the released wheel.

### 52 · Explicit directories on snapshot commands

With a three-file sensor project, YAML defines and a rename, a typo in
the second -s let transform succeed and generate --stdout emit 328 stale
bytes. Both CLI stages now validate explicit directories before writing.
The installed CLI exits 1 with empty diagram stdout. Config-only and
Python snapshot replay still work offline. Valid paths do not prove source
freshness. Rebuild after changes. 784 installed tests passed. All 137
baseline diagrams and 108 prior browser variants matched. Ten paired CLI
runs per trial, median ms: 99→90 and 120→120, same bytes, no speed claim.
Repeat valid and missing -s checks with the versioned release wheel.

### 53 · First-run source directories

Previously init -s api.h wrote a config that failed check. The installed
CLI now rejects files and missing directories before creating anything.
The suggested init -s . --root api.h passed check and rendered the header.
Nested JSON and YAML projects with spaces matched across CLI, API and
candidate Chromium. Existing files survived repeat init. 788 installed
tests passed, 137 baseline diagrams and 108 prior browser variants matched.
Two trials of ten paired init runs, median ms: 72.9→76.2 and 66.9→64.8.
No consistent speed change. Directory existence does not guarantee matching
sources. Repeat init and check on the versioned wheel before release.

### 54 · Starter output paths

Previously init -o api.c succeeded and check immediately rejected the file.
Reuse output validation before creating starter files or directories. Guard
against blocked ancestors and conflicts with the planned config, template
and models in both starter profiles. The CLI rejected eight invalid paths each
for nested YAML and JSON. A new path with spaces through a directory link
passed check without creation, then built byte-identically to the API.
Repeated init preserved existing files. 799 installed tests, 137 baseline
diagrams and 110 Chromium variants passed. Two ten-pair init trials,
median ms: 60.6→62.1 and 85.0→94.2. Recheck the packaged starter flow
before release. Run check with the chosen profile to validate actual outputs.

### 55 · Header-only integration and migration

The two littlefs v2.11.3 headers gave a generic no-diagram error using
the Python quick reference and CLI defaults. The hint now gives tested
header selectors only for implicit roots. Their two diagrams matched
Studio's automatic selection. With the four core files, default, read-only,
thread-safe and no-malloc profiles covered all 33/21/33/32 exported lfs.c
function names from GCC/nm. Header declarations can exceed linked symbols.
801 installed tests, 137 baseline diagrams, 110 previous browser variants
and five littlefs cases passed. Two sets of eight paired no-malloc builds,
median ms 24.9→27.6 and 28.3→21.9, peak RSS 20804–20812 KiB. Same bytes.
Temporary fixture only. Repeat these checks on the versioned wheel.

### 56 · Empty export annotations

With explicit definitions, inih r58 now shows all four header returns as
`int` instead of `INI_API`, matching GCC with `-DINI_API=`. Empty object
macros and whole aliases disappear. Mixed lists containing empty aliases
remain opaque. Header macros still need explicit settings across files.
With version flags, cJSON v1.7.19 exposed 78 header APIs. The 79th GCC
symbol is declared only in the source. Both temporary projects passed
installed CLI check/build, API and Chromium worker comparison.
Setting `CJSON_CDECL` empty restored five callback fields. Empty replacements
keep adjacent tokens separate, including `+API+`.
804 installed tests, 137 unchanged diagrams and 115 prior browser variants.
Eight paired single-worker runs against 39f1f94, median ms / peak RSS KiB
(median) for inih 2.96/18992 → 2.91/19014 and littlefs no-malloc
20.11/20796 → 19.54/20814. No speed claim. Recheck the versioned wheel.

### 57 · Header-defined build checks

GCC accepts cJSON v1.7.19 and imports the header version 1.7.19. Missing
or wrong profile values now report the source error once at line 121.
A conditional error after an active include reminds users to check defines.
This does not infer the cause or share state between files. Correct flags
and an empty calling convention restored output in CLI, API and Chromium.
Failed builds preserved the prior diagram. 808 installed tests and 137
unchanged baseline diagrams. Against 6293f45, 32 alternating single-worker
cJSON build pairs gave median 14.36 → 13.95 ms and median peak RSS
19636 → 19666 KiB, identical output. Shorter samples reversed direction.

### 58 · Identity return wrappers

Explicit builds unwrap simple line-leading return types under an active
same-file `#define API(T) T`. All 78 cJSON v1.7.19 header returns matched
GCC. Source definitions retain the spelling from the unseen provider.
The overview, visibility-attribute profile and inih r58 control stayed
unchanged. Installed CLI/API and Chromium agreed, 810 tests passed and
137 baseline diagrams matched. Against 50bbba7, 16 paired single-worker
runs gave median ms / peak RSS KiB (median) for cJSON 14.02/19672 →
14.26/19666 and inih 2.90/19012 → 3.15/19010. No speed claim.

### 59 · Split-line identity returns

All 48 libyaml 0.2.5 header APIs place the function name below the
wrapper. Looking ahead across whitespace now gives GCC's return types
without moving the name. The overview and Windows attribute profile
stayed identical to 139a489. CLI, API and Chromium matched, 811 installed
tests passed and 137 baseline diagrams were unchanged. In 16 alternating
single-worker pairs the median libyaml build took 18.54 → 18.06 ms,
median peak RSS 19992 → 19864 KiB. No speed claim. Comments between the
wrapper and name still leave the wrapper opaque.

### 60 · Embedded driver profiles

Bosch BME280 v3.5.1 retained both includes, all five device type links
and 11 exported functions. Explicit profiles now resolve fixed-width
integer macros in both callbacks and the status field. GCC agreed on
int8_t, int16_t and uint32_t. Select compensation flags explicitly since
headers do not supply flags to source files. Installed CLI/API and Chromium
matched across three profiles. 814 tests passed, 137 diagrams unchanged.
Skipping call replacements and distinguishing Doxygen from splices removed
an initial ~1 ms penalty. Two sets of 32 alternating 64-bit profile pairs
against 3bdb2dc gave median ms 7.92 → 7.79 and 8.23 → 8.16, median peak RSS
19244–19262 KiB. No speed claim.

### 61 · Multi-file driver profiles

Bosch BME280 v3.5.1 and its three measurement examples need separate
profiles with explicit compensation and interface settings. Sharing macro
state would conflate builds. Whole integer replacements now resolve
`signed char` and `int` in the device, callbacks and four bus prototypes.
GCC syntax and preprocessing checks covered four translation units per
profile, including an int32_t control. No hardware or linking test.
CLI, API and Chromium matched on all 12 diagrams. Studio reports quoted
stdio.h as absent from the workspace even when GCC finds it on the host.
817 tests, 137 unchanged baseline diagrams. Against 49c2189, 32 alternating
single-worker pairs gave median 13.11 → 13.03 ms and median peak RSS
19242 → 19230 KiB on the double profile. No speed claim.

### 62 · Studio quoted includes

Bosch examples quote stdio.h. GCC finds it on the host, while Studio can
only check project files. Warnings now distinguish an absent project name
from a matching name outside the model. No header whitelist or suppression.
Importing local headers and correcting source folders cleared the warnings.
375×812 touch and 1440×900 Chromium passed import, profile selection,
navigation to the active line, editing and PlantUML export. Seven worker
tests passed. Both 2026.3.0 and the 6aa8fcb candidate matched their own
native outputs on 137 baseline and 12 Bosch diagrams. Compiler search paths
remain unknown to the browser.

### 63 · Explicit empty profiles in Studio

With no literal quotes, Studio skipped include replay for `defines: {}`.
Only overview mode can take that shortcut. The candidate now reports
the missing stringified board.h at GCC line 7, ignores the inactive line 5
and clears the warning after import. The 2026.3.0 wheel does not resolve
this macro, so no warning is inferred. Both wheels matched native API/CLI
for absent, empty and populated profiles with and without the header.
Desktop and touch import, editing, profile selection and export passed,
as did 149 baseline and driver diagram comparisons per wheel.

### 64 · Stale diagram selection

After invalid YAML, choosing another old AUTOSAR diagram changed the
status to Generated and erased the error. Disable selection until a valid
run restores current output. Verified failure and undo on 375×812 touch
and 1440×900 Chromium. Six profile and gesture tests passed. Released and
candidate workers each matched 149 native diagrams. Multi-file import,
profile switch, edits, zoom, pan, SVG and PlantUML export worked. Reopening
the ZIP restored file and profile but selected the first diagram. Reselecting
the exported diagram gave identical bytes. Check selection persistence next.

### 65 · Studio ZIP diagram selection

Reopening a two-root ZIP reset zeta.puml to alpha.puml. The optional diagram name in the existing ZIP comment now selects only a regenerated output. On desktop and 375 px touch Chromium, the extended profile, active header and PlantUML bytes survived reopening. Missing, removed and malformed selections fell back to the first output. Invalid YAML disabled selection until recovery. Nine browser tests passed and both released and candidate workers matched their native outputs across 149 diagrams each.

### 66 · Local workspace recovery

Two tabs reported successful saves while the last snapshot erased the first edit. Saves and deletes now check the existing timestamp inside the write transaction. Reopening updates only picker recency. In desktop and 375 px touch Chromium the first edit survived reopening and the stale tab exported its own edit as ZIP. Conflicts require manual reconciliation. Reset and duplicate survived reload. Corrupt, duplicate-path, unsafe and binary-only archives left the current project intact, malformed comments were ignored, and both workers matched their native wheels on 149 diagrams each.

### 67 · Exports during profile changes

With 163 C headers and five rapid profile switches, an open Export menu downloaded nine bytes (`undefined`) under the previous filename. Studio now closes that menu when replacing the result or selection, leaving unrelated menus alone. The regression failed before and passed after. Desktop and 375 px touch Chromium verified cancellation, previous PlantUML, restart, current SVG and PlantUML, YAML recovery and saved profile/diagram restoration. Both browser workers matched their native wheels on 149 diagrams each.

### 68 · Large Model view

Studio now skips unchanged text while updating status. Local headless Chromium on shared EPYC 9V45, old/new then new/old, 403 headers (400 × 20 prototypes plus three roots), 77,652-byte ZIP, 3,112,957-character JSON, Live off. Across six batches of nine space insertions per build, median Playwright input through forced layout fell from 763–1,160 to 2.6–6.9 ms. Redundant text replacements fell from 27 to zero per run. Three profile switches took 3.00–4.01 s each before and 2.54–2.82 s after. Post-GC page JS heap was 11.2 vs 8.3 MiB, excluding workers. Local startup (3.0–4.23 s) and import including project creation (2.36–3.68 s) varied. Copy matched JSON export, an over-limit ZIP preserved the model and reopening retained profile and diagram.

### 69 · File selection with Live enabled

Studio now updates the selected row and rebuilds the tree on project refresh or when opening a hidden file. On the same 403-header ZIP and shared EPYC host as pass 68, local Chromium ran old/new then new/old, three batches of seven switches per run. Median synchronous click through forced layout fell from 24–29.5 to 3.1–4.4 ms (paint excluded). Tree child mutations fell from 8,526 to zero per run. Live edits through generation including debounce stayed at 1.29–1.31 s. Local startup took 2.43–2.96 s, import with project creation 2.30–2.34 s, final post-GC page heap 8.50–8.55 MiB excluding workers. Export and reload retained the edits.

### 70 · Studio worker model memory

Reuse the complete JSON from ProjectModel.to_bytes() inside the worker reply. In local Chromium, identical warmed workers on the same host ran Motor, BME280 and 402 sources (400 headers × 20 prototypes plus main.c and api.h). Pyodide WebAssembly capacity stayed at 30 MiB on controls and fell from 43.25 to 36 MiB on 402 sources in both orders. Doubling the generated headers reached 51.94 vs 43.25 MiB. This excludes browser and JS memory. Response hashes matched after removing timing and sorting top-level keys. Two runs of 12 warm requests per build on 402 sources gave median round trips of 746→766 and 864→716 ms. Time outside generation including messaging varied from 14 to 19 ms and page heap after GC stayed at 4.06 MiB. No general latency claim.

### 71 · Explicit roots in fresh builds

A filtered a/api.h silently rendered b/nested/api.h and passed check. Fresh builds and checks now verify source provenance after transformations, before writes. Bare names, in-memory inputs and saved-model replay keep logical selection. Regressions cover filters, disappearance between runs and filename swaps. Installed wheel: 820 tests passed. Candidate Chromium rejected the substitution and matched all 137 examples plus 12 Bosch BME280 v3.5.1 diagrams checked against GCC and CLI.

BME280 temperature root, Linux Python 3.12, jobs=1, 16 alternating fresh-process pairs per batch: median run time 9.41→9.83 and 10.87→13.04 ms, median peak RSS 19,230–19,294 KiB. Hash unchanged. Timing was noisy: 60 in-process pairs with the provenance check disabled/enabled gave 13.18/12.61 ms. The check alone averaged 3.25 µs for one root.

### 72 · Current-directory roots

Published 2026.3.0 and 7f554f9 accepted filtered `./api.h` and rendered a
renamed function from `nested/api.h`. Defer removing the prefix until
logical fallback. Fresh API builds and CLI check/stdout now reject both
slash styles. Bare names and offline snapshots retain logical selection.
Python Path objects already discard `./`, so use a string or absolute path.

822 installed tests passed. Candidate Chromium matched native output for
137 examples and 12 GCC-checked Bosch BME280 profile diagrams. Sixteen
alternating fresh-process temperature builds per wheel had identical output,
median 9.31 → 9.24 ms and peak RSS 19,262 → 19,264 KiB (median). No speed claim.

### 73 · Preserve tag and callback links after renaming

Renaming Bosch BME280’s read callback to the calibration tag spelling
lost two of five device dependencies on 2026.3.0 and 4c456b5. Reuse tag
qualification after type changes and rebind dependencies only when a tag
was qualified. All five links survive across three profiles, fresh and
saved renders. The candidate flags previous diagrams as stale.

An occupied qualified tag now fails before overwrite (review regression).
824 installed tests passed. Native and candidate Chromium matched across
137 unchanged examples and 12 transformed BME280 diagrams. GCC checked
the source profiles. Sixteen alternating temperature builds per wheel
gave median 9.83 → 9.76 ms and median peak RSS 19,304 → 19,264 KiB.
Unmodified control 9.33 → 9.27 ms, identical output. No speed claim.

### 74 · Keep C tag references aligned across rename stages

After the callback rename in pass 73, renaming the qualified Bosch
calibration tag to Calib moved the class and arrow but left stale field
and function types. Keep the tag keyword in references and update tag
metadata for subsequent rules. Filtering Calib before/after that rename
retained five/four device links respectively.

825 installed tests passed. Fresh and saved outputs agreed. Check flagged
all four stale DOUBLE diagrams and accepted regeneration. Chromium matched
native output for 137 unchanged examples and 12 transformed BME280 diagrams
across three GCC-checked profiles. Sixteen alternating temperature builds
per wheel gave median 10.56 → 10.61 ms and median peak RSS 19,260 → 19,342
KiB. No speed claim.

### 75 · Reject recovered arguments masquerading as globals

FreeRTOS-Kernel V11.1.0 (GCC POSIX port, seven kernel sources, timers and
mutexes off/on) exposed a false pvParameters global in timers.c. Ignore
the arguments between recovery fragments of an opaque invocation.
Keep valid grouped objects and function pointers. 826 installed tests passed.

With explicit definitions on sources alone and separately with GCC -E -P,
the models contained all 81/104 exported function names from nm. Fresh,
saved, CLI check and candidate Chromium agreed on 28 diagrams. The 137
examples stayed identical. Raw input still misses macro-generated private
tasks. Header guards depend on include context and preprocessing flattens
the graph. Sixteen alternating full-profile builds per wheel on EPYC 9V45
gave median 34.36 → 34.05 ms and median peak RSS 20,428 → 20,434 KiB.
No speed claim.

### 76 · Report skipped function wrappers

FreeRTOS V11.1.0 raw profiles recovered 102/103 and 137/139 GCC object
function names. Missing private task definitions were silent. Warn once
per file at the first wrapper with no recovered declarator, using the
existing worker result channel. CLI and Chromium located tasks.c:5748 and
timers.c:748 in the full profile. GCC -E -P recovered every compiled name
plus header helpers. Separately, overview header sets matched GCC -MM for
all seven roots in both profiles (71 root/header pairs each).

827 installed tests passed. Fresh, saved and candidate browser outputs
matched for 28 kernel diagrams. The 137 examples were unchanged. Two
16-pair full-profile runs gave 35.08 → 37.11 and 37.88 → 37.99 ms median
with median peak RSS within 6 KiB. No stable speed difference established.

### 77 · Preserve typedefs after standalone macros

In nanopb 0.4.9.1 a standalone assertion consumed the following typedef
as a global. Exclude typedef from possible declarator names after a type
macro. Restored pb_byte_t and 11 uses plus 3 declaration links across three diagrams per
profile. Consecutive unsupported assertions can still produce a false int
global. Expanded input loses header-based visibility (36 exports per profile).

828 installed tests passed. Source and GCC -E -P matched the 78/82 compiled
function names with default versus malloc and 32-bit fields. Source header
sets matched GCC -MM. Fresh and saved renders agreed. Chromium matched all
12 diagrams and 137 unchanged examples. CI check flagged all three stale
large-profile diagrams. Sixteen alternating large-profile builds per wheel
gave median 18.64 → 18.67 ms and median peak RSS 19,526 → 19,522 KiB.

### 78 · Keep synthetic type tokens out of global names

Consecutive assertions in nanopb 0.4.9.1 produced a fictitious int global.
Use the existing spelling map to reject substituted identifiers during
recovery. Both profiles retained the bytes field, all 14 incoming byte-type
links and 78/82 compiled function names. A lone unsupported invocation can
still affect a following type. Use expanded input to check such declarations.

829 installed tests passed. CI check detected all six stale source diagrams.
Fresh, saved and Chromium renders agreed on 12 source/expanded diagrams,
with 137 examples unchanged. Sixteen alternating large-profile builds per
wheel gave median 19.90 → 19.74 ms and median peak RSS 19,532 → 19,496 KiB.

### 79 · Avoid walking integer tables token by token

No new lone-macro failure reproduced on nanopb or FreeRTOS. Profiling
zlib v1.3.1 showed costly traversal of generated initializer lists. Read
plain integer tables directly before normalizing separators. Expressions,
comments, strings and syntax errors retain the grammar path.

830 installed tests passed. Both wheels produced identical models and
60 diagrams (15 roots, two profiles, raw and expanded). GCC matched
152/154 functions and 60/59 root-header pairs with explicit build macros.
Chromium matched native output and all 137 examples stayed unchanged.
Two 12-pair alternating runs on EPYC 9V45, single-worker Project.run,
gave default medians 85.1 → 76.7 and 81.4 → 73.3 ms. Compact medians
83.9 → 77.7 and 84.3 → 74.9 ms. Median peak RSS stayed near 22,000 KiB.
Three warm Chromium worker runs gave 354 → 200 ms median on default raw
input (sequential batches). No general speed claim for other workloads.

### 80 · Defer indexing explicit C names

The first anonymous record triggered a full syntax tree walk. Check whether
the generated base occurs in the source first. Index on a possible collision
or after four distinct bases to bound repeated scans. All 15 collision and
scaling controls through 1,250 nested records retained identical output.

831 installed tests passed. Both wheels matched all model and diagram bytes
for 88 zlib and FreeRTOS outputs. Candidate Chromium matched those diagrams
and 137 examples. Twelve alternating pairs on EPYC 9V45, single-worker
Project.run, gave compiler-expanded zlib and FreeRTOS medians of 192.7 →
169.1 and 86.5 → 76.9 ms. Median peak RSS fell about 0.25 MiB in both.
Warm Chromium worker medians (three runs, then reverse order) were 1157 →
856 and 1248 → 873 ms for expanded zlib, 532 → 446 and 556 → 423 ms for
expanded FreeRTOS. No consistent raw-source gain. Include context and
macro expansion remain separate concerns when choosing the input.

### 81 · Scan raw block comments in runs

Profiling put source region scanning among the largest raw parsing costs.
Skip to the first possible closing star before testing spliced delimiters.
All 279,936 seven-character comment bodies over six delimiter and whitespace
characters matched prior spans. The installed wheel passed 831 tests.
Native CLI, API, snapshot replay and freshness checks agreed on zlib 1.3.1,
FreeRTOS V11.1.0 and nanopb. Chromium matched their 100 diagrams and 137
examples byte for byte.

Twenty alternating fresh-process pairs on EPYC 9V45, single-worker
Project.run, gave raw medians of 68.5 → 65.3 ms (zlib default), 31.3 →
29.3 (FreeRTOS full) and 16.9 → 16.6 (nanopb large). Model hashes matched.
Median peak RSS changed by at most 22 KiB. Five warm Chromium worker runs
gave 218 → 204, 125 → 128 and 63 → 64 ms (nanopb small). Browser results
varied. Numeric macro scanning remains a separate profiling target.

### 82 · Simplify macro matching in plain source regions

One active zlib CRC region had 4,098 numeric words in 4,108 matches.
Without slash, quote or backslash, match complete word runs with the
existing replacement callback. Skipping numbers outright would change
low-level handling of malformed defines. All 100,000 differential cases
matched. The installed wheel passed 832 tests. Both Chromium wheels
matched 237 native diagrams, including zlib, FreeRTOS and nanopb.

On EPYC 9V45, alternating only the matcher over zlib 1.3.1 crc32.h,
four 20-pair batches across default and compact profiles improved in
79/80 pairs. Median preprocessing fell from 6.57–6.82 to 5.42–5.67 ms.
Peak traced allocation stayed near 1.17 MB. Fresh-process model hashes
matched across all four project profiles, median peak RSS within 42 KiB.
Compact warmed builds improved in 34/40 pairs. Default whole builds and
browser timings varied. No general speed claim.

### 83 · Reject malformed Python overrides

Project.load accepted variables=["ab"] as a=b, silently changing a zlib
diagram title. False could suppress overrides or leak TypeError. Require
mappings before merging defines and variables. Empty and read-only mappings
still work. Rejected calls preserved all prior CLI outputs.

839 installed tests passed. CLI freshness checks and snapshot replay agreed.
Chromium matched 237 native diagrams. Twelve alternating fresh-process pairs
on EPYC 9V45 with valid template variables and defines gave identical model
and diagram hashes. Median load plus read-only check was 92.0 → 86.7 ms
(zlib default) and 36.3 → 35.9 ms (nanopb large), peak RSS medians within
44 KiB. Timings are controls only.

### 84 · Isolate layout variables from build definitions

With a shared YAML anchor, --var PB_ENABLE_MALLOC=1 changed nanopb's
small build from 37 to 41 pb_decode.c functions. Project.load now isolates
layout edits and copies nested caller variables. The API and CLI retained
the 37 compiled symbols with an explicit root. Snapshot replay and CLI
freshness agreed. Direct edits to project variables still affect later runs.

841 installed tests passed. Chromium matched 237 baseline diagrams plus
the equivalent nanopb layout configured in YAML. Twelve alternating pairs
on EPYC 9V45 retained identical control model and diagram hashes. Median
load plus read-only check was 90.7 → 88.2 ms for zlib and 35.3 → 36.0 ms
for nanopb. Median peak RSS differed by at most 26 KiB. No speed claim.

### 85 · Keep legacy profile settings local

An unselected profile sharing YAML anchors dropped pb_encode.c and disabled
visibility grouping in every inherited nanopb view. Apply legacy defaults
in new section mappings, preserving explicit nested settings. Default,
decode-only and full views now match 78, 48 and 82 compiled functions.
Fresh, reused, saved and CLI freshness results agreed. Explicit roots,
variables, defines and external rename rules matched across API and CLI.

843 installed tests passed. Chromium matched 237 controls and eight profile
diagrams. Twelve alternating pairs on EPYC 9V45 retained identical control
hashes. Median load plus read-only check was 103.1 → 100.9 ms for zlib and
47.8 → 43.5 ms for nanopb. Median peak RSS differed by at most 52 KiB.
Shared host load varied. No speed claim.

### 86 · Preserve explicit working-directory root identity

With a second pb_decode.c outside the configured sources, both nanopb
profiles passed check --up-to-date against the wrong file. Keep existing
./ and .\ paths for the fresh-build identity check. Both now reject the
collision before writing. Basename selection, selected source paths and
offline replay still work. Verified inherited YAML from a separate CI cwd.

845 installed tests passed. Chromium matched 245 native diagrams on valid
inputs. Twelve alternating pairs on EPYC 9V45 retained control model and
diagram hashes. Median load plus read-only check was 87.9 → 88.4 ms for
zlib and 36.7 → 36.0 ms for nanopb, peak RSS medians within 34 KiB.
Portable file_specific keys still need forward slashes.

### 87 · Match file_specific paths across platforms

In two inherited nanopb profiles, backslash keys left five include links
instead of zero and one. Normalize only key separators before layer merges
and when resolving edited settings. Reject duplicate path spellings within
a mapping. Exact paths still precede basenames. Regexes remain unchanged.

847 installed tests passed. Both separator styles gave identical model
bytes, diagrams, CLI freshness and saved replay. Chromium matched 247
native diagrams. Twelve alternating pairs on EPYC 9V45 kept control hashes
unchanged. Median load plus read-only check was 84.0 → 83.3 ms for zlib
and 36.8 → 36.9 ms for nanopb, peak RSS medians within 42 KiB. No speed
claim. Paths remain source-relative without a leading ./ prefix.

### 88 · Distinguish top-level paths from basename rules

Leading ./ or .\ left five links in two nanopb views instead of zero
and one. Both BME280 profiles retained four links at depth zero. Apply
the same exact key to settings and roots. Nested relative spellings merge
across layers, while ./main.c stays specific to the top level. Bare names,
regexes, CLI root identity and parent components keep their semantics.

849 installed tests passed. Saved replay and CLI freshness agreed.
Chromium matched 251 native diagrams. Under variable shared load, twelve
alternating pairs with active overrides retained control hashes. Median
load and check on EPYC 9V45 took 106.7 → 106.4 ms for zlib and 51.5 →
47.4 ms for nanopb. Peak RSS medians differed by at most 2 KiB. No speed
claim.

### 89 · Reject include renames that merge distinct headers

Renaming pb_common.h to pb.h in nanopb silently reduced five include links
to three and passed freshness checks in both profiles. Use the existing
collision check with the renderer’s header identity. Alternate paths to one
header and explicit removal still work. Both CLI and API rejected the bad
rule before writing. Corrected rules restored five links and saved replay.

850 installed tests passed. Chromium matched 251 controls, rejected both
collisions and matched four successful builds around them. Twelve alternating
pairs with include renames on EPYC 9V45 retained model and diagram hashes.
Median load and check was 93.8 → 92.1 ms for zlib and 40.8 → 40.9 ms for
nanopb, peak RSS medians within 34 KiB. No speed claim. Cross-category
type renames can still create ambiguous names.

### 90 · Reject conflicting typedef names

Renaming zlib’s compress_func to config produced two config classes and
lost the callback link. Check surviving typedefs across aliases and records
in each changed file before rewriting references. Separate tags remain valid.
Both nanopb profiles previously passed a conflicting rename in CI check.
The installed API and CLI now reject it before writes, preserving prior
outputs. Corrected rules matched saved replay and Chromium in both profiles.

855 installed tests passed. All 137 example diagrams matched. Twelve
alternating single-worker pairs on EPYC 9V45 with valid typedef renames
retained model and diagram hashes. Median load and check took 86.9 → 87.3 ms
for zlib and 37.6 → 38.2 ms for nanopb, median peak RSS within 124 KiB.
No speed claim. This check does not infer collisions across files.

### 91 · Check typedef destinations across visible headers

In zlib 1.3.1, alloc_func → uInt across zlib.h and zconf.h silently passed
freshness checks with 42 of 44 usage links in both profiles. The include
graph now checks surviving destinations with different original names.
Independent files and repeated declarations retain their scope. Visibility
depends on modeled includes, so unseen compiler dependencies remain a limit.

857 installed tests passed. CLI and API preserved prior outputs on rejection.
Chromium matched both rejections and valid recovery. All 137 examples matched.
With valid renames, 24 alternating pairs retained model and diagram hashes.
Median wall/CPU ms on EPYC 9V45 were 129/108 → 115/104 for zlib and
51/50 → 53/51 for nanopb, peak RSS medians within 12 KiB. An initial
12-pair run was slower on both projects. No reliable speed conclusion.

### 92 · Reject NUL characters in decoded C input

With zlib’s inffast.h saved as unmarked UTF-16LE, inflate_fast disappeared
from both profiles while build and freshness check passed. Report the file
and physical line before preprocessing. This catches decoded NULs without
guessing encodings. Escaped C literals and marked UTF-16/32 still work.

859 installed tests passed. API and CLI preserved previous outputs. The
Chromium worker matched both errors and recovery. All 137 examples matched.
Twelve alternating single-worker pairs on EPYC 9V45 retained model and
diagram hashes. Median load and check took 94.1 → 95.0 ms for zlib and
39.2 → 41.6 ms for nanopb, median peak RSS within 120 KiB. Isolated NUL
searches took about 11 and 1 µs per corpus. No end-to-end speed claim.

### 93 · Stop generation on unresolved merge markers

In a split source/include BME280 fixture, both profiles accepted a Git
conflict at bme280.h line 85. Freshness checks passed with two APIs and
HEAD as a return type. GCC rejected the header. The existing token check
now reports the opening marker in selected code, excluding comments and
literals. This does not diagnose general incomplete declarations.

861 installed tests passed. CLI and reused Project preserved existing files.
Chromium matched both rejections and recovery. All 137 examples matched.
Twelve alternating single-worker pairs on EPYC 9V45 retained model and
diagram hashes. Median load and check took 87.0 → 86.0 ms on zlib and
37.3 → 36.5 ms on nanopb, median peak RSS within 68 KiB. No speed claim.

### 94 · Diagnose prototypes lost to incomplete records

Removing the closing brace and semicolon at nanopb pb_decode.h line 57
hid all 15 prototypes and made pb_decode private in both configured builds.
GCC rejected the header. Check file-scope recovery nodes for prototypes
parsed as fields of an unclosed struct or union. Report the opening line
(29) and first affected function. Ambiguous partial fields still recover.

866 installed tests passed. CLI, reused Project and Chromium rejected the
broken header in both profiles and overview. Disk outputs survived and
correction restored the original diagrams. All 137 examples matched.
Twelve alternating single-worker pairs on EPYC 9V45 retained model and
diagram hashes. Median load and check took 92.2 → 91.7 ms for zlib and
37.7 → 37.5 ms for nanopb, median peak RSS within 120 KiB. No speed claim.

### 95 · Recover parenthesized API names behind annotations

On Lua 5.4.7 (62 files), 26 of 154 public header function names matched
GCC preprocessing. The grammar read 128 as functions returning functions.
Recognizing built-in and local return types restored 122 names. Ambiguous
signatures now warn once per file. Explicit export definitions on the
three API headers gave all 154 names and byte-identical Chromium output.
The full unconfigured tree still differs across runtimes on 32/34 diagrams,
as before. Header line differences stayed identical. One source visibility
difference surfaced for a misparsed lua_Unsigned return in lapi.c.

868 installed tests and 137 unchanged examples. CLI check and saved replay
matched. Twelve alternating EPYC 9V45 single-worker pairs took 149 → 161 ms
median on Lua, 88 → 91 on zlib and 37.6 → 37.2 on nanopb. Control hashes
matched. Twenty more Lua pairs took 158.4 → 158.9 ms with median peak RSS
24918 → 24972 KiB. No consistent speed change.

### 96 · Align annotated return types across runtimes

On Lua 5.4.7, switching the same parser from UTF-8 to UTF-16 split
lua_newthread into a false global and a call. Retry affected file-scope
declarations with the opaque prefix represented by one type token, retaining
the original spelling and offsets. GCC confirmed lua_State * and lua_Unsigned
returns. Replaying all 62 files byte-for-byte, including lua.hpp omitted
from the earlier browser fixture, reduced differing diagrams from 32/34 to
zero. All three header views matched too. Overview recovers 148 of 154
public names. Explicit export definitions retain all 154 in the API view.

870 installed tests passed. CLI check, saved replay and 137 examples matched.
Twelve alternating EPYC 9V45 single-worker pairs took 157.7 → 163.6 ms
median on Lua, 96.0 → 97.1 on zlib and 37.9 → 40.0 on nanopb. Median peak
RSS stayed within 42 KiB. Control hashes matched. Other unsupported syntax
can still recover differently across runtimes.

### 97 · Recover annotated returns from named parameters

Reuse the file's type-name scan for simple named parameters, including later
prototypes. Exclude known function-like macros from this inference. Lua 5.4.7 overview now matches
154/154 GCC public names (previously 148). The six missing prototypes also
correct private visibility on their definitions. Explicit export settings
remain appropriate for ambiguous types and compiler-specific annotations.

872 installed tests passed. Native and Chromium agreed on 34 overview and
two sets of three header diagrams. Explicit exports and 137 example diagrams
were unchanged. CLI build, freshness check and saved replay agreed. Twelve
paired single-worker medians on EPYC 9V45, load and check in ms, were Lua
173.1 → 176.0, zlib 101.7 → 93.5 and nanopb 48.3 → 45.0. Median peak RSS
changed by at most 58 KiB. No speed claim.

### 98 · Preserve annotated signatures inside linkage blocks

Share the file-scope walk between recovery and extraction, including extern
"C" blocks. Keep signed and unsigned return spellings. SQLite 3.46.1 overview
missed eight GCC functions and dropped return tokens on 269 others. All 291
now match GCC names and preprocessed return types after removing the export
prefix. Overview includes eight optional APIs. Explicit empty defines still
give exactly 291 and identical bytes. Macro-generated names can still need
compiler preprocessing, especially when a macro shares a typedef name.

873 installed tests passed. CLI, saved replay, freshness checks and Chromium
agreed on both SQLite views. All 137 examples stayed identical. Lua retained
154 public names and restored three internal unsigned int spellings. Twelve
paired single-worker load/check medians on EPYC 9V45 in ms were SQLite
64.9 → 69.8, Lua 151.6 → 152.5 and zlib 100.8 → 99.8. SQLite recovery cost
2,384 KiB extra median peak RSS. Controls changed by at most 6 KiB.

### 99 · Reduce annotated header recovery memory

Release the original tree before reparsing and pass the completed buffer
directly to Tree-sitter. Two sets of 12 alternating single-worker load/check
pairs on EPYC 9V45 reduced SQLite 3.46.1 median peak RSS from 26,266 to
24,470 KiB and 26,260 to 24,472 KiB. Median times were 80.9 → 80.8 and
82.4 → 80.9 ms. Lua, zlib and nanopb RSS varied by at most 48 KiB.
No speed claim. All four model and diagram hashes matched their baselines.

873 installed tests passed. SQLite retained 291 GCC functions with matching
return types, 44 usage links and eight optional overview APIs. CLI build,
freshness and replay passed. Chromium matched native SQLite and Lua views
and 137 examples. Tree-sitter 0.23.2 also matched the SQLite overview.

### 100 · Keep opaque declarations separate from the next prototype

Lua 5.4.7 ltm.h:71 produced a global named LUAI_FUNC. GCC confirms it belongs
to the next prototype. Preserve the boundary for standalone uppercase wrappers ending
in a statement and warn once per file. Use compiler preprocessing to recover
wrapped declarations. Without them two Lua table definitions now appear
private. CLI and candidate Chromium agreed on the isolated line 71 warning.

874 installed tests passed. Native and Chromium matched 137 examples, Lua
(154 public names) and SQLite (291 configured functions). Two sets of 12 paired
single-worker load/check medians on EPYC 9V45 in ms were Lua 187 → 199
and 201 → 198, SQLite 110 → 148 and 101 → 112. SQLite slowed under
variable load despite no uppercase calls in its active grammar input.
Zlib and nanopb medians moved under 3 ms. Median peak RSS changed by
at most 124 KiB. Recheck SQLite timings on a dedicated runner.

Milestone gap: the SQLite PlantUML download matched native on desktop and
mobile, but the oversized preview reported a misleading config location.
Retest the final versioned wheel and refresh release notes before publishing.

### 101 · Separate preview failures from source diagnostics

SQLite 3.46.1 exceeded the renderer's 8192-pixel limit. Studio blamed
c2puml.yaml:1 even when the renderer failed to load. Preview errors now
open the current PlantUML. Limit messages suggest narrowing the view or
exporting. Actual YAML errors still navigate to their source.

Chromium at 375×812 touch and 1440×900 recovered from blocked renderer
loads. Candidate SQLite downloads matched native configured and overview
output (75,241 and 79,929 bytes). Bundled 2026.3.0 exports were unchanged
from the prior Studio build. They still differ from native 2026.3.0 on
sqlite3_value_double. Recheck the versioned wheel before release.
31 browser, 17 Studio unit and 874 installed Python tests passed.

### 102 · Fit a new preview loaded behind PlantUML

After pinch and pan, opening SQLite's oversized result as text and selecting
another header carried 396% zoom onto a 100-function diagram. Its height
reached 6,661 px on a 375×812 touch viewport. Request fit before checking
visibility so the existing resize observer completes it on reveal. Switching
views of the same image retains manual zoom.

Chromium matched manual fit on phone and 1440×900 desktop. SQLite exports
matched native candidate bytes and prior browser bytes for 2026.3.0.
Both runtimes preserved edits, selected diagram and downloads after ZIP
reopen. The regression failed before the fix (2,004 px in 537 px).
31 browser, 17 Studio unit and 874 installed Python tests passed.

### 103 · Prefer the project config over nested dependencies

Import order selected a vendor SQLite view instead of app.puml in a
106-file firmware ZIP. Prefer the shallowest conventional config. Equal
depth keeps import order. Existing selections and ZIP metadata still win.

Chromium with released and candidate wheels opened the application on
375×812 touch and 1440×900 desktop. Folder and ZIP imports, flag edits,
native CLI byte comparisons and ZIP reopen passed. The form edit took
0.83–0.96 s to appear in text. Through reopen, 23 taps or 18 clicks,
excluding picker interactions. Explicit vendor selection also restored.
32 browser, 17 Studio unit and 874 installed Python tests passed.
Duplicate basenames still require file filters before root selection.

### 104 · Duplicate input recovery

Bosch BME280 plus a second board's `common.h` exposed identical paths
relative to separate source folders. A diagram root cannot disambiguate
parser inputs. The diagnostic now explains when to use a common parent
and an explicit exclusion. Studio opens the config instead of a random
header, including with the released wheel. No implicit filtering.
The corrected CLI and API reproduced the selected header. All 137
baseline diagrams matched and 875 installed tests passed. Seven paired
single-worker checks under concurrent browser load preserved model and
diagram hashes. Median zlib / nanopb wall times were 184 / 92 → 180 / 113 ms
and median peak RSS stayed within 0.1 MiB. No speed claim.

### 105 · Flag conflicting local includes in Studio

GCC -MM on a modified BME280 example selected ../include/common.h at
humidity.c:12. Excluding it brought in OtherBoard from other/common.h
without notice. Studio now warns at that active quoted include and names
both paths. Correcting the filter clears the warning. Model keys, saved
edges and output names still require unique basenames. Native consumers
must verify their filters. Compiler search paths remain outside this check.

875 installed tests and 137 candidate browser diagrams matched expectations.
Seven warm Chromium worker runs per filter on the same input gave median
conflicting / corrected times of 44 / 45 → 40 / 46 ms. Both outputs stayed
byte-identical to native. No speed claim.

### 106 · Native filtered-header diagnostics

The modified BME280 humidity example previously produced OtherBoard with
empty CLI stderr despite GCC -MM selecting ../include/common.h. The parser
now reports both paths at line 12 using active quoted include positions and
filtered inputs. Correcting the filter clears the warning. Studio deduplicates
the native report. No extra file reads, model schema changes or implicit filters.
Unscanned directories and compiler search paths remain outside native checks.

877 installed tests passed. Chromium matched 137 baseline diagrams and both
firmware outputs. Twelve alternating single-worker checks under browser load
on EPYC 9V45 preserved model and diagram hashes. Median wall times in ms
were zlib 143 → 144 and nanopb 71 → 68. Median peak RSS rose by at most
110 KiB. No speed claim.

### 107 · Reproducible upstream qualification

The previous upstream runs were manual. Workflows 02 and 10 now exercise
the installed wheel against pinned Lua, SQLite (public header), zlib and
nanopb inputs. See [scope and reproduction](docs/benchmarks.md). FreeRTOS
and Bosch are still separate audits. No upstream source trees are shipped.

Offline replay on EPYC 9V45 matched GCC for 154 Lua public names, 291 SQLite
return signatures, 230 definitions and 68 root-to-header memberships.
Median native load through render times in that order of projects were
168, 52, 77 and 21 ms. CLI and candidate Chromium matched all 53 outputs.
877 installed tests passed. A corrupt cache failed verification.
Three focused views rendered as SVG and PNG. The SQLite view escapes
double pointers that PlantUML can interpret as bold in default signatures.

### 108 · Embedded compiler profiles

FreeRTOS-Kernel V11.1.0 POSIX with timers and mutexes recovered 137/139
GCC definitions. Both private macro tasks remain scored as misses (F1
0.9928). A simulated third miss, vTaskStartScheduler, failed qualification.
Bosch BME280 v3.5.1 double precision matched 39 definitions and 11 transitive
header memberships. Its focused device view rendered both expected type links.

Offline installed-wheel replay passed 877 tests and matched CLI and Chromium
on 64 diagrams. Two five-sample batches on EPYC 9V45 gave kernel medians of
33 and 80 ms and Bosch medians of 9 and 15 ms under varying concurrent load.
Peak RSS stayed below 21 MiB for both. No speed claim.

### 109 · Literal double pointers

PlantUML hid both double pointers in SQLite’s sqlite3_prepare_v2 as bold markup.
Escape repeated pairs in default declarations after shortening. The gallery now
uses default signatures and checks rendered SVG text. PNG confirmed both pairs.
878 installed tests passed, 137 example diagrams unchanged. Offline native
and Chromium agreed on 64 diagrams. Only two Lua views and one SQLite view
changed, exclusively by adding escapes.

### 110 · Verify compiler-expanded task signatures

The seven raw FreeRTOS units lack the port macro body (137/139). Separately
gate both private task signatures via GCC preprocessing and installed CLI
stdin (2/2). A renamed output failed the comparison. Raw median 54.8 ms
(38.1–58.8), 20.9 MiB peak on EPYC 9V45, Python 3.12.16. All 64 raw
diagrams unchanged across six projects and matched Chromium. 878 tests passed.

### 111 · Skip ordinary C between directive markers

Literal regex prefixes and first-character dispatch reduced median region
scanning over 15 alternating pairs (EPYC 9V45, Python 3.12.16). Lua 20.9→18.9,
zlib 12.5→11.2 and FreeRTOS 13.8→9.8 ms. Full builds were noisy over 30
same-core pairs. Lua 148.4 (134–303)→148.9 (134–375) ms, FreeRTOS 89.6
(47–167)→81.0 (58–164) ms. No general speed or RSS claim. Matched 20,000
differential inputs, six project models and 64 native/CLI/Chromium diagrams.
878 installed tests passed.

### 112 · Keep opaque tags within a translation unit

An unrelated C file supplied the only State definition and produced a false
User → Private edge. Require a shared translation unit for unique tag bindings,
retaining later completions and bounding repeated graph walks. GCC C11, CLI
freshness, JSON and Chromium verified both cases. 880 installed tests passed.
137 examples and 64 upstream diagrams unchanged. Parsing dominated profiling.
14 alternating same-core pairs (EPYC 9V45, Python 3.12.16) gave Lua medians
147 (132–200)→143 (133–198) ms and zlib 83 (69–160)→84 (72–106) ms.
No reliable end-to-end speed gain.

### 113 · Preserve valid late completions despite disconnected tags

A second, unrelated State definition erased the original dependency. Model
and renderer now share a fallback for completions in the same translation
unit. Six GCC C11 cases checked bare and typedef-backed tags, later sibling
headers and conflicting consumers through CLI/API and Chromium. 882 installed
tests passed, 64 upstream and 137 example diagrams unchanged. Declaration
extraction dominated Lua. Across 14 same-core pairs (EPYC 9V45, Python 3.12.16),
Lua took 168 (148–393)→168 (136–242) ms, zlib 72 (68–131)→74 (67–81) ms.
No reliable speed change.

### 114 · Resolve conflicting tag completions per diagram

Earlier and later consumers of a shared opaque tag now retain their own
links. The combined view omits the disputed edge. Verified eight GCC C11
cases with renames, JSON, installed CLI/API and Chromium, plus stale snapshot
replay. 884 tests passed, 137 examples and 64 upstream diagrams unchanged.
100/400/800 consumer renders took 5/20/42 ms median. Lua full builds across
14 alternating pairs took 135→136 ms (EPYC 9V45, Python 3.12.16).

### 115 · Qualify the expanded SQLite implementation

Reuse the verified SQLite 3.46.1 archive. GCC 14.2 produced 90,357 lines.
Matched 2,534 function definitions by name and linkage and six selected
pointer relationships. Negative controls caught altered linkage and edges.
Offline wheel median 613 ms (566–661), 78.1 MiB peak on EPYC 9V45, Python
3.12.16, excluding preprocessing. Chromium matched all 65 diagrams. The
original 64 stayed identical. 884 tests passed. Raw macro coverage remains
separate from this compiler-expanded check.

### 116 · Preserve return types after opaque prefixes

Recovered 19 lost Lua return types across five diagrams. Raw helpers already
rendered private, but their header supplies static storage. GCC checks now
separate 154 public names, 339 external definitions plus 19 raw non-static
extras, and 339/339 after expansion. 885 installed tests passed. 65 diagrams
matched Chromium and 137 examples stayed identical. Lua median 147→145 ms
over 14 alternating pairs (EPYC 9V45, Python 3.12.16), no speed claim.

### 117 · ASCII conditions in explicit profiles

Lua 5.4.7 lctype.h:21 failed on `'A' == 65`. The five-file slice now
selects llimits.h like GCC, with identical API, CLI and Chromium output.
Full Lua still needs preprocessing for function-like calls. Raw and expanded
scores stayed separate. 890 installed tests passed, 65 upstream and 137
example diagrams unchanged. Repeat medians in ms over 14 alternating pairs
(EPYC 9V45, Python 3.12.16) were Lua 185→174 and zlib 96→92. Shared-host
variance and mixed first-run results preclude a speed claim.

### 118 · Skip ordinary runs during source checks

Expanded SQLite load through diagrams (EPYC 9V45, Python 3.12.16, one CPU,
two warmups, 12 alternating pairs per order) fell from 802→722 and
763→705 ms median. Faster in 20/24 pairs, overlapping ranges, peak RSS
71.6→72.0 MiB. Smaller controls varied, including zlib 100→100 and
76→83 ms. Diagnostic matches and offsets agreed on all seven inputs and
20,000 randomized strings. 890 installed tests passed. 65 upstream diagrams
matched API, CLI and Chromium and 137 examples stayed byte-identical.

### 119 · Avoid indexing type names for ordinary identifier hits

SQLite's generated sqlite3_trace record name also appears in function names.
Skip confirmed ordinary identifiers, with a 64-probe budget before falling
back to the full index. Expanded SQLite load through diagrams (EPYC 9V45,
Python 3.12.16, single CPU, two warmups, 12 alternating pairs per order)
fell from 478→413 and 557→477 ms median, faster in 23/24 pairs. Peak RSS
fell from about 72 to 60 MiB. Smaller controls varied (zlib 79→90 and
83→84 ms). Seven model hashes, 47 collision controls, 65 API/CLI/Chromium
diagrams and 137 examples stayed identical. 891 installed tests passed.

### 120 · Simplify function-body scanning

Literal starts let the regex engine skip ordinary code. Median compaction
CPU time fell across seven profiles (14 pairs, EPYC 9V45, Python 3.12.16),
including expanded SQLite 47→28 ms and Lua 10→8 ms. Whole builds varied
(12 then 24 alternating pairs, one CPU). SQLite medians 426→423 and
654→617 ms, peak RSS near 60 MiB. Zlib 93→106 and 106→115 ms. No general
speed claim. Matched spans and token kinds on 30,000 randomized strings,
all seven models, 65 API/CLI/Chromium diagrams and 137 examples.
891 installed tests passed.

### 121 · Protect linked snapshots during staged writes

Rechecked #425 with fresh processes per sample, one warmup, alternating
order, one EPYC 9V45 CPU and Python 3.12.16. Zlib wall medians over 32
pairs were 73.56→72.51 ms (ranges 64–94 and 66–116), CPU 73.56→72.50 ms,
peak RSS medians within 8 KiB. The slowdown did not reproduce. Eight pairs
per other profile preserved model and diagram hashes. No general speed claim.

Both transform and generate replaced the input when model.json linked to
the destination. Register resolved saved inputs with batch preflight.
Installed CLI rejected both collisions without changing bytes and succeeded
with separate targets. 893 installed tests passed.

### 122 · Function declarations through included typedefs

GCC C11 and nm confirmed an exported driver function declared via a
function typedef in a separate header. It previously appeared as a global
and its definition rendered private. Resolve bare declarations from one
reachable provider, keeping pointer objects and declaration order intact.
No saved schema change. Include reachability does not model textual order
or types supplied solely by sibling consumers. Installed CLI outputs
matched with one and two workers. 894 installed tests passed.

### 123 · Follow bare function aliases across headers

GCC C11 and nm confirmed a public function through two aliases across
three headers. Each step now requires one provider reachable from the
declaring header. Cycles and pointer aliases stop resolution. Include-order
limits from pass 122 remain. One and two CLI workers agreed, 895 installed
tests passed and 138 example renders plus 65 upstream diagrams were unchanged.

### 124 · Resolve handlers supplied by earlier sibling headers

GCC C11 and nm confirmed a public driver function previously shown private
when a board header included types.h before api.h. Without a reachable
provider, require a unique co-visible typedef directly included earlier by
every immediate parent. Missing order or disagreement stops inference.
This cannot reconstruct conditional guard state. Serial and two-worker CLI
outputs matched. 896 installed tests passed, 138 example renders and 65
upstream diagrams unchanged.

### 125 · Copy only mutable handler records

GCC C11 -aux-info confirmed 1,024 generated extern declarations sharing
a three-parameter function typedef in another header. Copy each function
and parameter separately, sharing immutable strings. On EPYC 9V45, Python
3.12, one pinned CPU, installed Project.load through run (jobs=1), two
warmups then 24 alternating pairs, median fell from 27.09 to 17.07 ms.
Repeat medians were 26.35 (22.88–39.27) and 16.18 (14.51–21.36) ms.
Both processes peaked at 31,104 KiB. Serial and parallel CLI matched.
896 installed tests passed. Seven upstream model and diagram hashes and
138 example renders matched. No general speed or memory gain claimed.

### 126 · Resolve repeated function types once per file

Added three typedef aliases to the generated driver workload from 125.
GCC C11 -aux-info and both wheels agreed on all 1,024 declarations.
Per-file reuse cut visibility calls from 4,096 to four without sharing
mutable parameters. Same setup as 125, two runs of 24 alternating pairs.
Median ms fell from 19.69 to 19.13 and 18.90 to 15.95 (40/48 faster,
overall ranges 16.70–56.93 and 14.61–30.61). Both peaked at 31,104 KiB.
No upstream speed claim. Seven model and diagram hashes, serial and
two-worker CLI and 138 examples matched. 896 installed tests passed.

### 127 · Avoid copying expanded source for literal hashes

SQLite 3.46.1 expanded C contains 25 hashes but no directives. Skip
region assembly when no hash can begin a directive. Possible comment
endings, splices and digraphs retain the scanner. No missed directives
against source_regions on 30,000 randomized inputs (seed 127).

Installed load through run, one EPYC 9V45 CPU, Python 3.12, jobs=1,
two warmups then 16/16/24 alternating pairs. SQLite peak KiB fell
61,712→59,180, 61,708→59,120 and 61,896→59,320. Median ms varied
434→407, 454→462 and 484→487 (last ranges 392–560 and 383–571).
Zlib 71→80 over six pairs then 88→84 over 24. No speed claim.
900 installed tests passed. Seven model and diagram hashes and 138
example renders matched.

### 128 · Resolve stringified include aliases at the point of use

GCC C11 -MM and -E selected boards/a.h then boards/b.h through aliases
to STR(BOARD) across a redefinition. The old CLI skipped both. Reuse the
existing two-stage stringifier after whole-alias resolution in explicit
profiles. An undefined wrapper still warns. Installed check, CLI and API
agreed on the three-file project. 901 installed tests passed. Seven model
and diagram hashes and 138 examples matched. Six alternating pairs per
profile (same setup as 127) gave Lua 135→137 ms and zlib 72→71 ms
medians. No speed claim.

### 129 · Follow aliases to either stringification wrapper

A board selector aliased the outer wrapper and later switched to a
wrapper with an aliased inner function. GCC C11 -MM and -E found two
headers. The old CLI skipped both. Stop object-alias lookup at a function
name and check both wrapper signatures. Cycles and single-stage calls
still warn. Installed check, CLI and API matched GCC order and both links.
902 tests passed, seven model and diagram hashes and 138 example renders
matched. Six alternating pairs per profile as in 127 gave expanded SQLite
377→377 ms and Lua 144→148 ms medians. No speed claim.

### 130 · Display repeated header signatures once

GCC C11 and nm confirmed two functions in a driver with a prototype
and inline definition plus repeated extern and ordinary declarations.
The installed default CLI now shows two header lines instead of four.
The source definition, all model records and custom formatting remain.
Unnamed padding is intentionally omitted, so diagrams cannot prove layout.
903 installed tests passed. Seven model and diagram hashes and 138 examples
matched. Six pairs as in 127 gave Lua 136→130 ms and zlib 69→73 ms
medians. No speed claim.

### 2026.4.0 migration notes

- **Regenerate saved models from C** after upgrading or downgrading.
  Rebuild after source or flag changes. Snapshot generation checks paired
  model integrity and honors project name overrides, but cannot detect
  source changes. Omit `-s` for offline replay.
- **Check selectors and stage options.** Explicit source directories must
  exist. Use `--root '*.h'` for header-only projects. Check filters, roots,
  template and model destinations with `c2puml check`. Apply defines and
  jobs during parsing, rules during transformation and layouts during
  generation, or run a full build.
- **Review changed diagrams.** C type identity, callback and array links,
  linkage and global declarations now reflect more of the selected source.
  Explicit builds handle more local declaration macros and include forms.
  Macros remain file-local. Supply shared defines or preprocess externally.
- **Expect earlier diagnostics** for duplicate YAML keys, invalid patterns,
  unfinished comments and literals, and unsafe output paths. Inspect warnings
  for skipped includes even with parallel parsing. Piped input uses file
  decoding rules and redirected diagrams use UTF-8.
- **Use writable output directories** for staged replacement. Omit the
  transform destination for in-place updates. Batch recovery attempts
  rollback and retains backups if recovery fails.

### Publication checklist

- [ ] Confirm latest GitHub and PyPI pairs, pending uploads and 24-hour gate.
- [ ] Align package versions, guides and pins. Review exact main CI, wheel,
      source distribution, CLI/API, golden examples and compatibility.
- [ ] Repeat native and Studio parity on the exact versioned wheel, including
      qualifier aliases, conditional builds, overlapping roots, header
      discovery, released configurations and offline model name overrides.
      Verify legacy saved models, omitted names and staged CLI overrides.
- [ ] Use workflow 10, verify tag and checksums, then workflow 11 on those
      same assets. Verify PyPI hashes, fresh install and deployed Studio wheel.
