"""Changes only what is spoken. The transcript keeps the original text.

On screen a customer should see BD-982377, but the voice should say it one digit
at a time.
"""

import re
from collections.abc import AsyncIterable

CODE = re.compile(r"\b([A-Z]{2,3})-?(\d{3,})\b")
DIGITS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")


def spell_out_codes(text: str) -> str:
    """'ORD-104' becomes 'O R D one zero four'."""
    return CODE.sub(lambda m: " ".join([*m[1], *(DIGITS[int(d)] for d in m[2])]), text)


async def speakable(chunks: AsyncIterable[str]) -> AsyncIterable[str]:
    """The model's text arrives in pieces, and one piece may end in the middle of a code.
    So hold back the last unfinished word until the next piece arrives."""
    held = ""
    async for chunk in chunks:
        held += chunk
        cut = max(held.rfind(" "), held.rfind("\n")) + 1
        if cut:
            yield spell_out_codes(held[:cut])
            held = held[cut:]
    if held:
        yield spell_out_codes(held)
