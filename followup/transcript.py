"""Task 2, step 1, transcript: turn any call export into numbered speaker turns.

Claude reads the content of the call; this file only fixes its SHAPE, so every later
step (extract, checks, the app) sees the same thing whatever recorder the AE used:
    [T01] Lena: Hi Jana, hi Tobias, thanks for making the time.
    [T02] Jana: Perfect, yes.
The turn ids let Claude say where each fact came from ("T07"), and let checks.py
confirm the quote really is in that turn.

Pipeline:  AE pastes/uploads the text → THIS (transcript) → extract (Claude) → fields → …

Input: the raw transcript text.
Output: a dict with
    format            which shape was found (see below)
    header            lines before the first turn, kept as-is (title, date, attendees);
                      Claude reads them, code does not parse dates or names
    turns             [{"id": "T01", "speaker": "Lena" | "Speaker 1" | None, "text": ..., "ts": ... | None}]
    text              the numbered turns as one string (what Claude reads)
    speakers          the distinct speaker labels
    generic_speakers  True when labels are "Speaker 1" etc. → Claude proposes who is who, the AE confirms
    words             number of spoken words
    problem           None, or a plain message for the AE (empty / too short)

Formats, checked in this order (first match wins):
    vtt          WebVTT / SRT (Teams, Zoom): cue ids and timing lines dropped, <v Name> read,
                 back-to-back cues from the same speaker joined into one turn
    kit_md       the kit's export: **Name:** text  (data/call_transcript.md)
    timestamped  00:01:23 Name: text   or   [10:02] Name: text
    labels       Name: text   or   Speaker 1: text
    paragraphs   anything else: one paragraph = one turn, speaker unknown (nothing is lost)
Timestamps are kept on the turn as metadata, never put into the text Claude reads.

Rules implemented: CLAUDE.md "Any transcript format" and "Not usable" (empty or
under ~150 words → a plain message, no LLM call).

LIVE CHANGES:
    Minimum length            → config.yaml `followup.min_words`.
    A new recorder format     → a pattern below + a branch in detect_format() and normalize().
    More generic label words  → GENERIC_LABEL.
"""
import html
import re

# --- Patterns (each one explained, with an example match) -------------------

# A VTT/SRT timing line. Matches "00:00:02.140 --> 00:00:06.900" and SRT's "00:00:02,140 --> …".
TIMING = re.compile(r"^(\d{1,2}:)?\d{2}:\d{2}[.,]\d{3}\s*-->")
# A Teams voice tag. "<v Lena Vogt>Hi both.</v>" → group 1 "Lena Vogt", group 2 "Hi both.".
VOICE = re.compile(r"^<v\s+([^>]+)>(.*?)(?:</v>)?$")
# Any other tag left in cue text, e.g. "<i>", "</c>".
TAG = re.compile(r"</?[^>]+>")
# A kit markdown turn. "**Lena:** Hi Jana" → ("Lena", "Hi Jana").
KIT_TURN = re.compile(r"^\*\*([^*:]{1,60}):\*\*\s*(.*)$")
# A speaker label: 1–4 words, each starting with a capital letter or a digit.
#   Matches "Lena", "Dr. Jana Kessler", "Speaker 1", "Augusta Müller".
#   Doesn't match "Our plan has three parts" (lowercase words), so a sentence with a colon
#   is not mistaken for a speaker.
LABEL = r"([A-ZÄÖÜ][\w.'’-]*(?: [A-ZÄÖÜ0-9][\w.'’-]*){0,3})"
# "Lena: Hi Jana" → ("Lena", "Hi Jana").
LABEL_TURN = re.compile(rf"^{LABEL}:\s+(\S.*)$")
# A timestamp in front of a label. "00:01:23 Speaker 1: Hi" → ("00:01:23", "Speaker 1", "Hi");
# also "[10:02] Lena: Hi" and "(00:12) - Lena: Hi".
TS_TURN = re.compile(rf"^[\[(]?(\d{{1,2}}:\d{{2}}(?::\d{{2}})?)[\])]?\s*[-–]?\s*{LABEL}:\s+(\S.*)$")
# Labels a recorder gives when it doesn't know the name. "Speaker 2", "Sprecher 1", "Guest".
GENERIC_LABEL = re.compile(r"^(speaker|sprecher|sprecherin|teilnehmer|participant|guest|unknown)\s*\d*$",
                           re.IGNORECASE)

# The labels format needs this share of lines to look like "Name: text"; below it, a few
# "Note: …" lines in plain prose would wrongly turn the whole text into speaker turns.
MIN_LABEL_SHARE = 0.5


# --- Helpers ----------------------------------------------------------------

def new_turn(speaker: str | None, text: str, ts: str | None = None) -> dict:
    """Make one turn dict (the id is added later, by number_turns).

    Example: new_turn("Lena", "Hi Jana") -> {"speaker": "Lena", "text": "Hi Jana", "ts": None}
    Called by: the parse_* functions.
    """
    return {"speaker": speaker, "text": text.strip(), "ts": ts}


def detect_format(lines: list[str]) -> str:
    """Decide which export shape the transcript has.

    Args:
        lines: the transcript split into lines.
    Returns:
        "vtt", "kit_md", "timestamped", "labels" or "paragraphs".
    Example: detect_format(["WEBVTT", "", "00:00:01.000 --> 00:00:02.000", "Hi"]) -> "vtt"
    Edge cases: two or more matching lines are needed for kit_md/timestamped, so one stray
        "**Note:**" doesn't change the format; labels also need MIN_LABEL_SHARE of the lines.
    Called by: normalize().
    """
    filled = [line.strip() for line in lines if line.strip()]
    if not filled:
        return "paragraphs"
    if filled[0].startswith("WEBVTT") or any(TIMING.match(line) for line in filled):
        return "vtt"
    if sum(bool(KIT_TURN.match(line)) for line in filled) >= 2:
        return "kit_md"
    if sum(bool(TS_TURN.match(line)) for line in filled) >= 2:
        return "timestamped"
    labelled = sum(bool(LABEL_TURN.match(line)) for line in filled)
    if labelled >= 3 and labelled >= MIN_LABEL_SHARE * len(filled):
        return "labels"
    return "paragraphs"


def parse_vtt(lines: list[str]) -> list[dict]:
    """Read WebVTT/SRT cues into turns.

    Args:
        lines: the transcript lines.
    Returns:
        Turns; back-to-back cues from the same speaker are joined into one turn.
    Example: ["WEBVTT", "1", "00:00:01.000 --> 00:00:03.000", "<v Lena>Hi.</v>",
              "2", "00:00:03.000 --> 00:00:05.000", "<v Lena>Welcome.</v>"]
             -> [{"speaker": "Lena", "text": "Hi. Welcome.", "ts": "00:00:01.000"}]
    Edge cases: cue ids (a number, or a Teams id like "6f1d…/12-0") are the line right before
        a timing line, so they're skipped whatever they look like; "NOTE" blocks are skipped;
        SRT cues that use "Name: text" instead of <v> tags work too; HTML entities (&amp;) are decoded.
    Called by: normalize().
    """
    turns: list[dict] = []
    ts = None
    for index, raw in enumerate(lines):
        line = raw.strip()
        next_line = lines[index + 1].strip() if index + 1 < len(lines) else ""
        # Skip everything that isn't spoken text: header, notes, blank lines, cue ids.
        # A cue id is the line right before a timing line and has no spaces ("12", "6f1d…/12-0");
        # the space test means a spoken line is never mistaken for an id and lost.
        is_cue_id = TIMING.match(next_line) and " " not in line
        if not line or line.startswith(("WEBVTT", "NOTE")) or is_cue_id:
            continue
        if TIMING.match(line):
            ts = line.split("-->")[0].strip()        # the cue's start time, kept as metadata
            continue
        voice = VOICE.match(line)
        label = LABEL_TURN.match(line)
        if voice:
            speaker, text = voice.group(1).strip(), voice.group(2)
        elif label:
            speaker, text = label.group(1), label.group(2)
        else:
            # A second text line of the same cue: same speaker as before.
            speaker, text = (turns[-1]["speaker"] if turns else None), line
        text = html.unescape(TAG.sub("", text)).strip()
        # Teams splits one answer into many short cues: join them while the speaker stays the same.
        if turns and turns[-1]["speaker"] == speaker:
            turns[-1]["text"] += " " + text
        else:
            turns.append(new_turn(speaker, text, ts))
    return turns


def match_turn(line: str, fmt: str) -> tuple[str, str, str | None] | None:
    """Read the speaker, text and timestamp from one line, for the labelled formats.

    Example: match_turn("**Lena:** Hi Jana", "kit_md") -> ("Lena", "Hi Jana", None)
             match_turn("00:00:04 Speaker 1: Hi", "timestamped") -> ("Speaker 1", "Hi", "00:00:04")
             match_turn("Thanks, talk soon.", "labels") -> None   (a continuation line)
    Called by: parse_labelled().
    """
    if fmt == "kit_md" and (m := KIT_TURN.match(line)):
        return m.group(1).strip(), m.group(2), None
    if fmt == "timestamped" and (m := TS_TURN.match(line)):
        return m.group(2), m.group(3), m.group(1)
    if fmt == "labels" and (m := LABEL_TURN.match(line)):
        return m.group(1), m.group(2), None
    return None


def parse_labelled(lines: list[str], fmt: str) -> tuple[list[str], list[dict]]:
    """Read kit markdown, timestamped or "Name: text" transcripts.

    Args:
        lines: the transcript lines.
        fmt: "kit_md", "timestamped" or "labels".
    Returns:
        (header lines, turns). The header is every line before the first turn.
    Example: ["# Call", "**Lena:** Hi", "**Jana:** Hello"] -> (["# Call"], [Lena turn, Jana turn])
    Edge cases: a line that isn't a new turn (a wrapped line, "*(end of recording)*") is added
        to the previous turn, so no spoken text is ever dropped; "---" separators are skipped.
    Called by: normalize().
    """
    header: list[str] = []
    turns: list[dict] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        found = match_turn(line, fmt)
        if found:
            speaker, text, ts = found
            turns.append(new_turn(speaker, text, ts))
        elif turns:
            if line != "---":
                turns[-1]["text"] += " " + line
        else:
            header.append(line)
    return header, turns


def parse_paragraphs(text: str) -> list[dict]:
    """Fallback for text with no speaker labels: one paragraph = one turn.

    Example: parse_paragraphs("Hallo Frau Jacob.\\n\\nSehr gerne.") -> two turns, speaker None
    Edge cases: text with no blank lines at all → one line = one turn instead,
        so a long single block still gives Claude turn ids to cite.
    Called by: normalize().
    """
    # Regex: a blank line (maybe with spaces on it) separates paragraphs.
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if len(paragraphs) == 1:
        paragraphs = [line.strip() for line in text.splitlines() if line.strip()]
    # Lines inside one paragraph belong together: join them with a space.
    return [new_turn(None, " ".join(p.split("\n"))) for p in paragraphs]


def normalize(text: str) -> dict:
    """Turn any supported transcript shape into header + turns with ids.

    Args:
        text: the raw transcript.
    Returns:
        {"format": ..., "header": "...", "turns": [{"id": "T01", "speaker", "text", "ts"}, ...]}
    Example: normalize("**Lena:** Hi\\n**Jana:** Hello")["turns"][1]
             -> {"id": "T02", "speaker": "Jana", "text": "Hello", "ts": None}
    Edge cases: Windows line ends and non-breaking spaces are cleaned first; empty text → no turns.
    Called by: run().
    """
    # Same line ends and spaces whatever system exported the file.
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace(" ", " ")
    lines = text.split("\n")
    fmt = detect_format(lines)
    header: list[str] = []
    if fmt == "vtt":
        turns = parse_vtt(lines)
    elif fmt == "paragraphs":
        turns = parse_paragraphs(text)
    else:
        header, turns = parse_labelled(lines, fmt)
    # T01, T02, … (T100 after T99): short ids Claude can cite.
    for number, turn in enumerate(turns, start=1):
        turn["id"] = f"T{number:02d}"
    return {"format": fmt, "header": "\n".join(header), "turns": turns}


def number_turns(turns: list[dict]) -> str:
    """Write the turns as the text Claude reads, one numbered line per turn.

    Example: number_turns([{"id": "T01", "speaker": "Lena", "text": "Hi"},
                           {"id": "T02", "speaker": None, "text": "Hallo"}])
             -> "[T01] Lena: Hi\\n[T02] Hallo"
    Edge cases: no speaker → no label (Claude works out who is talking from the content).
    Called by: run().
    """
    return "\n".join(f"[{t['id']}] {t['speaker']}: {t['text']}" if t["speaker"] else f"[{t['id']}] {t['text']}"
                     for t in turns)


def is_generic(speaker: str) -> bool:
    """True for labels that don't name the person.

    Example: is_generic("Speaker 2") -> True ; is_generic("Lena Vogt") -> False
    Called by: run().
    """
    return bool(GENERIC_LABEL.match(speaker))


def problem_message(words: int, min_words: int) -> str | None:
    """A plain message for the AE when the transcript can't be used, else None.

    Example: problem_message(0, 150) -> "The transcript is empty. …"
             problem_message(400, 150) -> None
    Called by: run().
    """
    if words == 0:
        return "The transcript is empty. Paste the whole call, or upload the file from your recorder."
    if words < min_words:
        return (f"This transcript is very short ({words} words). Check that you pasted the whole call, "
                "not only a part of it.")
    return None


# --- Entry point --------------------------------------------------------------

def run(text: str, cfg: dict) -> dict:
    """Normalize a transcript and check it's long enough to work with.

    Args:
        text: the raw transcript (any supported format).
        cfg: the loaded config (uses `followup.min_words`).
    Returns:
        format, header, turns, text (numbered), speakers, generic_speakers, words, problem.
    Example: run(Path("data/call_transcript.md").read_text(), cfg)["turns"][0]["speaker"] -> "Lena"
    Called by: followup/extract.py, followup/app.py.
    """
    result = normalize(text)
    turns = result["turns"]
    # Spoken words only (the header and timestamps don't count).
    words = sum(len(turn["text"].split()) for turn in turns)
    speakers = sorted({turn["speaker"] for turn in turns if turn["speaker"]})
    return {
        **result,
        "text": number_turns(turns),
        "speakers": speakers,
        "generic_speakers": any(is_generic(s) for s in speakers),
        "words": words,
        "problem": problem_message(words, cfg["followup"]["min_words"]),
    }
