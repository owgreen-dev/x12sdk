"""
tables.py

One row per service line, for remittances and claims: the shape a
spreadsheet, a SQL table or a DataFrame wants, which is not the shape X12
arrives in.

    from x12sdk.tables import read_lines, to_dataframe

    rows = read_lines("remit.835")          # list of dicts, one per service line
    frame = to_dataframe("remit.835")       # the same, as a pandas DataFrame

Or from the shell, with no pandas needed:

    x12sdk-table remit.835 -o remit.csv

An 835 becomes one row per paid service line, with the payment, the claim it
belongs to, and its adjustments totalled by group (``co_amount``,
``pr_amount`` ...) alongside every ``GROUP-REASON`` code. An 837 (professional,
institutional or dental) becomes one row per billed service line, with the
claim, patient, payer and provider. Claim and remittance rows share
``patient_control_number`` (CLM01 = CLP01), which is how the two join.

Columns are fixed and documented in :data:`REMITTANCE_COLUMNS` and
:data:`CLAIM_COLUMNS`, so a pipeline built on them does not move when a file
lacks some segment: an absent value is ``None``. Amounts stay ``Decimal`` and
dates stay ``date``, so totals are exact; convert them yourself if you need
floats.

For one row per adjustment instead of per line, with reason-code categories,
see :mod:`x12sdk.denials`.
"""

from __future__ import annotations

import csv
import datetime
import importlib
import io
import locale
import re
import sys
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Dict, Iterator, List, Optional, Sequence, TextIO, Tuple

from pydantic import ValidationError

from .io import TransactionFailure, X12ModelReader
from .parsing import X12ParseException
from .support import (
    _cannot_encode,
    _describe_refused_path,
    _read_x12_from_stdin,
    _write_to_stdout,
)

# Spreadsheets read a cell that starts with one of these as a formula
# (CWE-1236, CSV injection). X12 text allows =, + and - in names and
# free text, so a crafted file could otherwise run a formula in Excel.
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_PLAIN_NUMBER = re.compile(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)")


def spreadsheet_safe(value: Any) -> Any:
    """
    ``value``, made safe to open in a spreadsheet.

    A text value starting with ``=``, ``+``, ``-``, ``@``, a tab or a carriage
    return is prefixed with an apostrophe, so Excel, LibreOffice and Google
    Sheets show it as text instead of running it as a formula. Numbers, and
    text that is a plain number such as ``-12.50``, are returned unchanged.
    """
    if (
        isinstance(value, str)
        and value.startswith(_FORMULA_PREFIXES)
        and not _PLAIN_NUMBER.fullmatch(value)
    ):
        return "'" + value
    return value


#: The columns of an 835 row, one row per paid service line, in order.
REMITTANCE_COLUMNS: Sequence[str] = (
    "transaction_set",
    "transaction_control_number",
    "payer_name",
    "payer_id",
    "payee_name",
    "payee_npi",
    "payment_trace_number",
    "payment_method",
    "payment_amount",
    "payment_date",
    "patient_control_number",
    "payer_claim_control_number",
    "claim_status_code",
    "claim_filing_indicator",
    "claim_charge",
    "claim_paid",
    "claim_patient_responsibility",
    "claim_adjustment_codes",
    "patient_last_name",
    "patient_first_name",
    "member_id",
    "line_number",
    "procedure_qualifier",
    "procedure_code",
    "modifiers",
    "revenue_code",
    "units_paid",
    "line_charge",
    "line_paid",
    "service_date",
    "co_amount",
    "pr_amount",
    "oa_amount",
    "pi_amount",
    "cr_amount",
    "adjustment_codes",
    "remark_codes",
)

#: The columns of an 837 row, one row per billed service line, in order.
CLAIM_COLUMNS: Sequence[str] = (
    "transaction_set",
    "transaction_control_number",
    "implementation",
    "billing_provider_name",
    "billing_provider_npi",
    "payer_name",
    "subscriber_last_name",
    "subscriber_first_name",
    "member_id",
    "patient_last_name",
    "patient_first_name",
    "is_dependent",
    "relationship_code",
    "patient_control_number",
    "claim_charge",
    "facility_code",
    "claim_frequency_code",
    "principal_diagnosis",
    "diagnosis_codes",
    "claim_service_date",
    "line_number",
    "procedure_qualifier",
    "procedure_code",
    "modifiers",
    "revenue_code",
    "units",
    "line_charge",
    "line_service_date",
    "tooth_number",
    "tooth_surfaces",
)

_ADJUSTMENT_GROUPS = ("CO", "PR", "OA", "PI", "CR")
_CAS_POSITIONS = range(1, 7)


def _composite(value: Optional[str]) -> List[str]:
    """
    Splits a composite such as ``HC:99213:25`` into its components.

    The models keep a composite as the file wrote it, and files choose their
    own component separator (``:`` and ``>`` are both common). Codes and
    qualifiers are letters and digits, so the first other character is the
    separator.
    """
    if not value:
        return []
    match = re.search(r"[^A-Za-z0-9]", value)
    return value.split(match.group(0)) if match else [value]


def _procedure(value: Optional[str]) -> Dict[str, Optional[str]]:
    parts = _composite(value)
    return {
        "procedure_qualifier": parts[0] if parts else None,
        "procedure_code": parts[1] if len(parts) > 1 else None,
        "modifiers": ";".join(p for p in parts[2:6] if p) or None,
    }


def _adjustments(cas_segments) -> Dict[str, Any]:
    """Totals by group code, and every ``GROUP-REASON`` in file order."""
    totals = {group: Decimal("0.00") for group in _ADJUSTMENT_GROUPS}
    codes: List[str] = []
    for cas in cas_segments or []:
        group = cas.adjustment_group_code
        for n in _CAS_POSITIONS:
            reason = getattr(cas, f"adjustment_reason_code_{n}", None)
            if reason is None:
                continue
            amount = getattr(cas, f"monetary_amount_{n}", None) or Decimal("0.00")
            if group in totals:
                totals[group] += amount
            codes.append(f"{group}-{reason}")
    row = {f"{group.lower()}_amount": total for group, total in totals.items()}
    row["adjustment_codes"] = ";".join(codes) or None
    return row


def _date(segments, qualifiers, field: str):
    # a loop holds either a list of date segments or, in places, a single one
    if segments is not None and not isinstance(segments, (list, tuple)):
        segments = [segments]
    for segment in segments or []:
        if segment.date_time_qualifier in qualifiers:
            return _first_day(getattr(segment, field, None))
    return None


def _first_day(value):
    """
    A date period as a date: a range (RD8, CCYYMMDD-CCYYMMDD) gives its first
    day, so the column holds dates whether a file wrote one day or a range.
    """
    if isinstance(value, str):
        match = _DATE_RANGE.fullmatch(value)
        if match:
            try:
                return datetime.datetime.strptime(match.group(1), "%Y%m%d").date()
            except ValueError:
                return value
    return value


_DATE_RANGE = re.compile(r"(\d{8})-\d{8}")


def _line_remarks(loop_2110) -> Optional[str]:
    codes = [
        str(lq.form_identifier)
        for lq in getattr(loop_2110, "lq_segment", None) or []
        if str(getattr(lq, "code_list_qualifier_code", "")).upper() == "HE"
        and lq.form_identifier
    ]
    return ";".join(codes) or None


def remittance_lines(transaction) -> Iterator[Dict[str, Any]]:
    """
    One row per service line of an 835, in file order.

    A claim paid without line detail (no 2110 loops) still gets one row, with
    the line columns empty, so no payment is lost from the table.
    """
    header = transaction.header
    bpr = header.bpr_segment
    trn = header.trn_segment
    payee_n1 = transaction.loop_1000b.n1_segment
    context = {
        "transaction_set": "835",
        "transaction_control_number": header.st_segment.transaction_set_control_number,
        "payer_id": getattr(
            transaction.loop_1000a.n1_segment, "identification_code", None
        ),
        "payee_npi": payee_n1.identification_code
        if payee_n1.identification_code_qualifier == "XX"
        else None,
        "payment_trace_number": getattr(trn, "reference_identification_1", None),
        "payment_method": bpr.payment_method_code,
        "payment_amount": bpr.total_actual_provider_payment_amount,
        "payment_date": getattr(bpr, "eft_effective_date", None),
    }
    for paid in transaction.claims():
        clp = paid.claim.clp_segment
        patient = paid.patient
        claim_adjustments = _adjustments(paid.adjustments)
        claim = dict(
            context,
            payer_name=paid.payer_name,
            payee_name=paid.payee_name,
            patient_control_number=clp.patient_control_number,
            payer_claim_control_number=clp.payer_claim_control_number,
            claim_status_code=clp.claim_status_code,
            claim_filing_indicator=clp.claim_filing_indicator_code,
            claim_charge=clp.total_claim_charge_amount,
            claim_paid=clp.claim_payment_amount,
            claim_patient_responsibility=clp.patient_responsibility_amount,
            claim_adjustment_codes=claim_adjustments["adjustment_codes"],
            patient_last_name=patient.name_last_or_organization_name
            if patient
            else None,
            patient_first_name=patient.name_first if patient else None,
            member_id=patient.identification_code
            if patient and patient.identification_code_qualifier == "MI"
            else None,
        )
        lines = paid.service_lines
        if not lines:
            row = dict(claim, **claim_adjustments)
            yield {column: row.get(column) for column in REMITTANCE_COLUMNS}
            continue
        for number, loop_2110 in enumerate(lines, start=1):
            svc = loop_2110.svc_segment
            row = dict(
                claim,
                line_number=number,
                **_procedure(svc.composite_medical_procedure_identifier_1),
                revenue_code=svc.revenue_code,
                units_paid=svc.units_of_service_paid_count,
                line_charge=svc.line_item_charge_amount,
                line_paid=svc.line_item_provider_payment_amount,
                service_date=_date(
                    loop_2110.dtm_segment, ("472", "150"), "production_date"
                ),
                remark_codes=_line_remarks(loop_2110),
                **_adjustments(loop_2110.cas_segment),
            )
            yield {column: row.get(column) for column in REMITTANCE_COLUMNS}


def _service(line):
    for name in ("sv1_segment", "sv2_segment", "sv3_segment"):
        segment = getattr(line, name, None)
        if segment is not None:
            return name, segment
    return None, None


def _diagnoses(claim_loop) -> List[str]:
    codes: List[str] = []
    for hi in getattr(claim_loop, "hi_segment", None) or []:
        for n in range(1, 13):
            value = getattr(hi, f"health_care_code_{n}", None)
            if value and len(value) > 1 and value[1]:
                codes.append(value[1])
    return codes


def _line_fields(line) -> Dict[str, Any]:
    kind, segment = _service(line)
    if kind == "sv1_segment":
        procedure, units, revenue = (
            segment.product_service_id_qualifier,
            segment.service_unit_count,
            None,
        )
    elif kind == "sv2_segment":
        procedure, units, revenue = (
            segment.composite_medical_procedure_identifier,
            segment.service_unit_count,
            segment.service_line_revenue_code,
        )
    elif kind == "sv3_segment":
        procedure, units, revenue = (
            segment.composite_medical_procedure_identifier,
            segment.procedure_count,
            None,
        )
    else:
        return {}
    too = (getattr(line, "too_segment", None) or [None])[0]
    surfaces = None
    if too is not None and too.tooth_surface:
        surfaces = ":".join(getattr(s, "value", s) for s in too.tooth_surface)
    return {
        **_procedure(procedure),
        "revenue_code": revenue,
        "units": units,
        "line_charge": segment.line_item_charge_amount,
        "line_service_date": _date(line.dtp_segment, ("472",), "date_time_period"),
        "tooth_number": too.tooth_number if too else None,
        "tooth_surfaces": surfaces,
    }


def claim_lines(transaction) -> Iterator[Dict[str, Any]]:
    """
    One row per service line of an 837 (P, I or D), in file order, from both
    the subscriber and the dependent branch of the hierarchy.
    """
    header = transaction.header
    st = header.st_segment
    context = {
        "transaction_set": "837",
        "transaction_control_number": st.transaction_set_control_number,
        "implementation": getattr(st, "implementation_convention_reference", None),
    }
    for claim in transaction.claims():
        clm = claim.claim.clm_segment
        location = _composite(clm.health_care_service_location_information)
        diagnoses = _diagnoses(claim.claim)
        subscriber_last, subscriber_first = claim.subscriber_name
        patient_last, patient_first = claim.patient_name
        row = dict(
            context,
            billing_provider_name=claim.billing_provider_name,
            billing_provider_npi=claim.billing_provider_npi,
            payer_name=claim.payer_name,
            subscriber_last_name=subscriber_last,
            subscriber_first_name=subscriber_first,
            member_id=claim.member_id,
            patient_last_name=patient_last,
            patient_first_name=patient_first,
            is_dependent=claim.is_dependent,
            relationship_code=claim.relationship,
            patient_control_number=claim.patient_control_number,
            claim_charge=claim.charge,
            facility_code=location[0] if location else None,
            claim_frequency_code=location[2] if len(location) > 2 else None,
            principal_diagnosis=diagnoses[0] if diagnoses else None,
            diagnosis_codes=";".join(diagnoses) or None,
            claim_service_date=_date(
                claim.claim.dtp_segment, ("472", "431", "434"), "date_time_period"
            ),
        )
        for number, line in enumerate(claim.service_lines, start=1):
            full = dict(row, line_number=number, **_line_fields(line))
            yield {column: full.get(column) for column in CLAIM_COLUMNS}


@dataclass
class RowError:
    """
    A claim or transaction left out of the rows in lenient mode, and why.

    ``transaction`` is the set's position in the file (from 1) and
    ``control_number`` its ST02. ``claim`` is the claim's own number (CLP01
    in an 835) so you can find it; it comes from the file, so treat it as you
    would the rows. ``location`` is where the problem is in the model and
    ``message`` the rule broken; neither quotes the file.
    """

    transaction: int
    control_number: Optional[str]
    claim: Optional[str]
    location: str
    message: str


def _problems(error: Exception):
    from .validation import problems

    return problems(error)


def _claim_number(claim: Dict[str, Any]) -> Optional[str]:
    clp = claim.get("clp_segment")
    number = clp.get("patient_control_number") if isinstance(clp, dict) else None
    return number[:38] if isinstance(number, str) and number else None


def _records(node: Any) -> int:
    """The segment records read into a part of a transaction."""
    if isinstance(node, dict):
        own = 1 if "segment_name" in node else 0
        return own + sum(_records(v) for v in node.values())
    if isinstance(node, list):
        return sum(_records(v) for v in node)
    return 0


def _holds_all(model: Any, raw: Any) -> bool:
    """True when a recovered part holds every segment read for it."""
    from .support import count_segments

    return count_segments(model.model_dump()) == _records(raw)


SEGMENT_COUNT = "SE segment count"
OUTSIDE = "left out because the part of the transaction outside the claims is invalid"
LOST = "segments could not be placed in the loops, so this part would lose data"


def _recover_835(failure: TransactionFailure) -> Tuple[Any, List[RowError]]:
    """
    The valid claims of an 835 that failed validation, as a transaction model,
    and an error for each claim (and each transaction-level rule) left out.
    Returns None for the model when the parts outside the claims are invalid.
    """
    data, model_class = failure.data, failure.model_class
    loops = importlib.import_module(model_class.__module__.rsplit(".", 1)[0] + ".loops")
    errors: List[RowError] = []

    def record(location: str, message: str, claim: Optional[str] = None) -> None:
        errors.append(
            RowError(failure.index, failure.control_number, claim, location, message)
        )

    claim_level = re.compile(r"^loop_2000\.\d+\.loop_2100\.\d+")
    for problem in _problems(failure.error):
        # the model counts only the segments it kept; recounted below
        if not claim_level.match(problem.location) and not (
            problem.message.startswith(SEGMENT_COUNT)
        ):
            record(problem.location, problem.message)

    # checks on the whole set don't run when a part of it fails validation
    read = failure.segments_read
    if read is None:
        read = _records(data)
    if isinstance(failure.error, ValidationError):
        try:
            footer = loops.Footer.model_validate(data.get("footer") or {})
        except ValidationError:
            pass  # reported above
        else:
            stated = footer.se_segment.transaction_segment_count
            if stated != read:
                record("", f"{SEGMENT_COUNT} {stated} != actual count {read}")
    if read != _records(data):
        # a later block replaced an earlier one: data is not what was read
        record("", LOST)
        for i, lx in enumerate(data.get("loop_2000") or []):
            for j, claim in enumerate(lx.get("loop_2100") or []):
                record(f"loop_2000.{i}.loop_2100.{j}", LOST, _claim_number(claim))
        return None, errors

    def claim_problems(claim: Dict[str, Any]) -> List[Tuple[str, str]]:
        """The claim's own problems, as (location in the claim, message)."""
        try:
            recovered = loops.Loop2100.model_validate(claim)
        except ValidationError as error:
            return [(p.location, p.message) for p in _problems(error)]
        return [] if _holds_all(recovered, claim) else [("", LOST)]

    def leave_out(i: int, lx: Dict[str, Any], reasons: List[str]) -> None:
        """Names every claim of an LX that is left out, with its own problems."""
        for j, claim in enumerate(lx.get("loop_2100") or []):
            where = f"loop_2000.{i}.loop_2100.{j}"
            for reason in reasons:
                record(where, reason, _claim_number(claim))
            for location, message in claim_problems(claim):
                if not location and message in reasons:
                    continue
                record(
                    f"{where}.{location}" if location else where,
                    message,
                    _claim_number(claim),
                )

    def leave_all_out() -> None:
        for i, lx in enumerate(data.get("loop_2000") or []):
            leave_out(i, lx, [OUTSIDE])

    parts: Dict[str, Any] = {}
    for name, cls in (
        ("header", loops.Header),
        ("loop_1000a", loops.Loop1000A),
        ("loop_1000b", loops.Loop1000B),
        ("footer", loops.Footer),
    ):
        try:
            parts[name] = cls.model_validate(data.get(name) or {})
        except ValidationError:
            # already reported above; without it no claim row can be built
            leave_all_out()
            return None, errors
        if not _holds_all(parts[name], data.get(name) or {}):
            # a segment with no place outside the claims: nothing is recovered
            record(name, LOST)
            leave_all_out()
            return None, errors

    kept = []
    for i, lx in enumerate(data.get("loop_2000") or []):
        # the LX's own segments first: without them none of its claims is whole
        own = dict(lx, loop_2100=[])
        try:
            broken = not _holds_all(loops.Loop2000.model_validate(own), own)
            reasons = [LOST] if broken else []
        except ValidationError as error:
            reasons = [p.message for p in _problems(error)]
        if reasons:
            leave_out(i, lx, reasons[:1])
            if not lx.get("loop_2100") and reasons == [LOST]:
                record(f"loop_2000.{i}", LOST)
            continue
        good = []
        for j, claim in enumerate(lx.get("loop_2100") or []):
            try:
                recovered = loops.Loop2100.model_validate(claim)
            except ValidationError as error:
                for problem in _problems(error):
                    where = f"loop_2000.{i}.loop_2100.{j}"
                    if problem.location:
                        where += "." + problem.location
                    record(where, problem.message, _claim_number(claim))
                continue
            if not _holds_all(recovered, claim):
                record(f"loop_2000.{i}.loop_2100.{j}", LOST, _claim_number(claim))
                continue
            good.append(recovered)
        try:
            kept.append(loops.Loop2000.model_validate(dict(lx, loop_2100=good)))
        except ValidationError as error:
            for problem in _problems(error):
                record(f"loop_2000.{i}.{problem.location}", problem.message)

    model = model_class.model_construct(loop_2000=kept, **parts)
    # LX numbers are compared across every LX read, kept or not
    lines = []
    for lx in data.get("loop_2000") or []:
        try:
            segment = loops.LxSegment.model_validate(lx.get("lx_segment"))
        except ValidationError:
            continue  # reported with its claims
        lines.append(loops.Loop2000.model_construct(lx_segment=segment))

    # the payment total can't balance once a claim is left out; say so once
    for location, check in (
        ("loop_2000", model_class.model_construct(loop_2000=lines).validate_lx_header),
        ("header.bpr_segment", model.validate_payment_total),
    ):
        try:
            check()
        except ValueError as error:
            message = str(error)
            if not any(e.message == message for e in errors):
                record(location, message)
    return model, errors


def _lenient_transactions(source, allow_paths: bool, errors: List[RowError]):
    """Transactions read leniently, recovering an 835's valid claims."""
    with X12ModelReader(source, allow_paths=allow_paths) as reader:
        for item in reader.lenient_models():
            if not isinstance(item, TransactionFailure):
                yield item
                continue
            code = (
                (item.data or {}).get("header", {}).get("st_segment", {})
                if isinstance((item.data or {}).get("header"), dict)
                else {}
            ).get("transaction_set_identifier_code")
            if item.data is not None and code == "835":
                model, found = _recover_835(item)
                errors.extend(found)
                if model is not None:
                    yield model
                continue
            for problem in _problems(item.error):
                errors.append(
                    RowError(
                        item.index,
                        item.control_number,
                        None,
                        problem.location,
                        problem.message,
                    )
                )


def _transactions(source, allow_paths: bool = True) -> Iterator[Any]:
    """A model, an iterable of models, X12 text, or a path to an X12 file."""
    if isinstance(source, str):
        with X12ModelReader(source, allow_paths=allow_paths) as reader:
            yield from reader.models()
    elif hasattr(source, "header"):
        yield source
    else:
        yield from source


def iter_lines(
    source,
    *,
    allow_paths: bool = True,
    strict: bool = True,
    errors: Optional[List[RowError]] = None,
) -> Iterator[Dict[str, Any]]:
    """
    Rows for every 835 and 837 transaction in ``source``, one per service line.

    Other transaction sets in the same interchange are skipped. Rows from an
    835 have :data:`REMITTANCE_COLUMNS`; rows from an 837 have
    :data:`CLAIM_COLUMNS`. A file normally holds one kind; to split a mixed
    one, filter on ``transaction_set``.

    :param allow_paths: Treat a string naming an X12 file as that file. Pass
        ``False`` for input from someone else, so it is only read as X12 text.
    :param strict: With the default ``True``, any problem in the file raises.
        With ``False``, a transaction that fails is left out and reading
        carries on, and in an 835 only the claims that fail are left out: the
        rows hold every valid claim. Envelope problems still raise.
    :param errors: In lenient mode, a list that receives a :class:`RowError`
        for each claim or transaction left out. Required with ``strict=False``,
        so nothing is dropped unseen.
    """
    if not strict and errors is None:
        raise ValueError("strict=False needs errors=[] to receive what was left out")
    if not strict and isinstance(source, str):
        transactions = _lenient_transactions(source, allow_paths, errors)
    else:
        transactions = _transactions(source, allow_paths)
    for transaction in transactions:
        code = transaction.header.st_segment.transaction_set_identifier_code
        if code in ("835", "837") and not hasattr(transaction, "claims"):
            raise ValueError(
                f"tables read 5010 transactions; this {code} "
                f"({type(transaction).__module__.split('.')[-2]}) is not supported"
            )
        if code == "835":
            yield from remittance_lines(transaction)
        elif code == "837":
            yield from claim_lines(transaction)


def read_lines(
    source,
    *,
    allow_paths: bool = True,
    strict: bool = True,
    errors: Optional[List[RowError]] = None,
) -> List[Dict[str, Any]]:
    """:func:`iter_lines` as a list."""
    return list(
        iter_lines(source, allow_paths=allow_paths, strict=strict, errors=errors)
    )


def _columns_for(rows: Sequence[Dict[str, Any]]) -> Sequence[str]:
    kinds = {row["transaction_set"] for row in rows}
    if kinds == {"835"}:
        return REMITTANCE_COLUMNS
    if kinds == {"837"}:
        return CLAIM_COLUMNS
    if not kinds:
        return REMITTANCE_COLUMNS
    raise ValueError(
        "the source mixes 835 and 837 transactions; their columns differ, so "
        "read each kind separately (filter rows on transaction_set)"
    )


def to_dataframe(
    source,
    *,
    allow_paths: bool = True,
    strict: bool = True,
    errors: Optional[List[RowError]] = None,
):
    """
    The service-line rows of ``source`` as a pandas ``DataFrame``.

    Requires the optional pandas dependency: ``pip install 'x12sdk[pandas]'``.
    """
    try:
        import pandas as pd
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise ImportError(
            "to_dataframe requires pandas. Install it with: "
            "pip install 'x12sdk[pandas]'"
        ) from exc
    rows = read_lines(source, allow_paths=allow_paths, strict=strict, errors=errors)
    return pd.DataFrame.from_records(rows, columns=list(_columns_for(rows)))


def write_csv(
    source,
    out: TextIO,
    escape_formulas: bool = True,
    *,
    allow_paths: bool = True,
    strict: bool = True,
    errors: Optional[List[RowError]] = None,
) -> int:
    """
    Writes the service-line rows of ``source`` as CSV to ``out``.

    :param escape_formulas: Prefix text that a spreadsheet would run as a
        formula with an apostrophe (see :func:`spreadsheet_safe`). Leave it on
        for any file you did not create yourself; turn it off only when the
        CSV goes to a program, not a spreadsheet.
    :param allow_paths: Treat a string naming an X12 file as that file. Pass
        ``False`` for input from someone else, so it is only read as X12 text.
    :param strict: ``False`` writes the rows of every valid claim and puts
        what was left out in ``errors``; see :func:`iter_lines`.
    :return: The number of rows written, not counting the header.
    """
    rows = read_lines(source, allow_paths=allow_paths, strict=strict, errors=errors)
    writer = csv.DictWriter(
        out, fieldnames=list(_columns_for(rows)), lineterminator="\n"
    )
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {
                k: "" if v is None else (spreadsheet_safe(v) if escape_formulas else v)
                for k, v in row.items()
            }
        )
    return len(rows)


def main(argv: Optional[List[str]] = None) -> int:
    """The ``x12sdk-table`` entry point."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="x12sdk-table",
        description=(
            "Writes an 835 or 837 as CSV, one row per service line. "
            "Reads the file locally; nothing is uploaded."
        ),
    )
    parser.add_argument(
        "file", help="path to an X12 835 or 837 file, or - to read standard input"
    )
    parser.add_argument(
        "-o", "--out", metavar="FILE", help="write here instead of standard output"
    )
    parser.add_argument(
        "--lenient",
        action="store_true",
        help=(
            "write the rows of every valid claim and list the claims left out "
            "on standard error, instead of stopping at the first problem "
            "(exit status 1 when anything was left out)"
        ),
    )
    args = parser.parse_args(argv)

    buffer = io.StringIO()
    errors: List[RowError] = []
    from_stdin = args.file == "-"
    source = "standard input" if from_stdin else "the file"
    try:
        count = write_csv(
            _read_x12_from_stdin() if from_stdin else args.file,
            buffer,
            allow_paths=not from_stdin,
            strict=not args.lenient,
            errors=errors,
        )
    except (ValueError, KeyError, X12ParseException) as error:
        print(f"x12sdk-table: {source} could not be read:", file=sys.stderr)
        refused = None if from_stdin else _describe_refused_path(args.file, error)
        if refused:
            print(f"  {refused}", file=sys.stderr)
        else:
            for problem in _problems(error):
                where = f"{problem.location}: " if problem.location else ""
                print(f"  {where}{problem.message}", file=sys.stderr)
        if not args.lenient:
            print("  (--lenient writes the valid claims anyway)", file=sys.stderr)
        return 2
    except OSError as error:
        # the file could be opened to look at its start and then not again, or
        # not read to its end. The exit status stays 1, as the traceback gave
        # it: exit statuses are covered by 3.x.
        print(f"x12sdk-table: {source} could not be read:", file=sys.stderr)
        print(f"  {error}", file=sys.stderr)
        return 1
    if args.out:
        encoding = locale.getpreferredencoding(False)
        refused = _cannot_encode(buffer.getvalue(), encoding)
        if not refused:
            try:
                with open(args.out, "w", newline="", encoding=encoding) as handle:
                    handle.write(buffer.getvalue())
            except OSError as error:
                refused = str(error)
        if refused:
            # exit status 1, as the traceback gave it
            print(
                "x12sdk-table: the output file could not be written:", file=sys.stderr
            )
            print(f"  {refused}", file=sys.stderr)
            return 1
        print(f"{count} rows written to {args.out}", file=sys.stderr)
    else:
        refused = _write_to_stdout(buffer.getvalue())
        if refused:
            print("x12sdk-table: cannot write to standard output:", file=sys.stderr)
            print(f"  {refused}", file=sys.stderr)
            return 1
    if errors:
        print(f"x12sdk-table: {len(errors)} problem(s); left out:", file=sys.stderr)
        for error in errors:
            claim = f", claim {error.claim}" if error.claim else ""
            control = f" ({error.control_number})" if error.control_number else ""
            print(
                f"  transaction {error.transaction}{control}{claim}: "
                f"{error.location}: {error.message}",
                file=sys.stderr,
            )
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
