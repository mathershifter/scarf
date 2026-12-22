import pytest

from scarf.utils import forn, iorn, numerize, snake_case, split_keyval


@pytest.mark.parametrize(
    ("line", "separator", "expected"),
    [
        ("  Name : Value: more  ", ":", ("Name", "Value: more")),
        ("port=Ethernet1", "=", ("port", "Ethernet1")),
        ("bare key", ":", ("bare key", None)),
    ],
)
def test_split_keyval(line, separator, expected):
    assert split_keyval(line, separator) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("  FOO  ", "foo"),
        ("FooBar", "foo_bar"),
        ("show Version", "show_version"),
        ("already_snake", "already_snake"),
        ("", ""),
    ],
)
def test_snake_case(value, expected):
    assert snake_case(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("", None),
        ("No numbers", None),
        ("EOS 4.31.2M", "4.31"),
        ("load=2.5e+3", "2.5e+3"),
    ],
)
def test_numerize(value, expected):
    assert numerize(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [("release 42", 42), ("no value", None), (None, None)],
)
def test_iorn(value, expected):
    assert iorn(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [("release 4.2", 4.2), ("load=2.5e+3", 2500.0), ("no value", None)],
)
def test_forn(value, expected):
    assert forn(value) == expected
