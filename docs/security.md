# Handling untrusted input

X12 files carry protected health information, and the files a service
receives come from someone else: trading partners, uploads, AI assistants.
This page lists what x12sdk does to make such input safe, and the few things
your code has to do.

## What you need to do

**Turn off file paths for input you did not create.** For convenience, every
reading function accepts either X12 text or a path to an X12 file. When the
string comes from someone else, a path would let them make your service read a
file on its own disk, such as another customer's claims. Pass
`allow_paths=False`, and the string is only ever read as X12 text:

```python
from x12sdk.generate import generate_835
from x12sdk.io import X12ModelReader
from x12sdk.tables import read_lines
from x12sdk.validation import check

uploaded = generate_835(seed=1, claims=2)  # stands in for a request body

with X12ModelReader(uploaded, allow_paths=False) as reader:
    models = list(reader.models())
rows = read_lines(uploaded, allow_paths=False)
result = check(uploaded, allow_paths=False)
```

`X12ModelReader`, `X12SegmentReader`, `iter_lines`, `read_lines`,
`to_dataframe`, `write_csv`, `match_claims`, `match_rows` and `check` all
accept it. With paths off, `check` gives the same answer for a path that
exists and one that does not, so it cannot be used to probe your disk. The MCP
server and the browser playground always read text only.

**Keep raw exceptions out of user-facing responses.** x12sdk keeps file
content out of its own error messages (see below). Still, turn errors into a
response with {func}`~x12sdk.validation.check` or
{func}`~x12sdk.validation.problems`, which report where a file breaks and
why, rather than sending a traceback.

**Log the message, not the error's details.** A pydantic `ValidationError`
hides the input in its text (`str(error)`), but `error.errors()` and
`error.json()` include the input of each failing field by default, and for
a rule on the whole transaction that is the whole transaction. Log
`str(error)`, use `check()` and its `problems`, or call
`error.errors(include_input=False)`.

## What x12sdk does for you

| Risk | Protection |
|---|---|
| Reading files named in the input | `allow_paths=False`, above. With paths allowed, only regular files are opened, never a named pipe or device, which could block forever. |
| PHI in error messages and logs | Validation errors never quote the rejected value in their text: not a date, an amount or free text (their `errors()` and `json()` do include it; see above). A code is shown only when it looks like an X12 code, and an HL number only when it is a plain number. `X12ParseException` names the segment, loop and HL but not the file's content. A segment the parser does not know is logged by name only when the name looks like a segment identifier. |
| Injection when writing X12 | Writing refuses any value that contains the segment terminator or element separator, which would otherwise end the element early and let the rest be read as new elements or segments. Composite and repeating elements also refuse the component and repetition separators. Values holding a line break, or of a type that can't be written as text, are refused too, and the ISA refuses ISA11/ISA16 values that clash with the other delimiters. The error names the field, not the value. |
| Data lost without a word | A transaction set whose loops cannot hold every segment it was given is refused, so a missing HL segment cannot move one patient's claims under another, and a repeated name segment cannot replace the first. The reader also refuses a set with no SE, a segment outside any set or after the IEA, an SE02 that differs from ST02, a repeated ST02 in a group, a line break inside a segment, and GE/IEA counts or control numbers that do not match. An 835 must balance at the line, claim and payment level, so a service line moved to another claim or a dropped claim is refused. The 999 builder names each segment the model would lose (IK3 code 2). Tested in `src/tests/test_lost_segments.py`. |
| Formulas in CSV output | `write_csv`, `x12sdk-table` and the playground prefix text that a spreadsheet would run as a formula. See [Tables](guide/tables.md). |
| Numbers that exhaust memory | Decimal elements must be plain X12 decimals of at most 18 digits. `1E+999999999` and similar forms are rejected before anything sums or writes them. |
| Confusing delimiters | An interchange whose delimiters repeat, or are letters, digits or spaces, is rejected (for the repetition separator ISA11, from version 00501). Delimiters must be visible ASCII or the ASCII separator controls 0x1C to 0x1F: NUL, TAB and non-ASCII characters are refused. A line break can only be the segment terminator. |
| Hidden text | Data holding a control character or an invisible formatting character (zero-width, bidirectional override, Unicode tag characters) is refused, so text can't be hidden from a person or an AI assistant reading it. The 999 builder reports it as an invalid character (IK4 code 6) and never copies it. |
| Choosing what is imported | The transaction set code (ST01) and version (GS08/ST03) pick the parser module. Both are checked against the sets the library supports before anything is imported. |
| Oversized calls from an AI assistant | The MCP server reads at most 5,000,000 characters of X12 per call, and its generators make at most 2,000 claims, members or patients per call. Its tools never look at the file system, so they cannot say whether a path exists. |

Two fuzzers look for what these checks miss:
- `src/tests/test_fuzz_properties.py` uses Hypothesis to mutate files of every
  type in the normal test suite.
- `fuzz/fuzz_x12.py` is a coverage-guided Atheris target. ClusterFuzzLite
  runs it on every pull request and weekly on `main`.

Both treat any of these as a failure: an undocumented exception, lost
segments, a file value in a message, or an unreadable 999 reply.

The test suite checks each of these in `src/tests/test_untrusted_input.py`.
It includes runs that replace every element of every segment with a marker,
all at once and one element at a time, and assert that the marker never
appears in an error. One of the markers is eight digits long, so it reaches
the date checks. HL numbers and SE01 are counters: they are shown when they
are plain numbers.

## Reporting a vulnerability

Please report security problems privately, through
[GitHub's private vulnerability reporting](https://github.com/owgreen-dev/x12sdk/security/advisories/new),
not in a public issue. The [security policy](https://github.com/owgreen-dev/x12sdk/blob/main/SECURITY.md)
says what to include and what happens next.
