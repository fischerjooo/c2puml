# c2puml v2026.2.0

Built on 2026-12-27 from b38462fd11721688b048b7771d7f762ae332f39e.

The source distribution includes the documentation, controller example and tests.

Use `c2puml check --up-to-date --json` to catch stale diagrams without changing the checkout, or call `Result.outdated_diagrams()` from Python. This release fixes conditional C declarations, qualified callbacks, multiline macros, quoted array bounds and links between files that reuse type names. It also speeds up repeated tag resolution in long include chains. **Upgrade guidance** — regenerate saved models and review the diagrams. Every configured root must now match in `check` mode. Set `defines: {}` or provide build flags for explicit nested branch selection. See the [CI guide](https://fischerjooo.github.io/c2puml/ci.html) and [changes and benchmarks](https://github.com/fischerjooo/c2puml/pull/299).
