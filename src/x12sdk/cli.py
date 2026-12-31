"""
cli.py

The x12sdk command line interface.

Usage:
    pipenv run cli --help

"""

import argparse
import json
import sys
from typing import List

from .encoding import X12JsonEncoder
from .io import X12ModelReader, X12SegmentReader
from .parsing import X12ParseException
from .support import _describe_refused_path, is_x12_data
from .validation import problems

CLI_DESCRIPTION = """
The x12sdk CLI parses and validates X12 messages.
Messages are returned in JSON format in either a segment or transactional format.
"""


def _create_arg_parser():
    """
    Creates the Argument Parser for the CLI utility.
    :return: ArgumentParser
    """

    parser = argparse.ArgumentParser(
        prog="x12sdk",
        description=CLI_DESCRIPTION,
        formatter_class=argparse.RawTextHelpFormatter,
    )

    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "-s", "--segment", help="Returns X12 segments", action="store_true"
    )
    mode_group.add_argument(
        "-m", "--model", help="Returns X12 models", action="store_true"
    )

    parser.add_argument(
        "-x",
        "--exclude",
        help="Exclude fields set to None in model output",
        action="store_true",
    )
    parser.add_argument(
        "-p", "--pretty", help="Pretty print output", action="store_true"
    )
    parser.add_argument(
        "-d",
        "--delimiters",
        help="Include X12 delimiters in output. Only valid when -m (model mode) is used",
        action="store_true",
    )

    parser.add_argument(
        "file", help="The path to a ASC X12 file, or - to read standard input"
    )

    return parser


def _parse_segments(x12_input: str, allow_paths: bool = True) -> List:
    """
    Parses X12 segments from an input file.

    :param x12_input: The path to the X12 file, or X12 text.
    :param allow_paths: False when the input is text, never a path.
    :return: List of X12 segments
    """

    with X12SegmentReader(x12_input, allow_paths=allow_paths) as r:
        segments = []

        for segment_name, segment in r.segments():
            segment_data = {
                f"{segment_name}{str(i).zfill(2)}": v for i, v in enumerate(segment)
            }
            segments.append(segment_data)
        return segments


def _parse_models(
    x12_input: str,
    exclude_none: bool = False,
    output_delimiters: bool = False,
    allow_paths: bool = True,
) -> List:
    """
    Parses a X12 segment model from a X12 input file.

    :param x12_input: The path to the X12 file, or X12 text.
    :param exclude_none: Excludes fields set to None from the model output.
    :param output_delimiters: When True delimiter metadata is included with each segment.
    :param allow_paths: False when the input is text, never a path.
    :return: List of X12 models
    """

    with X12ModelReader(
        x12_input, output_delimiters=output_delimiters, allow_paths=allow_paths
    ) as r:
        # if field is not set it will be omitted
        # fields explicitly set to None will be included if exclude_none is True
        export_params = {
            "exclude_unset": True,
            "exclude_none": exclude_none,
        }

        models = []

        for m in r.models():
            model_data = m.model_dump(**export_params)
            models.append(model_data)
        return models


def _read_stdin() -> str:
    """The text on standard input, decoded as strictly as a file is."""
    if sys.stdin is None:  # closed by the caller
        raise OSError("standard input is closed")
    try:
        text = sys.stdin.read()
        # Python may let bytes it cannot decode through as lone surrogates
        text.encode("utf-8")
    except UnicodeError:
        raise ValueError("standard input cannot be read as text") from None
    return text


def main() -> int:
    """
    CLI module entrypoint
    """
    parser = _create_arg_parser()
    args = parser.parse_args()

    if args.segment and args.delimiters:
        parser.error("-s (segment mode) does not support -d (output delimiters)")

    from_stdin = args.file == "-"
    try:
        x12_input = args.file
        if from_stdin:
            x12_input = _read_stdin()
            if not is_x12_data(x12_input):
                raise ValueError(
                    "standard input is not X12: X12 begins with an ISA segment"
                )
        if args.segment:
            x12_data = _parse_segments(x12_input, allow_paths=not from_stdin)
        else:
            x12_data = _parse_models(
                x12_input,
                args.exclude,
                args.delimiters,
                allow_paths=not from_stdin,
            )
    except (ValueError, KeyError, OSError, X12ParseException) as error:
        source = "standard input" if from_stdin else "the file"
        print(f"x12sdk: {source} could not be read:", file=sys.stderr)
        refused = None if from_stdin else _describe_refused_path(args.file, error)
        if refused:
            print(f"  {refused}", file=sys.stderr)
            return 1
        for problem in problems(error):
            where = f"{problem.location}: " if problem.location else ""
            print(f"  {where}{problem.message}", file=sys.stderr)
        return 1

    json_opts = {"cls": X12JsonEncoder}

    if args.pretty:
        json_opts["indent"] = 4

    x12_json = json.dumps(x12_data, **json_opts)
    print(x12_json)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
