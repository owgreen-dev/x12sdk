---
myst:
  html_meta:
    description: "x12sdk's versioning and stability policy: what 3.x promises, which API is covered, how breaking changes and deprecations are handled, and when 4.0 can come."
---

# Versioning

x12sdk follows [semantic versioning](https://semver.org/). **3.x is the
stable line**: code written against 3.0 keeps working on every later 3.x
release.

## What each release can change

| Release | Can | Can't |
|---|---|---|
| Patch (3.3.1) | fix a bug | add or change API |
| Minor (3.4.0) | add API, transaction sets, options and checks; deprecate API with a warning | remove or change covered API |
| Major (4.0.0) | remove deprecated API; change behaviour, with a migration guide | |

Minor releases come when a feature is ready and verified, at least once a month. Nothing in a 3.x minor release breaks code written for an earlier 3.x, so there is no need to take every one: pin `x12sdk>=3.4,<4` and upgrade on your own schedule.
Changes collect under "Unreleased" in the [changelog](https://github.com/owgreen-dev/x12sdk/blob/main/CHANGELOG.md)
until then. A change that needs testing before it ships goes out as a release
candidate (`3.4.0rc1`) first.

## What the promise covers

These are covered: they don't change in a breaking way within a major
version.

- **Tables:** `x12sdk.tables`, meaning `read_lines`, `iter_lines`,
  `write_csv`, `to_dataframe` and their column lists.
- **Accessors:** `claims()`, `subscribers()` and `members()` on the
  transaction models, and the fields of the rows they return.
- **Matching:** `x12sdk.matching`.
- **Generators:** `x12sdk.generate`, all `generate_*` functions and their
  specs. A given seed keeps producing a valid file. Its exact bytes may
  change in a minor release, which the changelog notes.
- **Validation:** `x12sdk.validation.check` and `problems`.
- **Acknowledgments:** `x12sdk.acknowledge`.
- **Readers and writers:** `X12ModelReader`, `X12SegmentReader`,
  `X12ModelWriter` and `write_transactions` in `x12sdk.io`.
- **Command line:** the console scripts `x12sdk`, `x12sdk-table`,
  `x12sdk-validate`, `x12sdk-generate` and `x12sdk-mcp`, meaning their options
  and exit statuses.
- **MCP:** the MCP server's tool names and parameters.

The loop and segment models (for example `Loop2300`, `ClmSegment`) are public
too. Their field names are kept within a major version, but how a
transaction is split into loops can change in a major release. That change
is announced a release ahead with deprecation warnings.

Underscore-prefixed names, the `tests` and `scripts` folders, and the exact
wording of error messages are not covered. Code should match on exception
types, not on messages.

## Two exceptions

1. **Security fixes may refuse input that was never valid X12.** A file that
   loses data, or that the implementation guide does not allow, can start
   being refused in a minor or patch release when accepting it was a
   security problem. Such changes are listed under "Security" in the
   changelog. To keep processing such files, use
   [lenient mode](guide/tables.md) where it applies.
2. **New checks may refuse files that broke a rule the library did not check
   before.** One example is an 835 whose service lines don't add up to its
   claim. These are listed in the changelog. Lenient mode keeps every valid
   claim from such a file.

## 4.0

4.0 comes **no earlier than December 2027**, a year after 3.0.0. It will be
announced at least one minor release ahead, with deprecation warnings in
place and a migration guide. What is planned for it is on the
[roadmap](https://github.com/owgreen-dev/x12sdk/blob/main/ROADMAP.md):
- composite fields as models with named parts, once the 3.x releases have
  offered them alongside the current strings;
- the end of Python 3.10 support.

## How it's enforced

CI compares the public API of each change with the last release, using
[griffe](https://mkdocstrings.github.io/griffe/). A change that removes or
breaks covered API fails the build unless it is meant for a major release.
