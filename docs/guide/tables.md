---
myst:
  html_meta:
    description: "Turn an 835 remittance or 837 claim file into a CSV or pandas DataFrame in Python, one row per service line."
---

# Tables: an 835 or 837 as rows

The most common thing anyone does with an 835 is put it in a spreadsheet. An
X12 file is nested loops, so x12sdk flattens it to **one row per service
line**, with fixed columns.

```shell
x12sdk-table remit.835 -o remit.csv
x12sdk-table claims.837 -o claims.csv
x12sdk-table remit.835 > remit.csv              # without -o, to standard output
x12sdk-table - < remit.835 > remit.csv          # from standard input
```

From Python:

```python
from x12sdk.tables import read_lines, to_dataframe, write_csv

rows = read_lines("remit.835")        # a list of dicts, one per service line
frame = to_dataframe("remit.835")     # pandas: pip install "x12sdk[pandas]"

with open("remit.csv", "w", newline="") as out:
    write_csv("remit.835", out)
```

Each function accepts a path, X12 text, a model from
{class}`~x12sdk.io.X12ModelReader`, or a list of models.
{func}`~x12sdk.tables.iter_lines` yields the same rows one at a time.

## When a claim is bad: lenient mode

By default any problem in the file stops the read, so one claim that does not
balance means no rows at all. Real payer files sometimes have such a claim. In
lenient mode the rows hold every valid claim, and each claim left out is
reported with the rule it broke:

```python
from x12sdk.tables import read_lines

errors = []
rows = read_lines("remit.835", strict=False, errors=errors)
for error in errors:
    print(error.transaction, error.claim, error.location, error.message)
```

```console
x12sdk-table remit.835 --lenient -o remit.csv
```

The CLI writes the rows and lists what it left out on standard error. Its exit
status is 1 when anything was left out, 2 when the file could not be read at
all, and 0 for a clean file. Without `--lenient`, a bad file gives a short list
of problems and the hint to use it.

What lenient mode does and doesn't do:

- **An 835 keeps every valid claim.** When a claim is left out, the payment
  total (BPR02) can no longer balance, and that is reported once.
- **Other transaction sets are skipped whole.** A failed 837 or other
  transaction is reported, and reading carries on with the next one.
- **Envelope problems still stop the read.** A missing SE, wrong GE or IEA
  counts, data after the IEA, or a hidden character means the file as a whole
  can't be trusted.
- **Nothing is shortened.** A claim with a segment that has no place in it is
  left out, never kept without that segment. The same goes for the rest of
  the transaction: if a segment outside the claims has no place, no claims
  are kept from that transaction.
- **`error.claim` is the claim's own number from the file** (CLP01), so you
  can find it. The location and message never quote the file.

## What an 835 row holds

One row per paid service line (SVC): the payment (payer, payee, trace
number, method, amount and date), the claim (patient control number, status,
payer claim number, charge, payment and patient share), the patient, the
procedure and its modifiers, what the line was charged and paid, units, the
service date, and the adjustments:

- totalled by group: `co_amount` (contractual), `pr_amount` (patient
  responsibility), `oa_amount`, `pi_amount`, `cr_amount`;
- and every one listed in `adjustment_codes` as `GROUP-REASON`, for example
  `CO-45;PR-2`;
- with the line's remark codes in `remark_codes`.

The full list is {data}`x12sdk.tables.REMITTANCE_COLUMNS`.

## What an 837 row holds

One row per billed line, for professional, institutional and dental claims
alike: the billing provider, payer, subscriber and patient (with whether the
patient is a dependent), the claim's charge, facility code, frequency and
diagnoses, and the line's procedure, modifiers, charge, units and date, with
the revenue code on institutional claims and the tooth and surfaces on
dental ones. The full list is
{data}`x12sdk.tables.CLAIM_COLUMNS`.

## Joining claims to payments

Claim rows and remittance rows share `patient_control_number` (CLM01 on the
837, CLP01 on the 835), which is how real files link. For the join done for
you, outcomes included, see [Pairs and matching](matching.md).

## Rules worth knowing

- **The columns are fixed**, not inferred from the file, so a pipeline
  built on them does not change shape with its input.
- **Amounts are `Decimal`** in Python, so totals are exact, and plain
  numbers in the CSV.
- **A file holds one kind.** An interchange that mixes 835 and 837
  transactions is refused by `to_dataframe` and `write_csv`, because their
  columns differ; filter `read_lines` on `transaction_set` to split it.
- **5010 only.** A 4010 file is reported as unsupported rather than read
  wrongly.
- **The CSV is safe to open in a spreadsheet.** X12 text may start with `=`,
  `+`, `-` or `@`, which Excel and other spreadsheets would run as a formula,
  so `write_csv` and `x12sdk-table` prefix such text with an apostrophe
  (plain numbers such as `-12.50` are left alone). Pass
  `escape_formulas=False` only when the CSV goes to a program, not a
  spreadsheet. {func}`~x12sdk.tables.spreadsheet_safe` applies the same rule
  to a single value. `read_lines` and `to_dataframe` return the values
  unchanged.

For one row per *adjustment* rather than per line, and summaries by reason
code, see [Denial analytics](denials.md).
