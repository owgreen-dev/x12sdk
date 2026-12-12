---
myst:
  html_meta:
    description: "Build the 999 implementation acknowledgment and the TA1 interchange acknowledgment for a received X12 file in Python, with each error placed on its segment and element."
---

# Acknowledgments (999 and TA1)

A receiver answers an interchange at two levels:

- the **TA1** answers the envelope (ISA to IEA): could it be read, and do its
  control numbers and counts agree;
- the **999** answers each functional group in it: which transaction sets
  were accepted, and for a rejected set, which segments and elements are in
  error.

x12sdk builds both for any file it can read: for testing a submitter, for a
mock payer, or for checking what a clearinghouse would say before you send.

```python
from x12sdk.acknowledge import acknowledge_999, acknowledge_ta1

ack = acknowledge_999("claims.837")
ta1 = acknowledge_ta1("claims.837")
```

Pass `allow_paths=False` when the file comes from someone else, so the text
is never read as a path on your machine.

## What a 999 says

Each transaction set is checked on its own, so one bad set does not hide the
others. For a group of three sets where the second has a bad code in a
billing provider's name and a claim's service line has a bad unit:

```text
AK1*HC*3051*005010X222A2~
AK2*837*0001*005010X222A2~
IK5*A~
AK2*837*0002*005010X222A2~
IK3*NM1*7*2010AA*8~
IK4*2**7~
IK3*SV1*36*2400*8~
CTX*CLM01:PCN000001~
IK4*3**7~
IK5*R*5~
AK2*837*0003*005010X222A2~
IK5*A~
AK9*P*3*3*2~
```

| Segment | Says |
|---|---|
| `AK1` | The group answered: its GS01, GS06 and GS08 |
| `AK2` | One transaction set: its ST01, ST02 and ST03 |
| `IK3` | A segment in error, its position counting ST as 1, and its loop |
| `CTX` | For an 837, the claim the segment is in, by CLM01 |
| `IK4` | An element in error: its position in the segment and why |
| `IK5` | The set's verdict: `A` accepted, `R` rejected, and why |
| `AK9` | The group's verdict (`A`, `P` partly, `R`) and the counts |

The checks are the library's own: every rule that applies when a set is
read, from code values and lengths to required segments and HL linkage. A
rule that spans segments, such as a claim total that does not match its
lines, rejects the set with `IK5*R*I5` and no IK3, since no one segment or
element is at fault.

Set-level and group-level problems get their own codes:

| Problem | Reported as |
|---|---|
| SE01 does not count the set | `IK5*R*4` |
| SE02 differs from ST02 | `IK5*R*3` |
| No SE before the next ST or GE | `IK5*R*2` |
| A transaction set x12sdk does not read | `IK5*R*1` |
| An implementation version it does not know | `IK5*R*I6` |
| Two sets with the same ST02 | `IK5*R*23` on both |
| A control or invisible character in an element | `IK3` with `IK4` code `6` (invalid character); the value is not copied |
| A segment with no identifier | `IK5*R*5` inside a set; the group is rejected when it is outside one |
| No GE, GE02 differs from GS06, GE01 wrong | `AK9*R` with `AK905` 3, 4 or 5 |
| A segment in the group but outside any set | `AK9*R`, with no set counted as accepted |
| A segment the set's model has no place for | `IK3` with code `2` at its position |

`report_accepted_sets=False` leaves accepted sets out, as some receivers do;
by default every set gets an AK2 loop, as Medicare's do.

## What a TA1 says

`TA1*000000001*260101*1200*A*000` means the envelope is sound. Otherwise
TA104 is `R` and TA105 is the first problem found:

| Note | Problem |
|---|---|
| `001` | ISA13 and IEA02 differ |
| `005`, `007` | ISA05 or ISA07 (sender or receiver qualifier) is not two letters or digits |
| `006`, `008` | ISA06 or ISA08 (sender or receiver ID) is blank, too short, or holds a character that can't be written back |
| `014`, `015` | ISA09 is not a date, ISA10 not a time |
| `017` | ISA12 is not `00501` |
| `018` | ISA13 is not nine digits |
| `019`, `020` | ISA14 or ISA15 is not a valid code |
| `021` | IEA01 does not count the functional groups |
| `022` | The ISA does not have 16 elements |
| `023` | The file ends before IEA |
| `024` | A group has no GE, or a segment is outside its envelope |

Receivers usually send a TA1 only when ISA14 asks for one or the envelope is
rejected; whether to send it is up to you. The reply is its own interchange
(ISA, TA1, IEA) with no functional group. When the received sender or
receiver can't be written back, the reply uses `SENDER` or `RECEIVER` (with
qualifier `ZZ`) in its place, and the TA1 note says why.

## Privacy

An acknowledgment goes back to the sender, but it can still end up in logs
and tickets. x12sdk never copies a rejected value into a 999 (IK404 is not
used), and names a claim by its CLM01 only when that CLM01 is not itself in
error. Data element numbers (IK402) come from the X12 data dictionary, which
is licensed, so they are left out; both are optional in the 999.
