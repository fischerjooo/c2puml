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
