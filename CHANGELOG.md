# Changelog

All notable changes to x12sdk. The project was forked from
[LinuxForHealth x12](https://github.com/LinuxForHealth/x12) at its final
release, 0.57.0 (June 2022); entries below describe changes made since.

## Unreleased

### Added
- **`x12sdk -` reads standard input**, so a file can be piped to the command.
  The input is only ever read as X12 text, never as a path. A file with the
  name `-` is now `./-`.

### Changed
- **Large files parse faster.** Segment field names, multivalue separators
  and parse specs are cached instead of rebuilt for every segment, and
  segments that cross a read buffer boundary are completed in chunks
  instead of one character at a time. Loop list-field, segment-count and
  duplicate-code checks no longer serialize models with `model_dump()`
  just to inspect fields, dates are parsed without `strptime` or regex,
  and delimiter metadata is no longer dumped once per segment when
  `output_delimiters` is on. Parsed models, segment counts and error
  messages are unchanged.

### Fixed
- **`python -m x12sdk.cli`, `x12sdk.tables` and `x12sdk.generate.cli` run
  their commands.** They ended with status 0 and no output.
- **A misplaced segment in an 837 is named with its loop**, "PER inside loop
  2400 is not allowed", instead of only "SE segment count 41 != actual count
  40", beside the other problems in the file. When `SE01` matches the segments
  the model kept and nothing else is wrong, the error is still
  `X12LostSegmentsException`, now with the segments named in its message; the
  dental claim loop, which raised `ValidationError` there since 3.4.0, now
  raises it too. The 999 still names the segment's position, and now does so
  too for a misplaced segment in the 837 dental claim loop, in the 271 loops
  2110 and 2120, and when `SE01` matches neither count. The check is made
  on files: the dental `Loop2300`, created in Python with a segment it has no
  field for, now ignores it, as other loops do.
- **A repeated segment that may appear only once is reported as repeated**, in
  every transaction set, instead of as "a valid dictionary".
- **Lenient 835 reading names every claim it leaves out** when the header,
  payer, payee or footer is invalid, not only the problem there, and lists a
  claim's own problems beside those of its `LX`, so `errors` can hold more
  entries.
- **A file path with an unexpanded `~` or `$HOME` is read**, by the readers,
  `x12sdk.validation.check`, `x12sdk.tables` and the commands, instead of being
  recognised and then not found. A file whose own name holds one, such as
  `a$U.835`, is read as typed, and comes first when both exist.
- **`x12sdk-generate` and `x12sdk-table` say when the output cannot hold the
  text**, for example an accented name where the system's encoding is ASCII,
  instead of ending in a traceback and leaving an empty file. The exit status
  stays 1, and an existing file is left as it was.
- **`x12sdk-validate` shows characters that standard output cannot encode as
  escapes**, for example in a file name that is not UTF-8, instead of ending in
  a traceback before the remaining files are checked.
- **`x12sdk-validate` reports a path it cannot open as an invalid file** and
  goes on to the next one, instead of ending in a traceback.
  `x12sdk.validation.check` returns that result instead of raising `OSError` or
  `RuntimeError`. The exit status stays 1 (#103).
- **`x12sdk-validate` says that a file cannot be opened or read**, with the
  system's reason, for example for a file with no read permission, instead of
  "not an X12 file" or "file not found". A missing `~/claims.837` is now "file
  not found", and an existing file that is not X12, typed as `$HOME/notes.txt`,
  is now "not an X12 file". The same holds for `x12sdk.validation.check`; the
  exit status stays 1.
- **`x12sdk-generate -o` reports an output file it cannot write** on standard
  error, instead of ending in a traceback; the exit status stays 1 (#103).

## 3.4.1 — 2026-12-31

### Fixed
- **A date range in an 837 gives its first day in the service date columns.**
  `read_lines`, `to_dataframe` and `x12sdk-table` gave `claim_service_date`
  and `line_service_date` as the raw text `20250426-20250501` when a file
  wrote the date as a range (RD8), and as a date when it wrote one day (D8).
  They now give the range's first day as a date. Since 3.4.0 the generated
  837I writes its statement dates as a range, so its `claim_service_date`
  became text; it is a date again, as in 3.3.0. The dataset builder
  (`scripts/build_dataset.py`) does the same.

## 3.4.0 — 2026-12-31

Thanks to [jcc004](https://github.com/jcc004) for ten contributions to this
release (#84, #85, #89, #90, #92, #96, #97, #98, #101, #102), credited below.

This release fixes problems; it adds no transaction set.

### Fixed
- **`x12sdk` and `x12sdk-table` say what is wrong with a file path**: that
  there is no such file, that it is a directory, that it cannot be opened or
  read as text, or that it is not an X12 file, instead of
  `Invalid x12_input <class 'str'>`. Exit statuses are unchanged (#101).
- **`x12sdk-table -o` reports an output file it cannot write** on standard
  error, instead of ending in a traceback; the exit status stays 1 (#101).
- **Generated files follow the implementation guides more closely.** Checked
  against an independent validator (pyx12), the generators now write:
  - in the 835, the check issue date (BPR16) and the payer's technical
    contact (`PER*BL`) in loop 1000A, both required;
  - in the 834, ST03 `005010X220A1`, and no DSB02, which the guide does not
    use;
  - in the 837I, a nine-digit billing provider ZIP, statement dates
    (`DTP*434`) as a range (`RD8`), and no CLM06, which the guide does not use.

  A given seed still produces a valid file and the same names, identifiers
  and amounts as in 3.3.0; only these segments change, as the versioning
  policy allows in a minor release (#99, #102). Nothing that reads or
  validates files changes.
- **A repeated `MOA` segment in a 5010 835 or 837 claim is refused with a
  message that says so**, "MOA segment is repeated; it may appear only once", instead of
  "Input should be a valid dictionary or instance of MoaSegment". The same
  files are refused as before (#96).
- **A claim-level `NM1*DQ` in an 837 dental claim is refused with a message
  that names it**, "NM1 inside loop 2300 is not allowed", instead of only an
  SE segment count error. No file is newly refused. New:
  `x12sdk.validators.reject_stray_loop_segments`, the check the 271 already
  used for its 2120 loops, now shared (#97).
- **`x12sdk-table` reports a file it cannot open cleanly**: a path such as
  `~/remit.835`, which the reader finds after expanding `~` but then fails to
  open, now prints a message on standard error instead of ending in a
  traceback; the exit status stays 1 (#98).
- **`x12sdk` reports a file it cannot read cleanly**: it prints a problem list
  on standard error, instead of ending in a traceback; the exit status stays 1
  (#92).
- **Lenient 835 reading names every claim it leaves out** (#90, from #83).
  Claims that were returned as rows before may now be left out, each
  reported with its CLP01.
  - When an `LX`, or a segment directly under it, can't be read, the claims
    under that `LX` are left out.
  - When a repeated payer or payee block replaced an earlier one, so segments
    read are missing from the records, no claim of that set is returned.
  - The SE segment count and LX number checks still run when a claim fails,
    and the count is taken from the segments read.
  - New: `TransactionFailure.segments_read`, the number of segments read for
    a set whose records are kept.
- **A repeated `RDM` segment is refused with a validation error** instead of
  raising `AttributeError` (#89, from #83).
- **`x12sdk-table` reports envelope errors and unplaceable segments cleanly**:
  it prints its problem list and exits with status 2, instead of ending in a
  traceback (#89).
- **271: a segment that doesn't belong inside loop 2120 is reported by name.**
  A segment such as `REF`, `DTP`, `MSG` or `AMT` after the `NM1` of loop 2120C
  or 2120D was refused only as a segment-count mismatch, or as a segment that
  could not be placed. The error now names the segment and the loop. No file is
  newly rejected (#85).
- **Two more code lists no longer reject valid files** (#84). Inputs that
  were rejected are now accepted.
  - The 5010 `HcpSegment` accepts HCP01 `06` (per diem). It was missing from
    that list only, so an 837P or 837D claim or service line, or an 837I
    service line, that used it was rejected.
  - The 4010 `EbSegment` (EB03) accepts any value of one or two characters in
    each repetition, and keeps an empty repetition, as the 5010 segment does.
    A longer value, or an element that is empty throughout, is still
    rejected; an empty list given in code is still accepted.
  - The JSON schema of the 4010 EB03 field is now a string type rather than a
    fixed list.

### Testing
- **A fifth audit leg checks generated files against pyx12.** Ten seeds of the
  835, 834, 837P, 837I and both claim pairs are run through pyx12's
  independent maps of the 5010 guides, in their own CI job. pyx12 is a
  test-time check only, not a dependency. See `repo-docs/AUDIT.md` (#99).
- **The MCP tests pass with mcp 2.4.** mcp 2.4.0 (December 18, Python 3.11
  and later) returns a tool's dict as its structured result, where 2.3
  wrapped it as `{"result": ...}`. The server is unchanged, and the tests
  accept both shapes. An MCP client that reads `structured_content` sees the
  shape of the mcp version installed with the server (#94).

## 3.3.0 — 2026-12-13

Thanks to [jcc004](https://github.com/jcc004) for six contributions to this
release (#57, #58, #59, #60, #67, #80), credited below.

### Added
- **Lenient mode: one bad claim no longer costs the whole file.**
  `read_lines`, `iter_lines`, `write_csv` and `to_dataframe` take
  `strict=False` with an `errors` list, and `x12sdk-table` takes
  `--lenient`.
  - **What it keeps:** in an 835 the rows hold every valid claim. Each claim
    left out becomes a `RowError` with its transaction, CLP01, location and
    rule. Other transaction sets that fail are skipped whole, and reading
    carries on.
  - **What still stops a read:** envelope problems. Nothing is kept with a
    segment missing.
  - **Strict mode stays the default.** `x12sdk-table` now reports a bad file
    as a short list of problems (exit status 2) instead of a Pydantic error,
    and exits with 1 when `--lenient` left something out.
  - **Lower level:** `X12ModelReader.lenient_models()` yields a
    `TransactionFailure` for each set that fails, with its records when they
    were all read.
  - A new fuzz property checks that lenient reading never returns partial
    rows without reporting a problem.
- **The 999 implementation acknowledgment (005010X231A1) parses and writes.**
  A 999 is a receiver's answer to one functional group: accepted, accepted with
  errors, partly accepted or rejected, and for each transaction set, where
  its errors are (the segment and its position, the element and its number,
  and, when the receiver gives it, the claim). Files that name the original
  release, 005010X231, are read too, and a written 999 gets GS01 `FA`. The
  error codes accept unlisted values of one to three characters, so a
  receiver's local code does not reject the file. Seven segments are new to
  the library: AK1, AK2, IK3, IK4, IK5, AK9 and CTX, and the TA1
  interchange acknowledgment segment is modelled for the acknowledgment work
  that follows. Three synthetic samples join the round-trip sweep.
- **`x12sdk.acknowledge`: the 999 and TA1 for a received interchange.**
  `acknowledge_999` checks each transaction set on its own and answers every
  functional group: IK5 `A` or `R` per set, AK9 `A`, `P` or `R` per group.
  An error the validator can place becomes an IK3 (the segment, its position
  counting ST as 1, and its loop) with an IK4 (the element and why); a
  required segment that is absent, an unknown segment, or a segment with too
  many elements is reported the same way. Inside an 837, a CTX names the claim
  by CLM01. Set and group envelope problems (SE count and control number, a
  missing SE or GE, an unsupported set or version, duplicate ST02) get their
  own IK5 and AK905 codes. `acknowledge_ta1` answers the envelope with note
  `000` or the first problem found (001, 014 to 024). A rejected value is never
  copied into the reply, including a CLM01 that is itself in error. New guide:
  Acknowledgments (999 and TA1).
- **The 277CA claim acknowledgment (005010X214) parses and writes.** A
  277CA is a payer's or clearinghouse's answer to the claims in a claim
  transaction, sent after the 999: whether the batch passed, and for each
  claim, whether it was accepted into adjudication or rejected, with the
  charges and, for a rejected line, the line it was about. The model checks
  the hierarchy (a rejected batch has no provider or claim levels, and HL04
  matches what follows), that STC03 is accepted (`WQ`) or rejected (`U`), and
  that the receipt and process dates and each count and amount appear once.
  Status codes are kept as written. It is its own package next to the 277
  claim status response (005010X212); the ST03 value picks the model. Three
  synthetic samples join the round-trip sweep.

### Security
- **Malformed files can no longer pass as valid while losing data**
  ([GHSA-234j-8gcp-9rp3](https://github.com/owgreen-dev/x12sdk/security/advisories/GHSA-234j-8gcp-9rp3)).
  Until now a segment the transaction's loops had no place for was dropped,
  and a loop that opened twice replaced the first. So a file with an HL
  segment removed could read with one patient's claims under another
  patient, and SE01 was the only check that could notice. A transaction set
  that holds fewer segments than were read for it is now refused with
  `X12LostSegmentsException`, a subclass of `X12ParseException`. The reader
  also refuses:
  - a set whose SE never comes, which until now was dropped when the next ST
    arrived;
  - a segment outside any set;
  - input that ends inside a set, group or interchange;
  - GE01/IEA01 counts, or GE02/IEA02 control numbers, that do not match.
  `acknowledge_999` reports each segment a set would lose as an IK3 with
  code 2, and no longer accepts such a set.
- **The 835 balances, and more envelope problems are refused**
  ([GHSA-234j-8gcp-9rp3](https://github.com/owgreen-dev/x12sdk/security/advisories/GHSA-234j-8gcp-9rp3);
  found by the red-team harness).
  - A remittance can no longer pass while a fully paid service line sits
    under another patient's claim, or while a paid claim has been removed.
    The 835 now balances each service line (SVC02 less its CAS is SVC03),
    each claim against its lines (the line payments less claim-level CAS are
    CLP04), and the payment total (BPR02 is the claim payments less PLB;
    not checked for a BPR01 `H` notification). The validation guide already
    listed the line check, but it was not enforced.
  - A claim segment after PLB (LX, CLP or SVC) is refused. Until now it was
    attached to the last claim.
  - The reader refuses:
    - anything after the IEA;
    - an SE02 that differs from ST02;
    - two sets with the same ST02 in one group (check() accepted these,
      although the library's own 999 rejects them);
    - a line break inside a segment. It used to be removed, which changed
      the value: `DOE\nJANE` became `DOEJANE`.
  - A line break can no longer be the element, component or repetition
    separator. With a newline as ISA16, `HC:71046` read as `HC71046`.
  - A trailing newline that falls in its own read chunk is read instead of
    refused.
  - In a 5010 interchange the repetition separator (ISA11) can no longer be a
    letter, digit or space. With ISA11 `0`, EQ01 `30` read as `3` plus an
    empty repeat while the file still checked valid. A 4010 interchange's
    `U` in that position is a standards identifier and is still read.
  - Two upstream samples were corrected: `tertiary-payment.835` had
    `SVC*HC*24599.00` for `SVC*HC:24599`, and
    `subscriber-health-benefit-check-error.271` had SE02 4323 for ST02 4321.
- **Error messages no longer quote values from the file.** A bad date
  (`Invalid date value 19841399`), the HL numbers of a broken hierarchy, the
  amounts of a claim that does not balance, and codes the parser could not
  place were written into messages that reach `check()` and logs. Dates and
  amounts are now never quoted. HL numbers are shown only when they are
  plain numbers, and codes only when they look like X12 codes (one to three
  letters or digits). The untrusted-input test now replaces each element
  alone, with an eight-digit marker that reaches the date checks.
- **Bad dates are errors, not empty values.** A date of the wrong length
  (`DTP*472*D8*2026`) was read as `None`, so a required service date could
  disappear without an error. A date must now be eight (or twelve) ASCII
  digits naming a real date. A date range (RD8) must be exactly two dates
  with the start on or before the end. Until now any text containing a dash
  was accepted.

### Fixed
- **Hardening from the 2026-12-12 red-team run** (writer, validation, the 999
  builder and the MCP server):
  - **999 builder:** a segment with no identifier was dropped, so stray data
    inside a set, between SE and GE or after IEA was acknowledged as
    accepted (`IK5*A`, `AK9*A`, TA1 `000`); it is now reported. A group
    labelled FA is skipped only when every set in it is an acknowledgment, so
    claims hidden in one are acknowledged.
  - **Hidden text:** data holding a control character or an invisible
    formatting character (zero-width, bidirectional override, Unicode tag)
    is refused by the readers and reported by the 999 as IK4 code 6. This
    also stops such text reaching an AI assistant through the MCP tools.
  - **Dates:** BPR16, PLB02, DTM02 and PLA dates, which have no format
    qualifier, were never checked; neither were BGN03/BGN04 or GS04. They are
    now. Two inherited 835 samples had BPR16 `20002316` and are corrected to
    `20020316`.
  - **Delimiters:** delimiters must be visible ASCII or the ASCII separator
    controls 0x1C to 0x1F. NUL, TAB and non-ASCII characters are refused.
  - **Writer:** values holding a line break, which the reader would refuse,
    are refused, as are values of a type that can't be written as text
    (bytes, tuples). Those used to be written as their repr, unchecked.
    `IsaSegment` checks ISA10 and refuses ISA11/ISA16 values that clash with
    the other delimiters. `IsaSegment.x12(custom_delimiters=...)` writes
    those delimiters; it used to raise `IndexError`.
  - **MCP:** `parse_x12` returns at most 2,000,000 characters of JSON; past
    that it points to `list_claims`.
- **A parse error's cause no longer repeats file content.** The original
  error kept as `X12ParseException.__cause__` could quote the file, for
  example a 277 subscriber's raw HL02 in `Service Provider ID ... not
  found`, and every logged traceback printed it. The cause keeps its type and
  traceback, but its message is withheld. The security page now says that a
  pydantic `ValidationError`'s `errors()` and `json()` include the input by
  default, and how to log without it. Found by the red-team harness.
- **The 999 and TA1 builders resist hostile envelopes.**
  - A group holding segments outside any transaction set is rejected (AK9 R,
    none accepted) instead of accepted.
  - A sender or receiver qualifier or ID that can't be written back gets TA1
    note 005 to 008 and a placeholder in the reply. Before, it crashed both
    builders, and an over-long ID was cut to 15 characters.
  - Only printable ASCII without the reply's delimiters is copied into a
    reply, so control characters, other scripts and bidirectional overrides
    in ST02, CLM01 and the ISA IDs stay out.
  - AK203 repeats ST03 only when it is an implementation version x12sdk
    knows. Until now a set rejected for ST01, say, echoed whatever ST03 held
    (found by the property fuzzer below).
  - Merging errors is linear. A 16,000-claim 837P with 32,000 errors took
    46 s against 13 s for the same file without errors. It now takes about as
    long as a clean file (6 s on the same machine).
- **The 999 model checks that its verdicts agree.** Until now these were
  read as valid:
  - AK901 `A` or `E` with a rejected set, or with AK904 below AK903;
  - AK901 `R` counting accepted sets;
  - AK901 `P` accepting none or all;
  - IK5 `A` listing segment errors.
- **The 277CA refuses a loop whose statuses disagree** (STC03 `WQ` and `U` in
  the same loop). A reader taking the first status would see the opposite of
  one taking the last.
- The HL04 pattern is written `^[01]$`. `^0|1$` matched more than intended,
  though the one-character limit kept that from mattering.

- **Files with CRLF line endings are read.** A carriage return was left in
  front of every segment name, so every reader failed with
  `UnboundLocalError`. Line breaks between segments are now ignored, and a
  newline used as the segment terminator still ends segments. Before, such a
  file read as no transactions at all.
- **Readers raise documented errors.** An ISA shorter than 106 characters is
  a `ValueError` that says so (it was an `IndexError`). An unsupported
  transaction set, version or segment is an `X12UnsupportedException`, a
  subclass of both `X12ParseException` and `KeyError`, so existing
  `except KeyError` code still catches it. `check()` reports these in plain
  words instead of calling them a malformed envelope.
### Changed
- **Importing x12sdk no longer loads a `.env` file.** `import x12sdk` called
  `load_dotenv()`, which searched the folders above the code for a `.env`
  and put every variable in it into the process environment, including proxy
  settings and unrelated secrets. Inherited by child processes and by the MCP
  server, this is not something a library should do. The `X12_*` settings
  are still read from the environment. If you kept them in a `.env`, load it
  in your application. `python-dotenv` is no longer a direct dependency
  (pydantic-settings still installs it), and the minimum `pydantic` is now
  2.4.
- **The MCP server reads at most 5,000,000 characters per call, and its
  generators make at most 2,000 items (was 10,000).** A tool's answer can be
  several times its input, and all of it lands in the assistant's context.
  `denial_rate` and `dependent_rate` must be numbers from 0 to 1. The server
  no longer checks whether a string names a file before refusing it, so its
  answer can't reveal whether a path exists. The MCP guide now says to treat
  tool output as data, not instructions.

### Testing
- **Property-based fuzzing** (`src/tests/test_fuzz_properties.py`).
  Hypothesis deletes, duplicates, moves and inserts segments, replaces
  elements, and switches line breaks in generated files of every type. For
  any such input:
  - reading loses nothing without a word;
  - only documented errors are raised, and `check()` never raises;
  - no file value appears in a problem message;
  - a file that reads writes back the same way;
  - the 999 builder answers it, and a set it accepts reads with every
    segment.

  Run against the code from before the 2026-12-06 fixes, it finds the lost
  segments, the dates quoted in messages and the CRLF crash on its own.
  `X12SDK_FUZZ_EXAMPLES=2000` runs it longer than the default.
- **Coverage-guided fuzzing with Atheris, run by ClusterFuzzLite.**
  - `fuzz/fuzz_x12.py` passes each input through the readers, `check()`, and
    the 999 and TA1 builders. It treats as a crash any undocumented
    exception, a set that reads but holds fewer segments than it was given,
    or a 999 reply that does not read back.
  - Every pull request is fuzzed for five minutes, and `main` for thirty once
    a week. Both workflows are read-only.
  - The seed corpus is replayed through the target in the normal test suite
    (`src/tests/test_fuzz_target.py`), so the target can't silently break.

### Documentation and packaging
- **A versioning policy.** 3.x is the stable line: minor releases only add
  things, patch releases only fix bugs, and 4.0 comes no earlier than
  December 2027, announced a release ahead with deprecation warnings and a
  migration guide. The new Versioning page lists exactly which API is
  covered, and the two exceptions: security fixes and new checks may refuse
  input that was never valid. A new CI job (`api-check`) compares the public
  API of every pull request with the last release using griffe. It fails on
  a removal or breaking change unless the PR is labelled `major-release`.
- **The roadmap is current.**
  - Shipped items are marked.
  - The 999/TA1 and the 277CA moved to 3.3.0.
  - The old "3.0.0" plans are now additive 3.x work, with their removals
    dated to 4.0.
  - The denial rules and coordination-of-benefits loops moved to Q1 2027.
- **The README is down to the four common tasks** (737 lines to 302):
  - install, stability, and links to the guides on the documentation site;
  - the badges are at the top;
  - its `x12sdk-validate` example now shows the message the current release
    prints.

The security, changed and fixed entries below this line were contributed by
[jcc004](https://github.com/jcc004).

### Security
- **The LX assigned number accepts ASCII digits only.** `LX01` used the
  pattern `\d{1,6}`, which also matches Arabic-Indic and full-width digits, so
  `LX*١٢٣~` was accepted. It now must be `0` to `9`, as in the checks
  added in 3.1.0 (#57).

### Changed
- **Faster segment serialization.** `X12Segment._refuse_delimiters` now tests
  delimiter characters directly on the string instead of building a tuple and
  generator expression per field value, with no change to behaviour or
  validation rules (#67).
- **270: `III*ZZ*41` is accepted in loops 2110C and 2110D, and
  `IndustryCode.AMBULANCE_LAND` is now `41`.** The name was set to `31`, which
  made it a second name for `SKILLED_NURSING_FACILITY`, and the III02 code list
  had no `41`, so a 270 carrying `41` was rejected. Code that uses
  `AMBULANCE_LAND` now gets `41`, and a 270 built with it writes `III*ZZ*41`
  where it wrote `III*ZZ*31`, with no error; use `SKILLED_NURSING_FACILITY` for `31`. The
  same change is made in the 271 copy of the list, which its loops do not use.
  A 270 that was rejected is now accepted (#60).

### Fixed
- **Readers accept X12 text that starts with whitespace.** Blank lines, spaces
  or tabs before the `ISA` made `X12SegmentReader` and `X12ModelReader` raise
  `ValueError`, although `check` accepted the same text. That text is now read,
  also by everything built on the readers, such as `acknowledge_999` and
  `acknowledge_ta1`. This applies to X12 passed as a string; file paths are
  read as before (#80, closes #39).
- **A BPR with payment method `FWT` now requires the same account and bank
  fields as `ACH` and `BOP`.** The check listed `FTW`, which is not a payment
  method, so a wire-transfer BPR with those fields missing was accepted. This
  is stricter: an 835 with `BPR04` = `FWT` and no bank or account fields is
  now rejected where it was accepted before (#58).
- **835 CLP06 accepts any one- or two-character value**, in the 5010
  transaction and the 4010 and 5010 `ClpSegment`. The field was
  limited to its code list, so a remittance carrying any other code, for
  example `11`, `BL`, `CI` or `FI` from the 837 SBR09 list, was rejected. The
  code list (`ClpSegment.ClaimFilingIndicatorCode`) is unchanged, and an
  unlisted value of one or two characters is kept as a plain string and written
  back unchanged, as for the 271 EB03. Inputs that were rejected are now
  accepted; an empty value and one longer than two characters are still
  rejected. The field's JSON schema is now `anyOf` the enum and a string of one
  or two characters, where it was a reference to the enum (#59).

## 3.2.0 — 2026-11-30

### Security
- **The checks added in 3.1.0 accept ASCII digits only.** Python's `\d` also
  matches Arabic-Indic, full-width and other digits, so the HL number and
  version shown in messages, the ST01 code that picks the parser, and the
  plain numbers `spreadsheet_safe` leaves unescaped could be written in other
  digits. They now must be `0` to `9`: `-٣` is escaped in CSV output, and
  `ST*٨٣٥` is not a transaction set code. Found by
  [jcc004](https://github.com/jcc004) in #52.

### Changed
- A segment that follows the `LE` closing an `LS` to `LE` envelope in a 271
  (for example `REF`, `DTP`, `MSG` or `N3` after `LE`) is reported by name,
  for example "REF after LE in loop 2110C", for a subscriber (2110C) and a
  dependent (2110D). It was reported as an SE segment-count mismatch, which
  did not say which segment or where. A segment between `LS` and the first
  `NM1` of the envelope is reported the same way ("inside the LS to LE
  envelope"). For a parsed file both were already errors, so only the message
  changes and valid files are unaffected. A model built from a dict or from
  keyword arguments that carries such a segment, which the model used to
  ignore, now raises the same error.

### Fixed
- `x12sdk.validation.check`, `x12sdk-validate`, the playground and the MCP
  tools `validate_x12`, `parse_x12` and `list_claims` no longer raise or print
  a traceback when the parser cannot place a segment (for example an `HL`
  whose parent does not exist, followed by an `EB`). The file is reported as
  invalid with the parser's message ("Could not place EB segment ..."), as
  other malformed files already were.
- A further 2120 loop (`NM1`) after the `LE` of an `LS` to `LE` envelope in a
  271 was accepted and written back inside the envelope, ahead of the `LE`.
  It now raises `X12ParseException` ("NM1 after LE in loop 2110C").
- **271: an III segment after an EB (loops 2110C and 2110D) failed the
  transaction.** The 2115 loop model required an LS and an LE inside it, but
  the parser puts each III in its own 2115 loop and the LS*2120 / LE*2120
  envelope belongs to the 2110 loop. The 2115 model is now the III segment
  alone. Files with an III that were rejected before are accepted; nothing
  accepted before changes. User-visible model change: `Loop2115C` and
  `Loop2115D` no longer have `ls_segment`, `le_segment`, `loop_2120c` or
  `loop_2120d`; they were never usable, since a file with an III could not
  validate.
- **837I: NM108 and NM109 are optional in the operating physician loop
  (2310B, NM1*72)**, like the other 2310 loops. A file without them was
  rejected before and is accepted now.
- **837I: an NM1 with qualifier P3 raises an error that names it.** The
  institutional claim has no loop for it; the file was rejected with a
  message about an SE segment count or a model type. It is still rejected,
  now with `NM1 segment with entity identifier code P3 is not supported`.
  The error is now an `X12ParseException`, not a `ValidationError`.
- **837I: a REF in loop 2310D (rendering provider) failed the transaction.**
  `Loop2310DRefSegment` was built on the name segment instead of the
  reference segment, so every REF there was rejected. Files with such a REF
  are accepted now; nothing accepted before changes.
- A zero adjustment amount in a `CAS` segment (`CAS*CO*96*0`, or a zero in a
  later pair) is a present amount and is accepted; it was refused as
  missing. A reason with no amount, and an amount with no reason, are still
  refused. A `CAS` amount of 0 with no reason code in pairs 2 to 6, which
  was accepted by accident, is now refused too.
- `X12JsonEncoder` no longer rounds a `Decimal` that a double cannot hold.
  Behaviour change for callers: a value with 16 or more significant
  digits that does not survive a double unchanged is now written as a JSON string
  instead of a rounded number; every other `Decimal` is still a JSON number as before.
- Monetary and other decimal elements written as `1_000`, `1E3` or `+5` are
  now refused with a validation error; they were accepted and written back
  as different text. Behaviour change for callers: files carrying those
  forms that parsed before now fail. Plain forms (`-5.25`, `0.00`, `.5`) are
  unaffected.
- `x12sdk.tables`: a claim with no service lines now fills its CO/PR/OA/PI/CR
  amount columns from its claim-level `CAS` segments, and `member_id` reports
  an `NM1*QC` identifier only when its qualifier is the member identifier
  (`MI`).

### Documentation and packaging
- The documentation site has a `sitemap.xml` and an `llms.txt` (a plain-text
  map of the docs for AI assistants), and its pages carry descriptive titles
  and search descriptions, so search engines can find and summarise them.
- The package is marked Beta rather than Alpha. Its PyPI home page link now
  goes to the documentation, and its summary leads with what it does: parse,
  validate and generate HIPAA X12 files.
- The GitHub Actions used by CI, the docs build and the release are updated to
  their current major versions (#44).

## 3.1.0 — 2026-11-28

### Security
Found in a review of how the library treats input from someone else; the new
[Handling untrusted input](https://owgreen-dev.github.io/x12sdk/security.html)
page summarises the protections, and `SECURITY.md` says how to report a
vulnerability privately.

- **`allow_paths=False` makes the reading functions treat input as X12 text
  only.** Every reading function accepts X12 text or a path to a file, so a
  service passing on a string it received could be made to read a file on its
  own disk. `X12ModelReader`, `X12SegmentReader`, `iter_lines`, `read_lines`,
  `to_dataframe`, `write_csv`, `match_claims`, `match_rows` and `check` take
  `allow_paths` (default `True`, unchanged); with it off, `check` also stops
  saying whether a path exists. The MCP server and the playground use it.
  With paths allowed, only regular files are opened: a named pipe or device
  could block forever.
- **Writing X12 refuses a value that contains a delimiter** (X12 injection).
  A segment terminator or element separator inside a value ended the element
  early, so the rest of the value, for example `SMITH~NM1*PR*2*OTHER PAYER`
  in a patient name, was written as new segments. `x12()` now raises a
  `ValueError` naming the field; composite and repeating elements also refuse
  the component and repetition separators.
- **Validation errors no longer quote the rejected value.** Pydantic's
  messages included `input_value=...`, often PHI, which ends up in logs. The
  models now set `hide_input_in_errors`.
- **Decimal elements must be plain X12 decimals of at most 18 digits.**
  Python's `Decimal` accepted forms such as `1E+999999999`, which made the 835
  balancing check fail with a raw `decimal.Overflow` and could make writing
  build a string of a billion digits. They are now a validation error.
- **The file cannot choose what is imported.** ST01 was put into the name of
  the parser module imported for a transaction; it must now be a three-digit
  code of a supported set. Unsupported versions and codes are reported
  without quoting values that do not look like version identifiers.
- **An unknown segment is logged by name only when the name looks like a
  segment identifier**, without a traceback, so a malformed file cannot write
  its content into the application's logs.
- **Interchange delimiters must differ and must not be letters, digits or
  spaces** (the 4010 repetition position, which holds `U`, is exempt).
- **The MCP server's generators make at most 10,000 claims, members or
  patients per call**, so an assistant cannot be talked into tying up the
  machine.
- **`X12ParseException` messages no longer quote the file.** 3.0.0 said the
  message named the segment, loop and HL "but not the file's content". It
  could still include the HL number exactly as written, even when a
  malformed file put other text there, and the original error's text, which
  can quote a value. Files carry PHI, and error messages end up in logs. The
  HL number is now shown only when it is a plain number, and the original
  error is named by type only; it is still attached as `__cause__`.

## 3.0.0 — 2026-11-28

Loops and segments that the implementation guides let repeat are now lists in
the models, so files that repeat them are no longer rejected or silently
merged. **Code that reads these attributes needs updating** (usually adding
`[0]`); the table below lists every one. Written X12 output is unchanged, and
the high-level API (`x12sdk.tables`, `x12sdk.access`, matching, generation,
the CLI and the MCP server) is unchanged. Every change in this release was
contributed by [jcc004](https://github.com/jcc004) (#32 to #38, #40).

### Changed — breaking

| Transaction | Attribute | Before | After |
|---|---|---|---|
| 5010 837P | `Loop2300.loop_2310a` | `Optional[Loop2310A]` | `Optional[List[Loop2310A]]` (max 2) |
| 4010 837P | `Loop2300.loop_2305`, `loop_2310a` | `Optional[Loop]` | `Optional[List[Loop]]` |
| 4010 837P | `Loop2320.loop_2330d` | `Optional[Loop2330D]` | `Optional[List[Loop2330D]]` |
| 4010 837P | `Loop2400.loop_2420f`, `loop_2420g` | `Optional[Loop]` | `Optional[List[Loop]]` |
| 4010 837I | `Loop2300.loop_2305` | `Optional[Loop2305]` | `Optional[List[Loop2305]]` |
| 835 | `Footer.plb_segment` | `Optional[PlbSegment]` | `Optional[List[PlbSegment]]` |
| 834 | `Loop2000.loop_2100e`, `loop_2100g` | `Optional[Loop]` | `Optional[List[Loop]]` |
| 834 | `Loop2310.n3_segment` | `Optional[N3Segment]` | `Optional[List[N3Segment]]`; absent is `[]`, not `None` |
| 270 | `Loop2100C.dtp_segment`, `Loop2100D.dtp_segment` | `Optional[Loop2100DtpSegment]` | `Optional[List[Loop2100DtpSegment]]` (max 9); absent is `[]`, not `None` |
| 271 | `Loop2110C`, `Loop2110D`: `ls_segment`, `loop_2120c`/`loop_2120d`, `le_segment` | three attributes | `ls_loop_2120c`/`ls_loop_2120d`: `Optional[List[Loop2120CBlock]]`/`Optional[List[Loop2120DBlock]]`, each block holding one LS, its 2120 loops and its LE |
| 276, 277 | `Loop2000C.loop_2100c` | `Loop2100C` | `List[Loop2100C]` (`min_length=1`) |

```python
# 837P referring provider
claim.loop_2310a.nm1_segment            # 2.x
claim.loop_2310a[0].nm1_segment         # 3.0

# 835 provider-level adjustment
footer.plb_segment.adjustment_reason_code_1      # 2.x
footer.plb_segment[0].adjustment_reason_code_1   # 3.0

# 271 benefit-related entity
loop_2110c.loop_2120c[0].nm1_segment                      # 2.x
loop_2110c.ls_loop_2120c[0].loop_2120c[0].nm1_segment     # 3.0

# 276/277 service provider
loop_2000c.loop_2100c.nm1_segment       # 2.x
loop_2000c.loop_2100c[0].nm1_segment    # 3.0
```

Code that builds these models in Python passes lists; a single instance is not
wrapped for you. A parsed single occurrence is a one-item list.

Other behaviour changes:
- A malformed file that made a parser fail with a bare `KeyError`,
  `TypeError`, `AttributeError` or `LookupError` now raises
  `X12ParseException`. The message names the segment, the loop and the
  current HL (not the file's content) and keeps the original exception as
  `__cause__`. A repeated `BPR` in an 835 is a validation error saying so.
- A 276 service line with no TRN before it raises a `ValueError` naming SVC and
  TRN (a `ValidationError` or raw `AttributeError` before). Code that catches
  only `ValidationError` will not see it.
- A `DTP`, `REF` or `MSG` placed after `LE` in a 271 (an order violation) used
  to be moved before the `LS` silently; it is now reported, as an SE
  segment-count mismatch.
- Model dumps of the 271 2100A loop include `per_segment: []` when there is no
  PER.

### Fixed
- **Repeated loops are kept.** A claim with two referring providers (837P
  2310A), a repeated home health care plan (4010 2305), a repeated 2330D,
  2420F or 2420G; an 835 with more than one PLB; an 834 with several 2700
  reporting categories (the second used to overwrite the first), several 2100E
  or 2100G loops, or two address lines in 2310; a 271 with two
  benefit-related entities in one 2120 loop or two LS to LE envelopes in one
  2110; a 270 with two DTPs in 2100C or 2100D; and a 276 or 277 with a second
  service-provider name loop (two `NM1*1P`, as sent during a provider
  identifier transition) no longer fail or lose data.
- **An 835 with no claims** (a payment-only or provider-adjustment-only file)
  validates: `loop_2000` defaults to an empty list.
- **837I and 4010 837I accept up to 999 service lines**, the institutional
  guide's limit (it was 50).
- **837P: a REF in loop 2310D (supervising provider) no longer fails.**
  `Loop2310DRefSegment` was built on the name segment instead of the
  reference segment.
- **Segments of valid loops were dropped, or opened the wrong loop, without an
  error.** Each case now parses and writes back unchanged:
  - 4010 837P: loops 2010BC (`NM1*QD`), 2010BD (`NM1*AO`) and 2330H
    (`NM1*DQ`) were never routed, because their handlers were not named like
    the other loop handlers.
  - 4010 837I: loop 2010BD (`NM1*QD`), the 2310E qualifiers `77`, `LI` and
    `TL`, and loop 2330H (`NM1*FA`, whose handler named a constant that did
    not exist) were not routed. An `NM1*QC` inside an other subscriber loop
    replaced the dependent's own patient name loop 2010CA.
  - 5010 837P and 837D: the pay-to plan loop 2010AC used the billing
    provider's REF class, which rejected `2U`, `FY` and `NF`. It has its own
    class now, which also keeps the earlier `EI`, `SY`, `0B` and `1G`, so
    nothing that parsed before is rejected. 5010 837I 2010AC also accepts
    `REF*EI`.
  - 271: a `PER` after the information source name (2100A) was dropped;
    `Loop2100A` gains `per_segment`, up to three.
  - 834: an `NM1*36` inside a coordination of benefits loop 2320 also opened a
    member employer loop 2100D.
- **276: service lines after the first are no longer lost**, and a subscriber
  with HL04 = 1 that carries its own claims no longer crashes or attaches them
  to an earlier subscriber. The 277 gets the same subscriber handling, so a
  277 whose HL04 = 1 subscriber carries its own TRN or STC is accepted.

## 2.4.2 — 2026-11-28

### Security
- **CSV output no longer lets a spreadsheet run file text as a formula**
  (CWE-1236, CSV injection). X12 names and free text may start with `=`, `+`,
  `-` or `@`, so a crafted 835 or 837 could put a formula such as
  `=HYPERLINK(...)` into the CSV from `write_csv`, `x12sdk-table` or the
  playground's download, where Excel or LibreOffice would run it on opening.
  Such text is now prefixed with an apostrophe; plain numbers are unchanged.
  `write_csv(..., escape_formulas=False)` keeps the old output for programs
  that read the CSV, and the new `x12sdk.tables.spreadsheet_safe` applies the
  rule to one value. `read_lines` and `to_dataframe` are unchanged.
- **The playground declares a strict Content Security Policy**: it runs only
  its own scripts (moved from inline into `app.js`), and the page may not load
  or send anything to another site, so injected content could neither run nor
  send data anywhere. The Python runtime still loads in its worker from the
  pinned Pyodide CDN and PyPI.
- **Workflows pin every GitHub Action to a commit SHA**, so a moved tag cannot
  change what runs in CI or the release; Dependabot opens a pull request when
  a pinned action has a new release. Continuous integration also declares a
  read-only token.

## 2.4.1 — 2026-11-28

### Added
- **A browser playground** (`playground/`, published as a Hugging Face
  Space): check a file and see where it breaks, turn an 835 or 837 into a
  CSV, generate synthetic files and claim/remittance pairs, and match claims
  to payments. It runs the released x12sdk in Pyodide, so files are processed
  in the visitor's browser and never uploaded.
- **A documentation site** at https://owgreen-dev.github.io/x12sdk/: task
  guides (tables, checking files, generating, matching, reading and writing,
  denial analytics, MCP, CLI) and an API reference, built with Sphinx and
  Furo from `docs/`. Every Python example on it runs in the test suite
  (`test_docs.py`), and the build fails on any warning. `pip install
  "x12sdk[docs]"` installs the tools.

### Changed
- Each tagged release is listed in the official MCP Registry automatically
  once it is on PyPI, by a workflow authenticated with GitHub OIDC (no stored
  secret). `glama.json` names the maintainer for the Glama directory.

### Fixed
The four fixes below were contributed by [jcc004](https://github.com/jcc004)
(#27, #28, #29, #30).

- **A subscriber loop with HL04 = 1 that carries its own detail segments no
  longer crashes or loses its place.** The 270, 271 and every 837 parser set
  the current patient only when HL04 was 0, so such a subscriber raised a raw
  `TypeError` or `KeyError`, or its detail was attached to an earlier
  subscriber. The subscriber is now always the current patient until a
  dependent loop starts. The 837 parsers accept a claim directly under a
  subscriber who also has dependents, and a subscriber with HL04 = 1 and no
  dependent; the 270 and 271 still refuse a subscriber with HL04 = 1 and no
  dependent, with their existing error.
- **271: an empty NM1 last name or organization name is accepted in loops
  2100A, 2100B and 2100D**, as it already was in 2100C. It failed with a
  `string_type` error before; a value is still limited to 60 characters.
- **277: segments are no longer dropped while parsing.** Every service line
  after the first (with its STC and DTP) and the segments after a patient or
  claim loop without a TRN were lost, which showed only as an SE segment
  count mismatch. They are now kept and round-trip. `trn_segment` is
  optional on the 2200D and 2200E loops, so a claim without a TRN is
  accepted; `trace_number` returns None for it.
- **271: well-formed AAA03, AAA04 and EB03 code values are accepted.** These
  fields were limited to fixed lists, one copy per loop for AAA03 and AAA04,
  so a valid code outside a list (for example `72` or `73` in AAA03, `A8` in
  EB03) failed the whole transaction. Each list is now defined once, in
  `x12sdk.v5010.code_tables`, and gains `72` and `73` (AAA03) and `A8` (EB03).
  AAA03 and AAA04 also accept any other value of the right length. EB03 on
  the 271 and EQ01 on the 270 (the same service type code) accept, in each
  repetition, a known code, any other value of one or two characters, or an
  empty repetition (`30^`, `2^^30`), and the file serializes back byte for
  byte; a value longer than two characters, or an element empty throughout,
  is still rejected. Parsed values are plain strings, unchanged from the
  released version. Inputs rejected before are accepted; nothing accepted
  before changes, and the nested enum names on the segment classes still
  resolve.

## 2.4.0 — 2026-11-22

### Added
- **`x12sdk.tables` and `x12sdk-table`: an 835 or 837 as one row per service
  line**, for spreadsheets, SQL and pandas. `read_lines`, `to_dataframe`
  (pandas extra) and `write_csv`; `x12sdk-table remit.835 -o remit.csv` needs
  nothing extra. Remittance rows carry the payment, claim, patient, procedure,
  amounts and adjustments totalled by group plus every `GROUP-REASON` code;
  claim rows (837P, 837I, 837D) carry the claim, patient, payer, provider,
  diagnoses, revenue codes and teeth. The columns are fixed
  (`REMITTANCE_COLUMNS`, `CLAIM_COLUMNS`); claim and remittance rows join on
  `patient_control_number`. Composites are split on whatever component
  separator the file uses, so `HC>99213` reads like `HC:99213`. A claim paid
  without line detail still gets a row. Every 5010 835 and 837 in the test
  corpus reads; 4010 files are refused with a reason.

- **`x12sdk-validate`: checking files, with the answer in words.** Valid
  files are summarised (transactions, implementation, claims); for an invalid
  one each problem is located in the loop hierarchy (`loop 2000A #1 › loop
  2000B #1 › loop 2300 #1: ...`) without echoing the file's content. Unreadable
  input is explained (a malformed ISA envelope, not X12, file not found). Exits
  1 if any file is invalid; `--json` for machines. `x12sdk.validation.check()`
  from Python; the MCP server's `validate_x12` shares the same formatting.
- **`x12sdk.matching`: remittances joined to claims** on the patient control
  number. `match_claims` keeps every payment for a number (payments,
  reversals, corrections) and drops nothing: unanswered claims are
  `no remittance`, payments for claims not given are `no claim`.
  `match_rows` gives flat rows.
- **`scripts/benchmark.py`** and published numbers: an 835 reads at about
  8,200 claims/s and an 837P at about 2,100 on an Apple-silicon Mac. Memory
  grows with the largest transaction: about 540 MB peak for one 837P
  transaction of 10,000 claims.
- **MCP Registry entry** (`server.json`, launched with
  `uvx --from "x12sdk[mcp]==<version>" x12sdk-mcp`), and the ownership line
  the registry looks for in the README. A test keeps both in step with the
  package version.

### Changed
- The README opens with common tasks: tables, sample files, checking a file,
  AI assistants.
- The roadmap promises at least one release a month rather than one fixed
  release around the 20th; releases go out when a useful set is ready.

### Fixed
- **The dataset's service-line table could not be shown on Hugging Face**,
  and codes lost their leading zeros there. The viewer guessed column types
  from the CSVs, took procedure codes for numbers, and failed on the first
  dental code; revenue code 0510 read as 510. `scripts/build_dataset.py` now
  also writes the tables as JSON Lines, where codes are text and amounts
  numbers, and the dataset card declares every column's type and points the
  viewer at those files. The CSVs and X12 files are unchanged.

## 2.3.0 — 2026-11-20

### Added
- **The 837D dental claim (005010X224A2) parses and writes**, closing the
  read side of #2. It shares the professional claim's envelope and hierarchy;
  the claim carries orthodontic months (DN1) and missing or to-be-extracted
  teeth (DN2), and each line carries the dental procedure (SV3) with tooth
  numbers and surfaces (TOO). Four segments are new to the library: SV3,
  TOO, DN1 and DN2. Three synthetic samples join the round-trip sweep: a
  subscriber's filling, a child's orthodontic claim, and a tertiary claim
  whose crown was adjudicated by two earlier payers. Files declaring
  005010X224 or 005010X224A1 read with the same model.
- **`generate_837d` and `x12sdk-generate 837d`**, completing #2. Lines bill
  CDT codes under the `AD` qualifier; a line done to a tooth carries a TOO
  segment, with surfaces for a filling, and invented files mix those with
  lines that have no tooth (an exam, a cleaning). Both patient branches
  appear by default, and one payer is named throughout the file.
  `ServiceLineSpec` gains `tooth` and `surfaces`, validated against the
  Universal tooth numbers and the seven surface codes; the 837P and 837I
  refuse a tooth rather than dropping it.
- **`claims()` and `subscribers()` on the 837D**, the same flattened access
  the 837P and 837I have.
- **`generate_claim_pair`: a claim submission and the remittance that
  answers it**, from one specification, for the 837P, 837I or 837D. Every
  claim is answered by exactly one claim payment, linked by CLM01 = CLP01,
  with the same charges, line procedures, patient, payer and payee. Invented
  outcomes mix paid in full, contractual write-offs, patient cost share and
  outright denials (`denial_rate`). A `ClaimSpec`'s adjustments and status
  describe the payer's decision: they reach the 835 and are kept off the
  837. `build_835` gains `procedure_qualifier`, `patients` and `payee_npi`
  so a remittance can answer a particular submission; its output for
  existing seeds is unchanged, and a new test pins the README sample to what
  the library prints.
- **`x12sdk-mcp`, an MCP server for AI assistants**, behind the optional
  `mcp` extra (`pip install "x12sdk[mcp]"`). Five read-only tools:
  `validate_x12` (where and why a file fails, without echoing its content),
  `parse_x12`, `list_claims` (flat rows from an 837, 835, 276 or 277),
  `generate_x12` (any supported set, the same bytes as the library) and
  `generate_claim_pair`. The server works only on the text it is given: the
  reader also accepts file paths, and the server refuses them so an assistant
  cannot read files off the machine. A bad argument returns its explanation
  to the assistant. Built on the MCP Python SDK 2.x.
- **`scripts/build_dataset.py`**, which builds the public synthetic dataset
  of claims and remittances: X12 file pairs for the 837P, 837I and 837D with
  their 835s, and `claims` and `service_lines` tables read back out of those
  files with the library's own reader, plus a dataset card. The same
  arguments rebuild the same bytes. Outcomes are random, and the card says so.
  The dataset itself is published at
  https://huggingface.co/datasets/owgreen-dev/x12sdk under CC BY 4.0.

### Fixed
- **A service line adjudicated by more than one payer kept only the last
  adjudication** in every 837 except the new dental claim: the 837P, the 837I
  and both 4010 implementations. The 2430 initializer was guarded by
  `if TransactionLoops.X:`, which is always true, so each SVD reset the list.
  A claim sent to a secondary or tertiary payer lost the earlier payers' line
  decisions without an error. The audit suite gains a check for guards that
  can never be false, which finds exactly these four.

## 2.2.0 — 2026-10-21

### Added
- **Provider-level adjustments on generated 835s.** `generate_835` takes
  `provider_adjustments`: a count to invent, `ProviderAdjustmentSpec`s to
  follow (`provider_adjustment("WO", "25.00", "PCN000099")`), or the default,
  which invents one when the claims are invented and none when they are
  specified. Rendered as one PLB segment naming the payee, up to six pairs;
  BPR02 is derived as the claim payments less the adjustments, and a
  specification that would make it negative is rejected. `x12sdk-generate 835
  --provider-adjustments N`.
- **Employers and disability periods on generated 834s.** `EnrolleeSpec` takes
  `employers` (up to three `EmployerSpec`s, loop 2100D) and `disabilities`
  (`DisabilitySpec`s with type, dates and diagnosis, loop 2200). Invented
  rosters give every subscriber an employer, a quarter of them a second, and a
  fifth of all members a disability period, so the two repeating loops the
  audit suite found mis-parsed in 1.1.0 now have generated coverage.
- **`X12ModelWriter`**, the mirror image of `X12ModelReader`: a context manager
  that collects transaction models and writes them as one interchange when the
  block exits, through `write_transactions`, so envelopes and control numbers
  follow the same rules. The destination is a path, an open text stream, or
  nothing (the result stays on `writer.interchange`). If the block raises,
  nothing is written. `write()` rejects a non-transaction model at the call,
  not at the close.
- **`x12sdk-generate`**, a second console script: `x12sdk-generate 835 --seed 7
  --claims 2 [--out FILE]`, one subcommand per transaction set. Every option is
  a keyword argument of the matching `generate_*` function, so the command and
  the library call produce the same bytes; the README's opening example is now
  a command you can paste. The parsing CLI, `x12sdk`, is unchanged.
- **Python 3.14** is tested in CI and declared in the package classifiers. The
  suite passes unchanged; nothing in the package needed to move.

### Changed
- **Invented files differ from 2.1.0 for the same seed.** A default 835 now
  carries a PLB, a default 834 carries employers and disability periods, and
  the payee NPI is drawn earlier, so counts-based output (`claims=5`,
  `enrollees=5`) is not byte-identical to what 2.1.0 produced. Specified
  scenarios are unchanged except where they now ask for the new loops. Pin the
  x12sdk version where byte-stable fixtures matter.

## 2.1.0 — 2026-09-20

### Changed — behaviour
- **Every hierarchical transaction set now validates HL parent linkage.** Each
  HL segment's parent id must name the HL it is nested under, and ids must be
  unique within the transaction. Until now only the 270 and 271 checked this;
  every 837 implementation and the 276/277 pair accepted a dangling parent or
  a duplicate id in silence, so a file whose hierarchy could not be walked
  parsed as if it were fine. Found by the audit suite's mutation leg. All 68
  HL-bearing samples in the corpus pass the rule, so nothing in the corpus
  changes. **If you parse partner files with sloppy HL numbering, they will
  now be rejected**, with a message naming the HL and the parent it claims.


### Added
- **`generate_837i()`** — synthetic institutional claims, taking the same
  specification as `generate_837p`. SV2 revenue-code lines with the procedure
  as a composite, a facility type in CLM05, CL1 admission and status, and a
  statement date. **All eight supported transaction sets now generate**, which
  the 1.2.0 notes claimed prematurely. Three generated files join the corpus
  (92 to 95).
- **An audit suite**, `src/tests/audit/`, in the ordinary test run. Every bug
  class that has shipped in this codebase is now a generic detector applied to
  every transaction package: seven structural checks comparing what the models
  declare against what the parser and validators do; a construction leg that
  builds every loop and segment from its required fields alone; a repeat-stress
  leg that writes three of everything and requires every segment back exactly
  once; and a mutation leg that breaks one invariant in every corpus sample and
  requires rejection. Backtested against v1.0.0, it flags every defect found
  by hand this year, by name. See `repo-docs/AUDIT.md`, which also says what it
  cannot do.
- `scripts/backtest_audit.sh <tag>` runs the suite against an older tag with
  that tag's own code and corpus.

### Fixed
- **Three more repeating loops kept only their last occurrence** (#22), found
  by the suite's structural leg on its first run: 834 loop 2100D (member
  employer), 837P loop 2330C (other payer referring provider) and 4010 837
  loop 2330C (other payer patient information). Each was already declared a
  list, so a single occurrence looked correct and only a second exposed the
  overwrite. Not breaking.
- **A 4010 837 claim for a dependent with other-payer patient information could
  not parse** (#22). `NM1*QC` opens both loop 2330C and the dependent's 2010CA
  name loop there, and every matching handler runs in definition order; the
  unguarded 2010CA handler overwrote the dependent's name loop. Guarded.
- **`HiSegment` validated nothing inside its composites** (#23): all twelve
  fields were a bare `List`. They are `List[str]`; the corpus round trip is
  unchanged.
- **HSD rejected a segment with neither quantity nor qualifier** (#23). HSD01
  and HSD02 are a conditional pair; a segment carrying only period information
  is valid and can now be built.
- **A constructed 4010 ISA could not be rendered** (#23): its `x12()` read
  `self.delimiters`, which is `None` on a built segment. It now defaults the
  delimiters as the 5010 segment does.

## 2.0.0 — 2026-09-19

### Fixed — silent data loss
- **A 270 kept only the last EQ segment.** Loop 2110 repeats up to 99 times, so
  one inquiry may ask about several service types. The parser assigned a fresh
  loop on every EQ instead of appending, and the model held a single loop where
  the 271 correctly holds a list, so an inquiry covering medical, dental and
  vision parsed as vision alone with no error raised. Both sides are fixed.
  The handler also decided the subscriber-or-dependent branch from the current
  loop name, which was only safe while a single EQ was possible; the second EQ
  arrives while the context already sits inside the eligibility loop.
- **An 834 kept only the last disability period.** `Loop2000.loop_2200` is
  declared `List[Loop2200]` and repeats, but the parser assigned rather than
  appended. A single period looked correct because `X12SegmentGroup` wraps a
  lone record for a list field, which hid the defect. No sample in the
  inherited corpus carries a DSB at all. Found by sweeping every parser for
  the same shape after the 270 defect surfaced.

### Changed — breaking
Two fields on the 270 became lists. **Reading code that walked them directly
must index or iterate now.** Nothing else in the public API changed.

| field | before | after |
|---|---|---|
| `Loop2100C.loop_2110c` | `Optional[Loop2110C]` | `Optional[List[Loop2110C]]` |
| `Loop2100D.loop_2110d` | `Loop2110D` (required) | `List[Loop2110D]` (required, `min_length=1`) |

```python
# before
model.loop_2000a[0].loop_2000b[0].loop_2000c[0].loop_2100c.loop_2110c.eq_segment

# after
model.loop_2000a[0].loop_2000b[0].loop_2000c[0].loop_2100c.loop_2110c[0].eq_segment
```

The 271 already held lists here, so the two halves of the eligibility pair now
agree. Code using `members()` needs no change: the accessor already normalised
a single loop and a list to the same tuple.

Writers are unaffected. `X12SegmentGroup` accepts a single record for a list
field, so constructing a loop with one benefit still works either way.

### Added
- `generate_270` renders every benefit in the specification instead of
  refusing more than one. The guard existed only because the defect above made
  a second inquiry unrepresentable.
- Two samples added to the corpus for the repaired loops: a 270 asking about
  several service types on both branches, and an 834 with two disability
  periods. The round-trip sweep now covers 89 files.

## 1.2.0 — 2026-09-19

### Added
- **`generate_270()` and `generate_271()`** — synthetic eligibility inquiries
  and responses. Both sit on the same four-level hierarchy, and it carries the
  same subscriber/dependent branch as the 837, so generated files contain both
  by default. One `EligibilitySpec` builds an inquiry and the response to it,
  which is usually what a test fixture wants.
- **`generate_276()` and `generate_277()`** — synthetic claim status
  inquiries and responses. They share a five-level hierarchy, one deeper than
  eligibility, and carry the same subscriber/dependent branch, so generated
  files contain both by default. The inquiry states what was billed and the
  response answers with an STC status; on one seed the pair describes the same
  people and the same claims, because the demographics only the 276 renders
  are still drawn for both.
- **`generate_834()`** — synthetic benefit enrollment. The 834 is the one
  supported transaction with no HL hierarchy: a dependent is a separate member
  record told apart by INS01 and INS02 rather than a loop nested under the
  subscriber, and both kinds appear by default. Seven of the eight supported
  transaction sets now generate: 835, 837P, 834, 270, 271, 276 and 277. The
  institutional claim, 837I, is parsed and has accessors but no generator yet.

### Corrected after release
- The 1.2.0 notes claimed every supported transaction set could be generated.
  That was wrong: 837I has no generator. Seven of eight do. The PyPI
  description for 1.2.0 cannot be edited after upload, so it carries the
  original wording; this entry and the GitHub release notes are the
  correction.
- **`members()` on the 270 and 271, and `claims()` on the 276 and 277**, in
  `x12sdk.access`. Both pairs carry the same subscriber/dependent branch as
  the 837, so the same correctness trap applies: code written against one path
  reports nothing on a file using the other. Each yields a flat, frozen record
  carrying its context. A tracked claim reads its charge from AMT on an
  inquiry and from STC on a response, so a caller need not know which it
  holds. Verified against the whole corpus by requiring every EQ, EB and
  patient-level TRN segment in the raw files to be reachable.
- Fifteen generated files added to the sample corpus, which the round-trip
  sweep now covers (72 files to 87): six eligibility, six claim status and
  three enrollment, each covering subscriber-only, dependent-only and mixed.

### Changed
- **The 834 now validates SE01.** `validate_segment_count` was commented out on
  that transaction set alone, so it was the only one that accepted a wrong
  segment count in silence; every other set has always rejected it. All ten
  inherited 834 samples already carry a correct count, so nothing in the corpus
  changes. If you parse 834 files from a partner who miscounts SE01, they will
  now be rejected rather than parsed.

### Fixed
- `validate_hierarchy_ids` (270, 271) required every HL segment to be parented
  by the *previous* HL in the file, which is not an X12 rule. It made more than
  one subscriber per information receiver impossible: the second subscriber
  would have had to be parented by the first, while another check in the same
  validator required the information receiver. A provider checking eligibility
  for a list of patients is the ordinary use of a 270. The real parent-identity
  rules are kept, so nothing that validated before stops validating. No sample
  in the corpus has more than one subscriber, which is why it never fired.
- `_validate_duplicate_codes` in `x12sdk.validators` read `ref_segment` with a
  `get()` default, but on a model built in Python the key is always present and
  set to `None`; only the parser pre-seeds a list. Any constructed loop that
  left REF out raised `TypeError`. This affects every transaction set using the
  duplicate-REF and duplicate-AMT checks, not only eligibility.

## 1.1.0 — 2026-09-19

### Added
- **`write_transactions()`** in `x12sdk.io`. The library could read a complete
  file but not produce one: transaction models cover ST through SE, and the
  reader discards the ISA/GS/GE/IEA envelopes after reading delimiters and
  version. The writer supplies them, keeping IEA02 aligned with ISA13 and GE02
  with GS06, and deriving GS01/GS08 from the transaction's package rather than
  from ST03, which is optional on the 835. Consecutive transactions of the same
  type share a functional group.
- **`x12sdk.generate`** — synthetic transaction generation, because real files
  contain PHI and no public corpus exists. `generate_835(seed=..., claims=...)`
  returns a complete file; the same seed reproduces the same bytes and the
  global random state is never touched. Claims can be described exactly
  (`ClaimSpec`, `ServiceLineSpec`, `denial()`), with payment derived from charge
  minus adjustments so an unbalanced remittance cannot be specified.
- **`generate_837p()`** — synthetic professional claim submissions, built the
  same way. An 837 files a claim under the subscriber when the patient is the
  subscriber and under a dependent when they are not; generated files contain
  both branches by default, because code that walks the hierarchy commonly
  handles only the first and silently skips the other. `dependent_rate`
  chooses the mix and `SubmissionSpec` places each claim exactly. HL
  numbering, parent links and child flags are assigned by the builder, and
  the claim charge is checked against the service line total that the model
  requires.
- **`claims()` and `subscribers()`** on the 835, 837P and 837I transaction
  models, in the new `x12sdk.access` module. Answers the upstream request in
  LinuxForHealth/x12#77. On an 837 a claim sits under the subscriber when the
  patient is the subscriber and under a dependent when they are not; code
  written against one path runs without error on a file using the other and
  reports no claims, so this is a correctness trap rather than an
  inconvenience. `claims()` walks both and yields a flat, frozen record
  carrying the claim with its billing provider, subscriber, payer, patient,
  `is_dependent` and relationship. `patient` already points at whoever was
  treated. Yielded lazily, so a large file is not materialized. The 835
  version yields charge, payment, status, adjustments, service lines and the
  LX header number. Verified against the whole corpus by counting CLM, CLP and
  HL segments in the raw files and requiring the accessors to match.
- Six generated files added to the sample corpus, which the round-trip sweep
  now covers (66 files to 72): three remittances and three claim submissions,
  the latter covering the subscriber branch, the dependent branch and a mix.
- **`x12sdk.denials`** — denial analytics over 835 remittance advice.
  `iter_adjustments()` flattens every CAS adjustment (claim level and service
  line, all six reason positions per segment) into one record per reason code
  with the claim, line and remark-code context attached.
  `denial_summary()` aggregates by payer, adjustment group and reason code,
  counting payer-side groups (`CO`, `OA`, `PI`) by default and distinct claims
  rather than occurrences. Amounts stay `Decimal` throughout, so totals are
  exact. `to_dataframe()` is available with the new `pandas` extra.
- `iter_adjustments()` reaches claims through the transaction's own `claims()`
  accessor rather than walking loops itself, so there is one definition of how
  to reach a claim in an 835 and one place for it to be wrong.
- `categorize()` groups reason codes into analysis categories (eligibility,
  authorization, duplicate, timely filing, coordination of benefits and
  others). **No X12/WPC code-list text ships with x12sdk** — the descriptions
  are licensed separately. `load_code_descriptions()` reads a list you supply,
  and a test guards against that text being vendored in future.
- The category table deliberately leaves `A2` and `42` in `other`, although
  both are contractual write-offs in routine work. `contractual` is the
  category a denial review skips: `A2` is payer-discretionary in practice, and
  `42` was retired in favour of `45`, so a payer still sending it is itself
  worth a second look. The reasoning is recorded in the table and pinned by a
  test, so it is not later closed as an oversight. Override it with your own
  mapping if your book of business treats them as routine.

### Fixed
- `Loop2010Ba.ref_segment` (837P and 837I) and `Loop2000A.loop_2000b` (271)
  were declared `min_length=0` with no default, which made them required:
  building a subscriber in Python meant passing `ref_segment=[]` by hand, and
  omitting it failed validation. They now default to an empty list. The parser
  already pre-seeded one, so parsing and serialized output are unchanged.
- `Loop2100.validate_balance` (835) raised `TypeError` on any claim with no
  adjustments. It read `cas_segment` with a `get()` default, but the key is
  always present and set to `None` on a model built in Python; only the parser
  pre-seeds a list. A fully paid claim is ordinary, and constructing one was
  impossible.
- `Loop2110C.validate_red_cross_eb_ref_codes` (271) read a field named
  `ref_segments`, which does not exist — the field is `ref_segment`. The lookup
  always returned empty, so the American Red Cross reference check silently
  passed on every transaction. It now enforces the rule.

## 1.0.0 — 2026-09-19

First release of x12sdk, continuing [LinuxForHealth x12](https://github.com/LinuxForHealth/x12)
from its final 0.57.0 (June 2022).

### Changed
- **Migrated to Pydantic v2** (`pydantic>=2,<3`, plus `pydantic-settings`).
  Closes the upstream request in LinuxForHealth/x12#141. The round-trip oracle
  over all 66 sample files passes unchanged, so parsing and serialization
  behaviour is preserved. What this means if you use the models directly:
  - Model methods follow v2 names: `model_dump()` / `model_validate()` rather
    than `dict()` / `parse_obj()`, and `model_fields` rather than `__fields__`.
  - `Optional[...]` fields now carry an explicit `None` default, so they stay
    optional under v2 rules.
  - Cross-field checks are `@model_validator(mode="after")` and receive the
    model instance; per-field checks are `@field_validator` and take
    `info: ValidationInfo` when they need other fields.
  - Date fields that the parser resolves to a `date`/`datetime` now declare
    that in their annotations (previously some claimed `str` only).
  - `x12.api` / the `api` extra remain removed (see below), and
    `pydantic.BaseSettings` moved to `pydantic-settings`.

### Fixed (during the v2 port)
- `IdcSegment.identification_card_count` was declared
  `Optional[int] = conint(gt=0)`, which put a *type* in the default slot
  instead of constraining the field. It is now
  `Optional[Annotated[int, Field(gt=0)]] = None`, so the bound is enforced.
  Serialized output is unchanged.
- `Cr5Segment.segment_name` in the 4010 module overrode a base field without a
  type annotation, which v2 rejects outright.
- Renamed the package and import namespace from `linuxforhealth.x12` to
  `x12sdk`; the CLI command is now `x12sdk` (was `lfhx12`).
- Moved packaging from `setup.cfg` to `pyproject.toml` (`[project]`);
  fixed the invalid `setuptools>-42` build requirement that broke
  `pip install -e .`.
- Minimum Python is now 3.10 (was 3.8).
- Adopted ruff for linting.

### Fixed
- 834: the member coverage provider information loop (LX, loop 2310) raised
  `TypeError` because the parser tested loop membership on the parser
  context instead of the coverage record. The `enroll-employee-managed-care`
  sample now parses.
- `LxSegment.assigned_number` (LX01, an N0 element) is now the digit string
  from the transaction instead of an `int`, so values written with leading
  zeros (`LX*01`) serialize back unchanged. Call `int()` where a number is
  needed. The 835 duplicate-line check compares numeric values, so `01` and
  `1` are still treated as the same line number.
- Corrected the `enroll-employee-managed-care.834` sample: its member-level
  `DTP*358` is not a valid loop 2000 date qualifier; the sibling enrollment
  sample's `356` (eligibility begin) is used.
- Repeated segments are never dropped. The parser stored the first
  occurrence of a segment as a dict and appended only when the loop
  initializer had pre-seeded a list; a second occurrence of any segment the
  initializer missed was silently discarded, and the first failed validation
  (dict where a list was declared). Two safety nets now apply to every
  transaction: the parser promotes a repeated dict to a list, and
  `X12SegmentGroup` accepts a single record for a `List[...]` field.
- Pre-seeded the repeatable segments that initializers missed: 835 loop 1000A
  `PER`; 837I loop 2300 `NTE`; 271 loop 2100A `PRV`. (Independently confirmed
  by MdClarity/x12 PR #5 for the 835 and 837I cases.)
- 837I: loop 2440 (`LQ` form identification + `FRM`) had a model but no
  initializer, so the segments were dropped from every service line. Added
  the initializer and the `loop_2440` field on loop 2400.
- 837 4010 (X096A1, X098A1): loop 2305 (`CR7` home health care plan + `HSD`)
  had a model but no initializer, so the segments were dropped. Added the
  initializer, and allowed the claim entity loops (2310) to follow loop 2305.
- Decimal fields serialize with the scale they were parsed with (`HSD*VS*2`
  no longer comes back as `HSD*VS*2.00`). Amounts written with two decimals
  are unchanged. **Behaviour change for segments you construct yourself:**
  `Decimal("37.5")` now serializes as `37.5`, not `37.50`; pass
  `Decimal("37.50")` when two places are required.
- `test_loop_initializers.py` asserts every list-typed segment field is
  pre-seeded by its transaction's parsing module; `test_repeatable_segments.py`
  and five new synthetic samples cover the repaired loops.

### Added
- `test_resource_roundtrip.py`: every sample under `src/tests/resources/`
  (61 files) must parse, validate, and serialize back byte for byte.
  Upstream exercised only a subset of the samples.

### Removed
- The experimental FastAPI endpoint (`lfhx12-api`, `x12.api`,
  `X12ApiConfig`), its `api` extra, and the Dockerfile / container tooling.
  x12sdk is an SDK and CLI; wrap it in the web framework of your choice.

### Upstream issues (LinuxForHealth/x12) and their status in x12sdk
- Carried over as x12sdk issues: #102 837D dental, #101 820 premium payment,
  #100 278 services review, #77 generator-based accessors, #40 composite
  fields as first-class models, #50 ISO 3166-1 alpha-3 in CUR, #141 Pydantic
  v2 port.
- Done here: #38 import sorting (ruff `I` rules); #125 coverage (measured in
  CI with a fail-under gate); #124 source code scanning (CodeQL workflow);
  #126 license scanning (`pip-licenses` CI step).
- Won't do, because the API and container layer was removed: #140 s390x
  image, #135 OAuth2 for the API, #134 HTTPS for the API, #133 Basic Auth
  for the API, #123 image scans, #120 Helm chart. Wrap the SDK in your own
  service if you need an endpoint.
- Dropped: #59 model generation; its tracker (LinuxForHealth/bluesteel) is
  inactive.

### Migration from `linuxforhealth-x12`
| before | after |
|---|---|
| `pip install linuxforhealth-x12` | `pip install x12sdk` |
| `from linuxforhealth.x12.io import X12ModelReader` | `from x12sdk.io import X12ModelReader` |
| `lfhx12 -m -p file.x12` | `x12sdk -m -p file.x12` |
| `lfhx12-api` | removed |
