import pytest

from aria.spoken import parse_last4, parse_order_id


@pytest.mark.parametrize("said", [
    "ORD-103", "ord 103", "103", "order number 103", "one zero three", "one oh three",
    "one hundred and three", "ek sau teen", "ek zero teen", "एक सौ तीन", "एक शून्य तीन", "१०३",
])
def test_ways_to_say_order_103(said):
    assert parse_order_id(said) == "ORD-103"


@pytest.mark.parametrize("said", ["", "my order", "1003", "blue 103", "103 and 1177"])
def test_unclear_order_ids_are_not_guessed(said):
    assert parse_order_id(said) is None


@pytest.mark.parametrize("said, digits", [
    ("4321", "4321"), ("4-3-2-1", "4321"), ("four three two one", "4321"),
    ("forty three twenty one", "4321"), ("char teen do ek", "4321"), ("चार तीन दो एक", "4321"),
    ("double one double seven", "1177"), ("eleven seventy seven", "1177"),
    ("432", None), ("43210", None),
])
def test_phone_digits(said, digits):
    assert parse_last4(said) == digits
