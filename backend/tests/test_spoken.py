import pytest

from aria.spoken import find_order_details, parse_last4, parse_order_id, write_numbers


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


@pytest.mark.parametrize("lines, found", [
    (["Where Is ORDER 101 Digits4321?"], ("ORD-101", "4321")),
    (["Order number is 103", "Digits are 1177"], ("ORD-103", "1177")),
    (["order 101 digits 4321", "Sorry, order 103 digits 1177"], ("ORD-103", "1177")),
    (["मेरा ऑर्डर 101, आखिरी चार अंक 4321"], ("ORD-101", "4321")),
    (["Order 101 digits 4321", "Thanks"], None),   # nothing new was said
    (["Can I pay cash for a 3000 rupee order?"], None),
    (["My phone is 9876544321, order 101"], None),  # a whole number, not the last four
    ([], None),
])
def test_details_the_customer_already_gave(lines, found):
    assert find_order_details(lines) == found


@pytest.mark.parametrize("line, written", [
    ("Cancel order one zero three, digits one one seven seven.", "Cancel order 103 digits 1177"),
    ("order एक सौ चार return करना है. Last four digits पांच छह शून्य दो.", "order 104 return करना है. Last 4 digits 5602"),
    ("order एक सौ तीन cancel करना है, digits एक एक साथ साथ.", "order 103 cancel करना है, digits 1177"),
    ("order 103 1177", "order 103 1177"),  # two finished numbers stay apart
    ("Where is my parcel?", "Where is my parcel?"),
])
def test_numbers_said_as_words(line, written):
    assert write_numbers(line) == written


def test_order_details_said_as_words():
    assert find_order_details(["मेरा order एक सौ एक कहां है? Last four digits four three two one."]) == ("ORD-101", "4321")
