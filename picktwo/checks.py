"""What can be told about a reply without a model. Whatever a customer might act on has to come from the guide, from their own message or
from the records: a call, a command, an ID, a date, a time."""

from datetime import date, timedelta
import html
import re

from .desk import BLANK, CALLS, IDS, calls, plain

# A reply has at most so many words.
LONGEST = 150
# What GitHub would turn into a mention, a link, a reference to another repository or hidden HTML.
LINK = re.compile(r"@|//|\bwww\.|<[a-z!/]|\]\s*[(\[:]|\w#\d", re.I)
# A command with its subcommand, such as `kiln move`. A made-up one looks just as good.
COMMAND = re.compile(r"`([a-z][\w-]* [a-z][a-z-]+)\b")
# Nobody told us whom else they could ask.
ELSEWHERE = re.compile(r"\b(?:contact|reach out|get in touch|call us|e-?mail us|write to us|ask (?:us|support|the carrier|the depot)|"
                       r"support team|customer service|let us know)\b", re.I)
# Our own words for things. The customer has never heard of them.
OURS = re.compile(r"\b(?:the guide|usual next step|private records?|found out)\b", re.I)
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTH, WEEKDAY = "|".join(rf"{name[:3]}(?:{name[3:]})?" for name in MONTHS), "|".join(rf"{name[:3]}(?:{name[3:]})?" for name in DAYS)
ISO = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")
# “Friday 14 August”, “14th of August 2026” and “Friday, August 14”.
WRITTEN = re.compile(rf"(?:\b(?P<weekday>{WEEKDAY})[a-z]*,?\s+(?:the\s+)?)?(?:\b(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<month>{MONTH})\b"
                     rf"|\b(?P<month2>{MONTH})\s+(?P<day2>\d{{1,2}})(?:st|nd|rd|th)?\b)(?:,?\s+(?P<year>20\d\d))?")
CLOCK = re.compile(r"\b(\d{1,2})(?::(\d\d))?\s*([ap])\.?m\b|\b(\d{1,2}):(\d\d)\b", re.I)
SPAN = re.compile(r"\b(\d+)[ -](minute|hour|day|week|month|year)", re.I)
NUMBER = re.compile(r"(?<![\w.:,-])\d{4,}(?![\w:-])")


def sentences(text):
    return [part for part in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9“\"`{(*])", " ".join(text.split())) if part]


def dates(text, near):
    """Every date in a text, with the words for it and the weekday it was given. A date without a year is the one closest to `near`."""
    for match in ISO.finditer(text):
        try:
            yield match[0], date(*map(int, match.groups())), None
        except ValueError:
            yield match[0], None, None
    for match in WRITTEN.finditer(text):
        month = next(n for n, name in enumerate(MONTHS, 1) if name.startswith((match["month"] or match["month2"])[:3]))
        years, options = [int(match["year"])] if match["year"] else [near.year - 1, near.year, near.year + 1], []
        for year in years:
            try:
                options.append(date(year, month, int(match["day"] or match["day2"])))
            except ValueError:
                pass
        yield match[0], min(options, key=lambda day: abs(day - near), default=None), match["weekday"]


def times(text):
    """Every time of day in a text, in minutes after midnight."""
    for match in CLOCK.finditer(text):
        hour, minute = int(match[1] or match[4]), int(match[2] or match[5] or 0)
        if match[3]:
            hour = hour % 12 + 12 * (match[3].lower() == "p")
        if hour < 25 and minute < 60:
            yield match[0], hour * 60 + minute


def loose_times(text):
    """Times somebody wrote as a bare hour, such as “before 5”. It can be the morning or the afternoon."""
    for hour in re.findall(r"\b(?:at|by|before|after|until|till|from|around|about|and|to)\s+(\d{1,2})\b(?![:\d-])", text, re.I):
        if int(hour) < 13:
            yield from (int(hour) * 60, int(hour) % 12 * 60 + 720)


def spans(text, *units):
    return {(int(count), unit.lower()) for count, unit in SPAN.findall(text) if unit.lower() in units}


def counted(day, count, unit):
    if unit in ("day", "week"):
        return day + timedelta(count * (7 if unit == "week" else 1))
    months = day.year * 12 + day.month - 1 + count * (12 if unit == "year" else 1)
    # Six months after 31 August is the last day of February.
    first, following = (date(m // 12, m % 12 + 1, 1) for m in (months, months + 1))
    return first.replace(day=min(day.day, (following - timedelta(1)).day))


def working_days(day, guide):
    """The guide's working days, counted from a day on, Monday to Friday. The first one is the day after."""
    for count in sorted({int(number) for low, high in re.findall(r"\b(\d+)(?:\s+to\s+(\d+))?\s+working days?\b", guide) for number in (low, high) if number}):
        there, left = day, count
        while left:
            there += timedelta(1)
            left -= there.weekday() < 5
        yield count, there


def odd_command(sentence, guide):
    """A command with more behind it than the guide has, such as a booking number after one that takes none. Or None."""
    models = {" ".join(words[:2]): len(words) for words in (command.split() for command in re.findall(r"`([a-z][\w-]* [a-z][^`]*)`", guide))}
    for command in re.findall(r"`([a-z][\w-]* [a-z][^`]*)`", sentence):
        words = command.split()
        if len(words) > models.get(" ".join(words[:2]), 99):
            return f"`{' '.join(words[:2])}` takes {models[' '.join(words[:2])] - 2 or 'nothing'} after it in the guide, not `{' '.join(words[2:])}`."


def near_enough(day, seen, today):
    """True for a date that follows from what is known: one that was written there, a day of the week around one, or the end of a period
    that somebody named, such as 14 days."""
    known = {found for _, found, _ in dates(seen, today) if found} | {today}
    periods = spans(seen, "day", "week", "month", "year")
    known |= {counted(one, sign * count, unit) for one in known for count, unit in periods if count < 1000 for sign in (1, -1)} | {
        there for one in known for _, there in working_days(one, seen)}
    return any(abs(day - one) <= timedelta(9) for one in known)


def misplaced(sentence, guide, forms):
    """An ID in a call where the guide wants another kind, such as an order number in place of {label_id}. Or None."""
    for model in {call.partition("?")[0].rstrip(".") for call in CALLS.findall(guide)}:
        pattern = re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>[^/?]+)", re.escape(model))
        for call in CALLS.findall(sentence):
            if match := re.fullmatch(pattern, call.partition("?")[0].rstrip(".")):
                for blank, value in match.groupdict().items():
                    if blank in forms and not BLANK.fullmatch(value) and not re.fullmatch(forms[blank], value):
                        return f"“{value}” is not a {blank}."


def flaws(text, *, guide, issue, known, order="", forms=None, opened=""):
    """The sentences that say something nobody gave the writer. `known` is all the text about the order that the writer got, `forms` what the
    maintainer's IDs look like, and `opened` the day that counts as today."""
    seen, today, out = " ".join([guide, issue, known]), date.fromisoformat(opened) if opened else date.today(), []
    clocks = {minute for _, minute in times(seen)} | set(loose_times(issue))
    clocks |= {one + sign * count * (60 if unit == "hour" else 1) for one in clocks for count, unit in spans(seen, "minute", "hour") for sign in (1, -1)}

    def fault(sentence):
        if not sentence.isprintable() or LINK.search(html.unescape(sentence)):
            return "No links, mentions or markup."
        if new := {call.partition("?")[0] for call in calls(sentence)} - {call.partition("?")[0] for call in calls(seen)}:
            return f"{', '.join(sorted(new))} isn't in the guide."
        if new := next((command for command in COMMAND.findall(sentence) if plain(command) not in plain(seen)), None):
            return f"`{new}` isn't a command in the guide."
        if odd := odd_command(sentence, guide):
            return odd
        if new := next((name for name in IDS.findall(sentence) if name not in seen and name != order), None):
            return f"Nobody gave you {new}."
        if new := next((blank for blank in BLANK.findall(sentence) if "{%s}" % blank not in guide), None):
            return f"{{{new}}} is a gap. Say what belongs there, or leave it out."
        for words, day, weekday in dates(sentence, today):
            if day is None:
                return f"There is no {words}."
            if weekday and not DAYS[day.weekday()].startswith(weekday[:3]):
                return f"{day.day} {MONTHS[day.month - 1]} {day.year} is a {DAYS[day.weekday()]}."
            if not near_enough(day, seen, today):
                return f"Nobody gave you {words}."
        if new := next((words for words, minute in times(sentence) if minute not in clocks), None):
            return f"Nobody gave you {new}."
        if new := next((number for number in NUMBER.findall(sentence) if number not in seen and not 2000 < int(number) < 2100), None):
            return f"Nobody gave you {new}."
        if ELSEWHERE.search(sentence) and not ELSEWHERE.search(" ".join([guide, known])):
            return "The guide names nobody to turn to."
        if ours := OURS.search(sentence):
            return f"“{ours[0]}” means nothing to the customer. Say it directly."
        return misplaced(sentence, guide, forms or {})
    for sentence in sentences(text):
        if plain(sentence) not in plain(known) and (why := fault(sentence)):
            out.append({"kind": "wrong", "quote": sentence, "why": why, "fix": ""})
    if not 4 <= len(text) <= 2000 or len(text.split()) > LONGEST:
        out.append({"kind": "wrong", "quote": "", "why": f"A reply has 1 to {LONGEST} words. This one has {len(text.split())}.", "fix": ""})
    return out
