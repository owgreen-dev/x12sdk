# x12sdk

![License](https://img.shields.io/github/license/owgreen-dev/x12sdk)
![CI](https://github.com/owgreen-dev/x12sdk/actions/workflows/continuous-integration.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue)
[![x12sdk MCP server](https://glama.ai/mcp/servers/owgreen-dev/x12sdk/badges/score.svg)](https://glama.ai/mcp/servers/owgreen-dev/x12sdk)

Read, check and generate HIPAA X12 health care transactions in Python:
claims (837P, 837I, 837D), remittances (835), eligibility (270/271), claim
status (276/277) and enrollment (834).

**[Try it in your browser](https://huggingface.co/spaces/owgreen-dev/x12sdk-playground)**:
check a file and see where it breaks, turn an 835 into a CSV, or generate
sample files, with nothing to install. The page runs x12sdk in your browser
tab, so your file is never uploaded. Guides and the API reference are at
**[owgreen-dev.github.io/x12sdk](https://owgreen-dev.github.io/x12sdk/)**.

- **835 or 837 to a spreadsheet:** `x12sdk-table remit.835 -o remit.csv`, one
  row per service line.
- **Sample files with no PHI:** realistic synthetic claims and remittances
  from a seed, or a [ready-made dataset](https://huggingface.co/datasets/owgreen-dev/x12sdk)
  of 30,000 claims with their remittances.
- **Every transaction typed and checked:** each file parses into
  [Pydantic v2](https://docs.pydantic.dev/) models validated against the
  implementation guide rules, and writes back out byte for byte.
- **For AI assistants:** an [MCP server](#ai-assistants-mcp) that reads,
  checks and generates X12 through the library.

Everything runs locally; no file is uploaded anywhere. Building a service on
it? Read [Handling untrusted input](https://owgreen-dev.github.io/x12sdk/security.html)
(pass `allow_paths=False` for files you receive).

## Common tasks

### Turn an 835 or 837 into a table

```shell
pip install x12sdk
x12sdk-table remit.835 -o remit.csv
```

```python
from x12sdk.tables import read_lines, to_dataframe

rows = read_lines("remit.835")       # list of dicts, one per service line
frame = to_dataframe("remit.835")    # pandas: pip install "x12sdk[pandas]"
```

An 835 becomes one row per paid service line: the payment, the claim, the
patient, the procedure, what was charged and paid, and the adjustments totalled
by group (`co_amount`, `pr_amount`, `oa_amount`, `pi_amount`, `cr_amount`)
alongside every `GROUP-REASON` code. An 837 (professional, institutional or
dental) becomes one row per billed line, with diagnoses, revenue codes and
teeth where they apply. Claim rows and remittance rows join on
`patient_control_number` (CLM01 = CLP01). The columns are fixed
(`x12sdk.tables.REMITTANCE_COLUMNS`, `CLAIM_COLUMNS`), so a pipeline built on
them does not move. For one row per adjustment instead, see
[Denial analytics](https://owgreen-dev.github.io/x12sdk/guide/denials.html).

One claim that does not balance stops a strict read. With
`x12sdk-table remit.835 --lenient` (or `read_lines(..., strict=False,
errors=errors)`) the rows hold every valid claim and each claim left out is
listed with the rule it broke; see
[lenient mode](https://owgreen-dev.github.io/x12sdk/guide/tables.html).

### Get sample 837 and 835 files

There is no shareable corpus of real X12: every claim and remittance carries
protected health information. x12sdk generates valid files from a seed
instead:

```shell
x12sdk-generate 835 --seed 7 --claims 2 --payer-name "EXAMPLE HEALTH PLAN" --payee-name "EXAMPLE MEDICAL GROUP"
```

or, from Python:

```python
from x12sdk.generate import generate_835

print(generate_835(seed=7, claims=2, payer_name="EXAMPLE HEALTH PLAN",
                   payee_name="EXAMPLE MEDICAL GROUP"))
```

Either way:

```
ISA*00*          *00*          *30*SYNTHETICPAYER *30*SYNTHETICPROV  *260101*1200*^*00501*000000001*0*T*:~
GS*HP*SYNTHETICPAYER*SYNTHETICPROV*20260101*1200*1*X*005010X221A1~
ST*835*0001~
BPR*I*1734.53*C*CHK************20260101~
TRN*1*0922121677*1661318600~
N1*PR*EXAMPLE HEALTH PLAN~
N3*9265 MAIN AVE~
N4*FRANKLIN*IL*85642~
PER*BL*SYNTHETIC EDI SUPPORT*TE*8005550100~
N1*PE*EXAMPLE MEDICAL GROUP*XX*1260181593~
LX*1~
CLP*PCN000001*1*1797.81*1258.47**CH*148194179472~
NM1*QC*1*ANDERSON*LINDA****MI*X410965605~
SVC*HC:71046*1797.81*1258.47**1~
CAS*CO*45*539.34~
...
PLB*1260181593*20251231*L6*-8.63~
SE*21*0001~
GE*1*1~
IEA*1*000000001~
```

The same seed reproduces the same bytes. Every file parses through the
library's own validators, round-trips byte for byte, and carries both the
subscriber and the dependent branch of the hierarchy, the place real code
loses claims. All nine supported transaction sets generate, a claim can be
generated together with the remittance that answers it, and scenarios can be
described exactly, from a denial pattern to a multi-employer enrollment. See
[Generating files](https://owgreen-dev.github.io/x12sdk/guide/generating.html), or download the
[dataset](https://huggingface.co/datasets/owgreen-dev/x12sdk).

### Check a file

```shell
x12sdk-validate claims.837 remit.835
```

```
claims.837: valid — 1 transaction (837, 005010X222A2), 12 claims
remit.835: INVALID
  loop 2000A #1 › loop 2000B #1 › loop 2300 #1: Claim Amount (CLM02) != Service Line Total (the sum of the line charges)
```

It exits 1 if any file is invalid, so it can gate a build; `--json` prints
one record per file. A claim whose total does not match its lines, a missing
required segment, an unknown code value, a wrong segment count, a hierarchy
whose parent ids do not line up: each is reported with where it is, without
echoing the file's content. From Python, `x12sdk.validation.check(path)`
returns the same result.

### Match remittances to claims

```python
from x12sdk.matching import match_claims, match_rows

for match in match_claims("claims.837", ["remit-1.835", "remit-2.835"]):
    print(match.patient_control_number, match.outcome, match.billed, match.paid)
```

Claims and payments join on the patient control number (CLM01 = CLP01).
Every payment for a number is kept (a payment, a reversal, a corrected
payment), and nothing is dropped: a claim no remittance answers is
`no remittance`, a payment for a claim you did not give is `no claim`.
`match_rows` gives the same as flat rows for a CSV or a DataFrame.

> x12sdk is the maintained continuation of
> [LinuxForHealth x12](https://github.com/LinuxForHealth/x12), which stopped at
> 0.57.0 in June 2022. It runs on **Pydantic v2 and Python 3.10–3.14**.

Supported transaction sets:

| Set | Implementation | What it is | Parse | Generate | Accessors |
|---|---|---|---|---|---|
| 837P | 005010X222A2 | Professional claim | yes | `generate_837p` | `claims()`, `subscribers()` |
| 837I | 005010X223A3 | Institutional claim | yes | `generate_837i` | `claims()`, `subscribers()` |
| 837D | 005010X224A2 | Dental claim | yes | `generate_837d` | `claims()`, `subscribers()` |
| 835 | 005010X221A1 | Claim payment / remittance advice | yes | `generate_835` | `claims()` |
| 834 | 005010X220A1 | Benefit enrollment and maintenance | yes | `generate_834` | |
| 270 / 271 | 005010X279A1 | Eligibility inquiry / response | yes | `generate_270` / `generate_271` | `members()` |
| 276 / 277 | 005010X212 | Claim status inquiry / response | yes | `generate_276` / `generate_277` | `claims()` |
| 277CA | 005010X214 | Claim acknowledgment | yes | | |
| 999 | 005010X231A1 | Implementation acknowledgment | yes | | |

Every transaction is parsed into a validated Pydantic model and can be
serialized back to X12; the test suite asserts that round trip reproduces
each sample file byte for byte.

## Install

```shell
pip install x12sdk
```

From source:

```shell
git clone https://github.com/owgreen-dev/x12sdk
cd x12sdk
python3 -m venv .venv && source .venv/bin/activate
pip install --upgrade pip
pip install -e .
```

## Stability and versions

3.x is the stable line. Minor releases (about one a month) only add things,
and patch releases only fix bugs. A change that could break code waits for
4.0, which comes no earlier than December 2027 and is announced at least one
release ahead, with deprecation warnings and a migration guide. Security fixes
may refuse input that was never valid X12; they are listed under Security in
the changelog. The details, including exactly which API is covered, are in
[Versioning](https://owgreen-dev.github.io/x12sdk/versioning.html).

## More in the docs

The [documentation site](https://owgreen-dev.github.io/x12sdk/) has a guide
for each of these:

- [Reading files](https://owgreen-dev.github.io/x12sdk/guide/reading.html):
  the models, `claims()`, `subscribers()` and `members()`, and writing X12 back
  out
- [The CLI](https://owgreen-dev.github.io/x12sdk/guide/cli.html): `x12sdk`,
  `x12sdk-table`, `x12sdk-validate` and `x12sdk-generate`
- [Generating files](https://owgreen-dev.github.io/x12sdk/guide/generating.html):
  every set, scenarios, provider adjustments, matched claim and remittance
  pairs
- [Acknowledgments](https://owgreen-dev.github.io/x12sdk/guide/acknowledgments.html):
  the 999 and TA1 for a file you received
- [Denial analytics](https://owgreen-dev.github.io/x12sdk/guide/denials.html):
  one row per adjustment, reason-code categories and code lists
- [Performance](https://owgreen-dev.github.io/x12sdk/performance.html) and
  [handling untrusted input](https://owgreen-dev.github.io/x12sdk/security.html)

## AI assistants (MCP)

<!-- mcp-name: io.github.owgreen-dev/x12sdk -->

`x12sdk-mcp` is an [MCP](https://modelcontextprotocol.io) server, so an AI
assistant can read, check and generate X12 with the library instead of
guessing at the format. Install the optional extra:

```shell
pip install "x12sdk[mcp]"
claude mcp add x12sdk -- x12sdk-mcp      # Claude Code; other clients: run x12sdk-mcp over stdio
```

| Tool | What it does |
|---|---|
| `validate_x12` | Parses X12 text against the implementation guide; for an invalid file, where and why it failed |
| `parse_x12` | Each transaction as JSON, loop by loop |
| `list_claims` | One flat row per claim from an 837 (P, I or D), 835, 276 or 277 |
| `generate_x12` | A synthetic file of any supported set, reproducible from a seed |
| `generate_claim_pair` | A synthetic 837 and the 835 that answers it |

Every tool is read-only and works on the text it is given: the server never
opens files or the network, and refuses a file path rather than reading it.
What a tool returns does reach the assistant, though, so give it real claims
only if your organization is permitted to share PHI with that assistant. The
generators exist so that you need not.

## Migrating from `linuxforhealth-x12`

| before | after |
|---|---|
| `pip install linuxforhealth-x12` | `pip install x12sdk` |
| `from linuxforhealth.x12.io import X12ModelReader` | `from x12sdk.io import X12ModelReader` |
| `lfhx12 -m -p file.x12` | `x12sdk -m -p file.x12` |
| `lfhx12-api` (FastAPI endpoint) | removed; wrap the SDK in your own service |

See [CHANGELOG.md](CHANGELOG.md) for everything that changed.

## Development

```shell
pip install -e ".[dev]"
ruff check src
pytest --cov
```

`src/tests/audit/` is a suite of generic detectors, one per bug class that has
shipped here, run over every transaction set on every commit; it is described,
limits included, in [repo-docs/AUDIT.md](repo-docs/AUDIT.md).

Where the project is going, release by release, is in [ROADMAP.md](ROADMAP.md).

Contributions are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md) (Apache-2.0,
DCO sign-off, no copyrighted standards text, no real PHI). To add a
transaction set, see [repo-docs/NEW_TRANSACTION.md](repo-docs/NEW_TRANSACTION.md);
the design is described in [repo-docs/DESIGN.md](repo-docs/DESIGN.md).

## Provenance and related work

x12sdk is a fork of **[LinuxForHealth x12](https://github.com/LinuxForHealth/x12)**
by Dixon Whitmire and the LinuxForHealth contributors (IBM), released under
the Apache License 2.0. The models, parser, readers, and test corpus
originate there; x12sdk exists to keep that work usable on current Python
and Pydantic. The original LICENSE is retained, and attribution and
trademark notes are in [NOTICE](NOTICE) and [TRADEMARK.md](TRADEMARK.md).
x12sdk is not affiliated with or endorsed by IBM, LinuxForHealth, or the
Linux Foundation.

- **[MdClarity/x12](https://github.com/MdClarity/x12)** — an independent
  fork by MD Clarity (Cary Lee) that completed a Pydantic v2 migration and
  added type checking and fuzzing in 2026. x12sdk's port is written
  separately from the 2022 upstream; their work is acknowledged here and
  their fixes are welcome upstream in x12sdk.
- **[pyx12](https://github.com/azoner/pyx12)** — the long-standing Python X12
  validator/converter (XML/dict output, map-driven). Choose pyx12 for
  validation against X12 maps; choose x12sdk for typed Python models.
- **[edi-835-parser](https://github.com/keiron-stoddart/edi-835-parser)** —
  a popular 835-only parser with pandas output.

## License

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
