"""Figure check: every number the AI writes must be one of the digest's own figures."""
import re

# --- figure check: every number the AI writes must be one of the report's own figures -------------
_MONTHS = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
_DATE = re.compile(r"\b\d{1,2}\s+%s\b|\b%s\s+\d{1,2}\b|\b20\d\d\b" % (_MONTHS, _MONTHS), re.I)
_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*([kKmM%])?(?!\w)")


_UNITS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
          "sixteen seventeen eighteen nineteen").split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_WORDS = re.compile(r"\b(?:(%s)(?:[-\u2010\u2011 ](%s))?|(%s))\b"
                    % ("|".join(_TENS), "|".join(_UNITS[1:10]), "|".join(_UNITS)), re.I)


def _words_to_digits(text):
    def repl(m):
        if m.group(3):
            return str(_UNITS.index(m.group(3).lower()))
        return str(20 + 10 * _TENS.index(m.group(1).lower()) + (_UNITS.index(m.group(2).lower()) if m.group(2) else 0))
    return _WORDS.sub(repl, text)


def numbers_in(text):
    """Figures in a text as floats: k/M expanded, dates and years ignored, 'twenty-nine' read as 29."""
    out = []
    for whole, dec, unit in _NUM.findall(_DATE.sub(" ", _words_to_digits(text or ""))):
        v = float(whole.replace(",", "") + (dec or ""))
        out.append(v * {"k": 1e3, "K": 1e3, "m": 1e6, "M": 1e6}.get(unit, 1))
    return out


def supported(sentence, allowed):
    """True when every figure in the sentence matches a report figure (rounding allowed: 0.5% or 0.5)."""
    return all(any(abs(v - a) <= max(0.005 * abs(a), 0.5) for a in allowed) for v in numbers_in(sentence))
