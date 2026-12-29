import asyncio

import pytest

from aria.speech import speakable, spell_out_codes


@pytest.mark.parametrize("text, spoken", [
    ("Order ORD-104 is here.", "Order O R D one zero four is here."),
    ("आपका order ORD-105, BD-982377", "आपका order O R D one zero five, B D nine eight two three seven seven"),
    ("It costs 1250 rupees, within 7 days.", "It costs 1250 rupees, within 7 days."),
])
def test_codes_are_spoken_digit_by_digit(text, spoken):
    assert spell_out_codes(text) == spoken


def test_code_split_across_pieces():
    async def pieces():
        for piece in ("Your order OR", "D-1", "04", " is on its way", "."):
            yield piece

    async def collect():
        return "".join([part async for part in speakable(pieces())])

    assert asyncio.run(collect()) == "Your order O R D one zero four is on its way."
