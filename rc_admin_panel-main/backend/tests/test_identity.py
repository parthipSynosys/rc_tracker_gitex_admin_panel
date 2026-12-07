import pytest

from app.identity import InvalidName, InvalidPhone, clean_name, display_name, mask_phone, normalize_phone


@pytest.mark.parametrize("raw", ["050 123 4567", "+971501234567", "971501234567", "00971501234567",
                                 "+971 50 123 4567", "0501234567", "(050) 123-4567"])
def test_uae_forms_are_the_same_player(raw):
    assert normalize_phone(raw, "AE") == "+971501234567"


@pytest.mark.parametrize("raw", ["", "123", "abc", "+97", "0501234567890123"])
def test_invalid_phones(raw):
    with pytest.raises(InvalidPhone):
        normalize_phone(raw, "AE")


@pytest.mark.parametrize("raw,expected", [("1234", "1234"), ("050 123", "050123"), ("+971 12", "+97112"),
                                          ("050-123-4567x", "+971501234567")])
def test_no_strict_validation(raw, expected):
    assert normalize_phone(raw, "AE") == expected


def test_foreign_number_with_plus_is_kept():
    assert normalize_phone("+44 7911 123456", "AE") == "+447911123456"


def test_mask_phone():
    assert mask_phone("+971501234567") == "+971 •• ••• 4567"
    assert "791" not in mask_phone("+447911123456")


def test_names():
    assert clean_name("  aisha   khan ") == "aisha khan"
    assert clean_name("عائشة خان") == "عائشة خان"
    assert clean_name("O'Neil-Smith") == "O'Neil-Smith"
    assert clean_name("A") == "A"
    assert clean_name("Bob123") == "Bob123"
    for bad in ["", "x" * 41, "   "]:
        with pytest.raises(InvalidName):
            clean_name(bad)


def test_display_name():
    assert display_name("aisha khan") == "Aisha K."
    assert display_name("Aisha") == "Aisha"
    assert display_name("Mohammed bin Rashid") == "Mohammed R."
