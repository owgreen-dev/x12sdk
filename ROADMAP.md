# Roadmap

Dates are intentions, not promises; the [changelog](CHANGELOG.md) is the
record. A minor release goes out about once a month, when a useful set of
changes is ready. Patch releases are for bugs only. From 2027 the pace is
steadier: at most one large addition, such as a new transaction set, per
minor release.

**3.x is the stable line.** Minor releases only add things. Anything that
could break code waits for 4.0, which comes no earlier than December 2027
and is announced at least one release ahead, with deprecation warnings and a
migration guide. The full policy, including which API it covers, is in
[Versioning](https://owgreen-dev.github.io/x12sdk/versioning.html).

Labels: **Committed** ships in that quarter or the next with a note.
**Target** is intended and may move. **Possible** is an idea that ships only
if someone wants it, which could be you. **Shipped** is done.

## Principles

1. A new transaction set is done when it has models, a parser, at least two
   samples in the byte-for-byte round-trip sweep, a generator, an accessor
   where it has a hierarchy, and a green audit suite, which covers it
   automatically.
2. Breaking changes wait for the next major release, 4.0. Until then a new
   form is added alongside the old one, and the old one is deprecated with a
   warning.
3. Every claim in the README is true of the package on PyPI the day it is
   made.
4. No X12 or WPC code-list text is ever vendored, and no sample ever
   contains PHI, real or realistic-looking.

## Q4 2026

- **Shipped:**
  - `x12sdk-generate`;
  - Python 3.14 in the test matrix;
  - `X12ModelWriter`;
  - the 837D dental claim ([#2](https://github.com/owgreen-dev/x12sdk/issues/2));
  - matched 837 and 835 pairs;
  - the MCP server, listed in the MCP Registry;
  - the Hugging Face dataset;
  - `x12sdk-table`, `x12sdk-validate`, claim-to-remittance matching and a
    published benchmark;
  - provider-level adjustments (PLB) in the 835 generator;
  - employers and disability periods in the 834 generator;
  - non-USD currencies in CUR ([#7](https://github.com/owgreen-dev/x12sdk/issues/7)):
    CUR already accepted any currency code, and a sample and tests were
    added (#51).
- **Shipped, 3.3.0** ([advisory GHSA-234j-8gcp-9rp3](https://github.com/owgreen-dev/x12sdk/security/advisories/GHSA-234j-8gcp-9rp3)):
  - the 277CA claim acknowledgment (005010X214);
  - 999 and TA1 acknowledgments for a received interchange (planned for Q1
    2027, done early);
  - lenient reading, so one bad claim no longer costs the whole file;
  - security hardening from a red-team review, including the 835 balancing
    checks;
  - property-based and coverage-guided fuzzing in CI;
  - the versioning policy, with a CI check that the public API doesn't break.

## Q1 2027

- **Committed, January (3.4.0):** what is already on `main`: lenient
  reading names every claim it leaves out, clean errors from the command
  line tools, and the code-list fixes from outside contributors. No new
  transaction set.
- **Committed, February:** the 820 premium payment ([#3](https://github.com/owgreen-dev/x12sdk/issues/3)).
- **Committed, March:** the 278 health care services review ([#4](https://github.com/owgreen-dev/x12sdk/issues/4)).
- **Target:**
  - the audit suite's backtest run on a schedule against the previous tag;
  - a written decision on the two 4010 implementations (maintained, no new
    features).
- **Possible:** a structural diff of two transactions.

## Q2 2027

- **Target** (moved from Q1 2027 to keep one large addition per release):
  - denial analytics carry RARC remark codes, and the reason-code category
    table gets a documented override API;
  - claim pairs can follow published administrative denial rules instead of
    random outcomes: a claim filed too late, missing required information,
    lacking a required authorization, or for a service the plan does not
    cover. Each rule fires on something visible in the claim and is
    documented alongside the data. Rules about the care itself or a
    provider's billing patterns are out of scope;
  - the 837 generators emit coordination-of-benefits loops;
  - an `enrollees()` accessor on the 834.
- **Committed, a 3.x minor:** composite fields as models with named parts
  ([#6](https://github.com/owgreen-dev/x12sdk/issues/6)), offered alongside
  the current strings. The string form is deprecated with a warning, and
  removed only in 4.0.
- **Committed:** Python 3.10 (end of life October 2026) is deprecated with a
  warning. Support ends in 4.0.
- **Target:**
  - a corruption mode for the generators, producing deliberately invalid
    files with the defect named, for testing error handling;
  - Python 3.15 beta in the matrix.
- **Target:** descriptive analytics beyond denials: provider- and
  procedure-level aggregates over claims and remittances. Descriptive only;
  no clinical rules and no fraud scoring live here.
- **Possible:** a streaming performance pass for very large files; example
  notebooks on generated data.

## Q3 2027

- **Target:** a release reserved for what external contributors need.
- **Target:** a fifth leg for the audit suite, for whichever bug class the
  year surfaces that the four legs miss.
- **Committed:** a one-year retrospective and the next roadmap.
- **Committed:** the 4.0 announcement and migration guide, published at
  least one minor release before 4.0.
- **Out of scope, recorded so it is not re-litigated:** NCPDP and the 275
  attachment transaction.

## Q4 2027

- **Committed, 4.0.0, no earlier than December 2027:**
  - the deprecated forms are removed, starting with composite fields as
    strings;
  - Python 3.10 support ends;
  - `x12sdk` exits with status 2 for a file it cannot read, matching
    `x12sdk-table`, and `x12sdk-table` exits with status 2, not 1, for a
    file it cannot open;
  - every queued reader-visible correction lands, with the migration guide.

## Contributing to any of it

Every open issue carries a "Where to start" section. The audit suite
(`repo-docs/AUDIT.md`) is what makes an outside change safe to accept: if it
is green, the change has not reintroduced any defect this codebase has ever
shipped. See [CONTRIBUTING.md](CONTRIBUTING.md).
