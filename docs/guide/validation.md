---
myst:
  html_meta:
    description: "Validate HIPAA X12 835 and 837 files in Python or from the command line, and see exactly where a file breaks and why."
---

# Checking files

```shell
x12sdk-validate claims.837 remit.835
```

```text
claims.837: valid — 1 transaction (837, 005010X222A2), 12 claims
remit.835: INVALID
  loop 2000A #1 › loop 2000B #1 › loop 2300 #1: Claim Amount 9161.47 != Service Line Total 161.47
```

Every problem names **where** it is, as a path through the loops a person
can follow in the file, and **what** is wrong, in words. The file's content
is never echoed, so the output is safe to paste into a ticket.

The command exits 1 if any file is invalid, so it can gate a build or a
pre-submission step. `--json` prints one record per file:

```shell
x12sdk-validate --json remit.835
```

A `-` reads standard input, `x12sdk-validate - < remit.835`, and is shown as
`standard input`, or as `-` in the JSON. It can be given once, beside any
number of files.

## What is checked

The file is parsed into the models for its implementation guide, and the
rules those models carry are enforced as it is, for example:

- a required segment is missing;
- a code value is not one the guide allows;
- a claim's total does not match its service lines (837: CLM02 is the sum of
  the line charges);
- an 835 does not balance:
  - a service line's charge less its adjustments is not its payment;
  - a claim's line payments less its claim-level adjustments are not the
    claim payment;
  - the total paid (BPR02) is not the claim payments less the provider
    adjustments (PLB);
- the transaction's segment count (SE01) is wrong, or SE02 is not ST02;
- the envelope does not hold together:
  - a set has no SE, or two sets in a group share an ST02;
  - GE or IEA counts or control numbers are wrong;
  - something comes after the IEA;
- a segment can't be placed where it is (for example a service line after
  the 835's PLB), so the set would lose it;
- the hierarchy's parent ids do not line up.

These are the structural and arithmetic rules of the implementation guide,
not a payer's own edits.

A file that cannot be read as X12 at all is reported as such ("not an X12
file", "the interchange envelope is incomplete or malformed") rather than
with a traceback.

## From Python

```python
from x12sdk.validation import check

result = check("remit.835")          # a path or X12 text
if not result.valid:
    for problem in result.problems:
        print(problem.where, "—", problem.message)
else:
    for transaction in result.transactions:
        print(transaction.transaction_set, transaction.implementation, transaction.claims)
```

{func}`~x12sdk.validation.problems` turns the `ValidationError` raised by
{class}`~x12sdk.io.X12ModelReader` into the same plain-language list, for
code that reads files itself.

## In the browser

The [playground](https://huggingface.co/spaces/owgreen-dev/x12sdk-playground)
runs the same check on a pasted or dropped file, inside your browser tab.
