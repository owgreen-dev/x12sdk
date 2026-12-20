# Sources for transaction structure

x12sdk implements the structure of X12 transactions in code. It does not
reproduce X12 implementation guides (TR3s) or code-list descriptions (see
NOTICE and CONTRIBUTING.md), and its maintainers do not use them for this
work. This file records the public sources used for each transaction set added
since the fork, so anyone can check where the structure came from.

What was taken from these sources: segment order, loops and repeats, element
positions, usage, types and lengths, and bare code values. Enum member names
and docstrings are written for x12sdk. No prose was copied.

**Test-time check, not a source.** The audit suite's leg 5
(`src/tests/audit/test_pyx12_oracle.py`) runs generated files through
[pyx12](https://github.com/azoner/pyx12) (BSD), whose maps of the 5010 guides
were written independently. Its findings were fixed in the generators from its
reported element positions and usage codes; nothing of pyx12 is copied or
vendored, and the package does not depend on it.

## 999 implementation acknowledgment (005010X231A1) and the TA1 segment

Added in 3.3.0. All sources accessed 2026-12-05.

Public reference pages:
- Stedi, HIPAA 999 reference: https://www.stedi.com/edi/hipaa/transaction-set/999-A1
  (segment order, loops 2000/2100/2110, usage and repeats, GS01 `FA`, which
  field names a business unit for each transaction set)
- Stedi, X12 005010 segment pages for AK1, AK2, IK3, CTX, IK4, IK5, AK9 and
  TA1, under https://www.stedi.com/edi/x12-005010/segment/ (element positions,
  types and lengths)
- Stedi, X12 005010 element pages 715, 716, 717, 618, 620, 621 and I18, under
  https://www.stedi.com/edi/x12-005010/element/ (bare code values)

Public companion guides:
- Indiana Health Coverage Programs, TA1/999 companion guide (v1.8, September
  2026): https://in.gov/medicaid/providers/files/TA1-999-ihcp-5010-companion-guide.pdf
- Wisconsin ForwardHealth, 999 companion guide:
  https://www.dhs.wisconsin.gov/publications/p0/p00268.pdf
- Wisconsin ForwardHealth, TA1 companion guide:
  https://www.dhs.wisconsin.gov/publications/p0/p00269.pdf
- CMS Standard Companion Guide 837P (CEDI, v5.7, October 2026):
  https://cedi.wellpointfederal.com/documents/20124/298626/837P_CG_CEDI.pdf
- WPS, Medicare Part B 837P companion guide (v9.0, August 2026):
  https://www.wpshealth.com/resources/files/med_b_837p_companion.pdf
- CGS, Medicare 837P companion guide (v10.0, August 2026):
  https://www.cgsmedicare.com/pdf/edi/837p_compguide.pdf
- CGS, "Understanding the 999" job aid (2014):
  https://www.cgsmedicare.com/pdf/asc_x12n_v005010_jobaid.pdf

Where these sources disagree, x12sdk reads every variant they show and
writes the one the base standard describes. Two examples: files naming
`005010X231` as well as `005010X231A1` are read, and loop identifiers longer
than four characters (such as `2010BA`) are accepted in IK303 and CTX04.

## 277CA health care claim acknowledgment (005010X214)

Added in 3.3.0. All sources accessed 2026-12-05.

Public reference pages:
- Stedi, HIPAA 277CA reference: https://www.stedi.com/edi/hipaa/transaction-set/277-B3
  (loop and segment order, usage and repeats, GS01 `HN`, the conditions for
  the provider, claim and service line levels)
- Stedi, X12 005010 segment pages for BHT, HL, NM1, TRN, DTP, STC, QTY, AMT,
  REF and SVC, under https://www.stedi.com/edi/x12-005010/segment/ (element
  positions, types and lengths)

Public companion guides:
- South Carolina Department of Health and Human Services, 277CA companion
  guide (2013): https://scdhhs.gov/sites/dhhs/files/managedcare/277CA%20Companion%20Guide_Final_0.pdf
  (element usage per loop, BHT values, HL codes and HL04 rules, the qualifiers
  for NM1, TRN, DTP, QTY, AMT and REF, SVC01 qualifiers)
- CGS, 999 and 277CA job aid (2013): https://www.cgsmedicare.com/pdf/999_277ca_jobaid.pdf
  (accepted and rejected structures, provider-level rejection)
- CMS Standard Companion Guide 837P (CEDI, v5.7, October 2026), listed above
  (accepted and rejected 277CA structures)
- Blue Shield of California Promise, secondary 277CA companion guide (2020):
  https://www.blueshieldca.com/content/dam/bsca/en/shared/documents/legacy/BSP_2020_Promise_Secondary_277CA_Adjudicated_Encounters_Companion_Guide.pdf
  (which claim transaction values the trace numbers carry)

The claim status category, claim status and entity identifier codes used in
STC are external code lists with their own maintainer. x12sdk keeps them as
written and does not list them or their descriptions.
