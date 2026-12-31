---
myst:
  html_meta:
    description: "Parse an 835 remittance (ERA) file in Python and load it into a pandas DataFrame: one row per paid service line, with payments, adjustments, CARC and RARC codes."
---

# Parse an 835 file into a pandas DataFrame

An 835 is the electronic remittance advice (ERA) a payer sends back: what it
paid on each claim and why it paid less than was billed. This page reads one
into a pandas DataFrame and answers the usual first questions: how much was
paid, what was adjusted, and which claims were denied.

## Install

```shell
pip install "x12sdk[pandas]"
```

No 835 to hand? Make a synthetic one. It is seeded, so the same command
gives the same file, and nothing in it is real patient data:

```shell
x12sdk-generate 835 --seed 7 -o remit.835
```

## Read the file

```python
from x12sdk.tables import to_dataframe

frame = to_dataframe("remit.835")
print(frame.shape)
print(frame[["patient_control_number", "claim_status_code", "line_charge",
             "line_paid", "adjustment_codes"]].head())
```

Each row is one paid service line (an `SVC` segment), with the payment, the
claim and the patient repeated on every line of that claim. The columns are
fixed, whatever the file holds; the full list is
{data}`x12sdk.tables.REMITTANCE_COLUMNS`. The [Tables guide](tables.md)
describes each group of columns.

`to_dataframe` also takes X12 text instead of a path, so a file read from S3
or a database works the same way:

```python
with open("remit.835") as handle:
    text = handle.read()

same = to_dataframe(text)
```

## Amounts are exact

Money columns hold Python `Decimal` values, so totals add up to the cent, as
the payer's do. Convert to floats only when a library needs them:

```python
from decimal import Decimal

money = ["line_charge", "line_paid", "co_amount", "pr_amount",
         "oa_amount", "pi_amount", "cr_amount"]

print(sum(frame["line_paid"].dropna(), Decimal(0)))   # exact
numeric = frame.astype({column: float for column in money})
print(numeric["line_paid"].sum())            # float, for plotting or numpy
```

## One row per claim

A claim's own amounts (`claim_charge`, `claim_paid`,
`claim_patient_responsibility`) repeat on each of its lines. Take them once
per claim, from its first line:

```python
first_lines = frame["line_number"].isna() | (frame["line_number"] == 1)
claims = frame[first_lines][
    ["patient_control_number", "claim_status_code", "claim_charge",
     "claim_paid", "claim_patient_responsibility"]]
print(claims.head())
```

A claim paid without line detail has one row with no `line_number`, which
`isna` keeps. Do not remove duplicates by claim number instead: a claim that
is reversed and paid again appears several times under the same number, and
each appearance counts towards the total.

`claim_status_code` is CLP02: `1` processed as primary, `2` as secondary,
`4` denied, `22` a reversal of an earlier payment.

```python
denied = claims[claims["claim_status_code"] == "4"]
print(len(denied), "denied claims")
```

## What was adjusted, and why

The adjustments on each line are totalled by group code: `co_amount`
(contractual obligation, written off by the provider), `pr_amount` (patient
responsibility), and `oa_amount`, `pi_amount` and `cr_amount`.
`adjustment_codes` lists each one as `GROUP-REASON`, such as `CO-45;PR-2`,
where the reason is the claim adjustment reason code (CARC). Remark codes
(RARC) are in `remark_codes`.

To count reasons, split the list into one row per adjustment:

```python
reasons = (
    frame["adjustment_codes"]
    .dropna()
    .str.split(";")
    .explode()
    .value_counts()
)
print(reasons)
```

For amounts by reason code and payer, with denials sorted from routine
adjustments, use the [denial analytics](denials.md) helpers rather than
splitting strings.

## Many files at once

Payers send one 835 per payment, so a month is often hundreds of files. Read
them one by one and join the frames:

```python
import glob

import pandas as pd

frames = [to_dataframe(path) for path in sorted(glob.glob("remit*.835"))]
month = pd.concat(frames, ignore_index=True)
print(month.groupby("payer_name")["line_paid"].sum())
```

## When a claim in the file is bad

By default a problem anywhere in the file stops the read, so you never get a
table with claims quietly missing. Real files sometimes hold a claim that
does not balance. To keep every valid claim and get a list of the ones left
out, read in lenient mode:

```python
errors = []
frame = to_dataframe("remit.835", strict=False, errors=errors)
for error in errors:
    print(error.claim, error.location, error.message)
```

## Save it

```python
frame.to_csv("remit.csv", index=False)
```

For a CSV straight from the command line, safe to open in a spreadsheet:

```shell
x12sdk-table remit.835 -o remit.csv
```

## Next

- [Pairs and matching](matching.md): join each claim (837) to the payment
  that answered it.
- [Checking files](validation.md): find exactly where a file breaks the
  guide.
- [Generating synthetic files](generating.md): test data for every
  transaction set, including claims with their remittances.
