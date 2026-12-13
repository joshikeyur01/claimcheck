import pytest

from claimcheck.compare import (
    ERROR,
    OK,
    WARN,
    compare_number,
    compare_value,
    last_digit_unit,
    numbers_in,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("RMSE 17.37 on FD001", ["17.37", "001"]),
        ("1,234,567 records", ["1,234,567"]),
        ("lr=3e-4 and 2.5E3", ["3e-4", "2.5E3"]),
        ("residual \u22120.42 rad", ["\u22120.42"]),
        ("list 3,4 is not a thousands group", ["3", "4"]),
    ],
)
def test_numbers_in(text: str, expected: list[str]) -> None:
    assert numbers_in(text) == expected


@pytest.mark.parametrize(
    ("literal", "unit"),
    [("17.37", 0.01), ("1,200", 1.0), ("3e-4", 1e-4), ("2.5e3", 100.0), ("-0.5", 0.1)],
)
def test_last_digit_unit(literal: str, unit: float) -> None:
    assert last_digit_unit(literal) == pytest.approx(unit)


def test_printed_precision_is_the_contract() -> None:
    assert compare_number(17.3712, "17.37") == OK
    assert compare_number(17.3712, "17.4") == OK
    assert compare_number(17.3712, "17") == OK
    assert compare_number(17.3712, "17.36") == WARN  # one unit in the last digit
    assert compare_number(17.3712, "17.35") == ERROR


def test_counts_must_match_exactly() -> None:
    assert compare_number(100, "100") == OK
    assert compare_number(100, "101") == ERROR
    assert compare_number(8070, "8,070") == OK


def test_integer_value_printed_with_decimals_uses_precision() -> None:
    assert compare_number(100, "100.0") == OK
    assert compare_number(100, "100.1") == WARN


def test_explicit_tolerance_replaces_precision() -> None:
    assert compare_number(17.3712, "17.3", tolerance=0.1) == OK
    assert compare_number(17.3712, "17.2", tolerance=0.1) == ERROR


def test_typographic_minus() -> None:
    assert compare_number(-0.42, "\u22120.42") == OK


def test_nan_is_never_ok() -> None:
    assert compare_number(float("nan"), "0") == ERROR


def test_strings_compare_case_insensitively() -> None:
    assert compare_value("GRU", "gru")[0] == OK
    assert compare_value("GRU", "LSTM")[0] == ERROR


def test_no_number_in_cell_is_drift() -> None:
    assert compare_value(1.0, "n/a") == (ERROR, "n/a")
