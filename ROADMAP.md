# Roadmap

Dates are intentions, not promises; the [changelog](CHANGELOG.md) is the
record. A minor release goes out when a feature is ready and verified, and
at least once a month. Patch releases are for bugs, at any time. A release is
ready when CI, the audit suite (including its outside check against pyx12)
and the public API check all pass. The limit on the pace is that
verification, not the calendar, and nothing in a 3.x release breaks code
written for an earlier 3.x, so there is no need to take every release.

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

- **Committed, early January (3.4.0):** what is already on `main`: lenient
  reading names every claim it leaves out, clean errors from the command
  line tools, and the code-list fixes from outside contributors. Generated
  835, 834 and 837I files follow the implementation guides more closely,
  checked by a new fifth audit leg that runs the 835, 834, 837P and 837I
  generators through pyx12.
- **Committed, January:**
  - four more MCP tools: explain a file's problems in plain language, build
    its 999 or TA1 acknowledgment, summarize the denials in a remittance, and
    match claims to remittances;
  - validation reports for CI: each problem labelled with its SNIP level, and
    `x12sdk-validate` output as JUnit XML or SARIF;
  - tables as Arrow and Polars as well as pandas, and SQL over a folder of
    files through DuckDB;
  - a guide to reading an 835 into a DataFrame.
- **Committed, February:**
  - the 820 premium payment ([#3](https://github.com/owgreen-dev/x12sdk/issues/3));
  - a corruption mode for the generators: deliberately invalid files with the
    defect named, for testing error handling, and an invalid split in the
    Hugging Face dataset;
  - the 278 health care services review ([#4](https://github.com/owgreen-dev/x12sdk/issues/4)),
    with generated request and response pairs;
  - a guide for moving from edi-835-parser.
- **Committed, March:**
  - **attachments:** the 275 patient information (005010X210) and the 277
    request for additional information (005010X213), including the binary
    document segment, with generated request and response pairs that carry
    placeholder documents;
  - the 834 as data: an `enrollees()` accessor, the 834 in `x12sdk-table`,
    and a comparison of two 834 files that lists who was added, ended or
    changed, also as an MCP tool;
  - a guide for moving from badX12.
- **Target:**
  - the audit suite's backtest run on a schedule against the previous tag;
  - a written decision on the two 4010 implementations (maintained, no new
    features).

## Q2 2027

- **Committed, April:**
  - the attachment transactions in the version the 2028 federal rule adopts:
    the 275 (006020X314) and the 277 request (006020X313), with a guide to
    moving from 5010;
  - a claim lifecycle generator: one call produces the 837, its 999 and
    277CA, any request for additional information and the 275 that answers
    it, and the 835. Outcomes can follow published administrative denial
    rules instead of random ones: a claim filed too late, missing required
    information, lacking a required authorization, or for a service the plan
    does not cover. Each rule fires on something visible in the claim and is
    documented alongside the data. Rules about the care itself or a
    provider's billing patterns are out of scope.
- **Committed, April and May: X12 to FHIR** (moved from 2028): the 835 to
  ExplanationOfBenefit following the CARIN Blue Button guide, the 837 to
  Claim, the 271 to CoverageEligibilityResponse and the 834 to Coverage, as
  plain FHIR R4 JSON, checked against a FHIR validator in CI, and as an MCP
  tool.
- **Committed, a 3.x minor:** composite fields as models with named parts
  ([#6](https://github.com/owgreen-dev/x12sdk/issues/6)), offered alongside
  the current strings. The string form is deprecated with a warning, and
  removed only in 4.0.
- **Committed:** Python 3.10 (end of life October 2026) is deprecated with a
  warning. Support ends in 4.0.
- **Target:**
  - masking of patient fields when you work with your own files: keyed
    tokens and coarser dates, driven by which model fields hold personal
    data;
  - a streaming reader for very large files, with a published benchmark;
  - denial analytics carry RARC remark codes, and the reason-code category
    table gets a documented override API;
  - the 837 generators emit coordination-of-benefits loops;
  - supply-chain checks: OpenSSF Scorecard, signed release attestations, an
    SBOM, and mutation testing on the validators;
  - Python 3.15 beta in the matrix.
- **Possible:** descriptive analytics beyond denials (provider- and
  procedure-level aggregates; descriptive only, no clinical rules and no
  fraud scoring); example notebooks on generated data.

## Q3 2027

- **Target:** a release reserved for what external contributors need.
- **Target:** extend the outside check (audit leg 5, added in Q1) to every
  set an independent validator can cover.
- **Committed:** a one-year retrospective and the next roadmap.
- **Committed:** the 4.0 announcement and migration guide, published at
  least one minor release before 4.0.
- **Out of scope, recorded so it is not re-litigated:** NCPDP.

## Q4 2027

- **Committed, 4.0.0, no earlier than December 2027:**
  - the deprecated forms are removed, starting with composite fields as
    strings;
  - Python 3.10 support ends;
  - `x12sdk` exits with status 2 for a file it cannot read, matching
    `x12sdk-table`, and `x12sdk-table` exits with status 2, not 1, for a
    file it cannot open;
  - an 835 without BPR16, which the guide requires, is refused when read
    (generated files carry it from 3.4.0);
  - every queued reader-visible correction lands, with the migration guide.

## Contributing to any of it

Every open issue carries a "Where to start" section. The audit suite
(`repo-docs/AUDIT.md`) is what makes an outside change safe to accept: if it
is green, the change has not reintroduced any defect this codebase has ever
shipped. See [CONTRIBUTING.md](CONTRIBUTING.md).
