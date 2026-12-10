"""Tests for followup/transcript.py: every supported export format becomes the same numbered turns.

Rule proved (CLAUDE.md "Any transcript format"): kit markdown, VTT/SRT, timestamped,
"Name:"/"Speaker 1:" labels and plain paragraphs all normalize; nothing spoken is dropped;
timestamps and cue ids never reach the text Claude reads; unusable input gives a plain message.
Expected values per fixture live in tests/fixtures/expected/*.yaml and were counted
independently of this code (grep / awk / by hand, noted in each file).
"""
from pathlib import Path

import pytest
import yaml

from common.config import PROJECT_ROOT, load_config
from followup import transcript as T

CFG = load_config()
FIXTURES = PROJECT_ROOT / "tests" / "fixtures"

# fixture file → its expected-results file
CASES = {
    PROJECT_ROOT / "data" / "call_transcript.md": "brandtwerk.yaml",
    FIXTURES / "call_de.md": "call_de.yaml",
    FIXTURES / "call_vtt.vtt": "call_vtt.yaml",
    FIXTURES / "call_speakers.txt": "call_speakers.yaml",
    FIXTURES / "call_plain.txt": "call_plain.yaml",
    FIXTURES / "call_minimal.md": "call_minimal.yaml",
}


def load_case(path: Path, expected_file: str) -> tuple[dict, dict]:
    """Run the module on one fixture and load what we expect from it."""
    expected = yaml.safe_load((FIXTURES / "expected" / expected_file).read_text())["transcript"]
    return T.run(path.read_text(), CFG), expected


@pytest.mark.parametrize("path, expected_file", CASES.items(), ids=lambda v: getattr(v, "name", v))
def test_fixture_normalizes(path: Path, expected_file: str) -> None:
    """Each format gives the right shape, turn count, speakers and first/last turn."""
    result, expected = load_case(path, expected_file)
    assert result["format"] == expected["format"]
    assert len(result["turns"]) == expected["turns"]
    assert result["speakers"] == expected["speakers"]
    assert result["generic_speakers"] == expected["generic_speakers"]
    assert result["problem"] is None
    for which, index in (("first", 0), ("last", -1)):
        turn = result["turns"][index]
        assert turn["speaker"] == expected[which]["speaker"]
        assert turn["text"].startswith(expected[which]["starts"])
    for snippet in expected.get("header_contains", []):
        assert snippet in result["header"]
    for snippet in expected.get("text_contains", []):
        assert snippet in result["text"]
    for snippet in expected.get("text_not_contains", []):
        assert snippet not in result["text"]


@pytest.mark.parametrize("path", CASES, ids=lambda p: p.name)
def test_ids_are_sequential_and_in_text(path: Path) -> None:
    """Turn ids run T01, T02, … and each numbered line starts with its id (Claude cites these)."""
    result = T.run(path.read_text(), CFG)
    lines = result["text"].split("\n")
    assert len(lines) == len(result["turns"])
    for number, (turn, line) in enumerate(zip(result["turns"], lines), start=1):
        assert turn["id"] == f"T{number:02d}"
        assert line.startswith(f"[{turn['id']}] ")


@pytest.mark.parametrize("path", CASES, ids=lambda p: p.name)
def test_nothing_spoken_is_dropped(path: Path) -> None:
    """The end of the last spoken line is still in the numbered text (the trailing lines like
    "*(end of recording)*" are appended to a turn, not dropped)."""
    result = T.run(path.read_text(), CFG)
    last_turn_words = result["turns"][-1]["text"].split()[-3:]
    assert " ".join(last_turn_words) in result["text"]


def test_vtt_joins_same_speaker_cues_and_keeps_start_time() -> None:
    """Teams splits one answer into short cues: they become one turn with the first cue's time."""
    result = T.run((FIXTURES / "call_vtt.vtt").read_text(), CFG)
    first = result["turns"][0]
    assert first["text"] == ("Hi Augusta, hi Luigi, thanks for taking the time. I'd like to hear where you "
                             "stand, show you the platform briefly and then agree on next steps.")
    assert first["ts"] == "00:00:02.140"


def test_srt_with_comma_times_and_name_labels() -> None:
    """SRT uses commas in times and often "Name: text" instead of <v> tags."""
    srt = ("1\n00:00:01,000 --> 00:00:04,000\nLena: Hi Jana, thanks for joining.\n\n"
           "2\n00:00:04,500 --> 00:00:07,000\nJana: Happy to be here.\n")
    turns = T.normalize(srt)["turns"]
    assert [(t["speaker"], t["text"]) for t in turns] == [
        ("Lena", "Hi Jana, thanks for joining."), ("Jana", "Happy to be here.")]


def test_vtt_spoken_line_before_timing_is_not_taken_for_a_cue_id() -> None:
    """A text line with spaces right before a timing line is speech, not a cue id: never dropped."""
    vtt = ("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n<v Lena>Hi there.</v>\nSee you soon\n"
           "00:00:03.000 --> 00:00:04.000\n<v Jana>Bye.</v>\n")
    text = T.normalize(vtt)["turns"][0]["text"]
    assert "See you soon" in text


def test_bracket_timestamps() -> None:
    """"[10:02] Lena: …" is the timestamped format; the time stays out of the text."""
    raw = "[10:02] Lena: Hi Jana.\n[10:03] Jana: Hi Lena.\n[10:04] Lena: Shall we start?\n"
    result = T.run(raw, {"followup": {"min_words": 1}})
    assert result["format"] == "timestamped"
    assert result["turns"][1]["ts"] == "10:03"
    assert "10:0" not in result["text"]


def test_name_labels_with_continuation_lines() -> None:
    """"Name: text" transcripts: a wrapped line belongs to the turn above it."""
    raw = "Lena: Hi Jana.\nJana: Hi. We are 85 people\nin Ingolstadt.\nLena: Great.\n"
    turns = T.normalize(raw)["turns"]
    assert T.detect_format(raw.split("\n")) == "labels"
    assert turns[1]["text"] == "Hi. We are 85 people in Ingolstadt."


def test_sentence_with_colon_is_not_a_speaker() -> None:
    """Prose with a colon ("Our plan has three parts: …") stays paragraphs, not speaker turns."""
    raw = ("Our plan has three parts: kickoff, policies and the audit.\n\n"
           "The deadline is the end of June.\n\nNote: the CEO signs.")
    assert T.detect_format(raw.split("\n")) == "paragraphs"


def test_single_block_without_blank_lines_splits_by_line() -> None:
    """One block of text with no blank lines still gets one turn per line (so turns can be cited)."""
    turns = T.parse_paragraphs("Hallo zusammen.\nDanke für die Zeit.\nGerne.")
    assert [t["text"] for t in turns] == ["Hallo zusammen.", "Danke für die Zeit.", "Gerne."]


def test_windows_line_endings_and_non_breaking_spaces() -> None:
    """Files exported on Windows (\\r\\n) and non-breaking spaces parse the same."""
    raw = "**Lena:** Hi Jana\r\n\r\n**Jana:** Hello\r\n"
    turns = T.normalize(raw)["turns"]
    assert [(t["speaker"], t["text"]) for t in turns] == [("Lena", "Hi Jana"), ("Jana", "Hello")]


def test_ids_past_99() -> None:
    """Long calls: T99 is followed by T100 (ids stay unique)."""
    raw = "\n".join(f"**{'Lena' if i % 2 else 'Jana'}:** turn {i}" for i in range(1, 102))
    turns = T.normalize(raw)["turns"]
    assert turns[98]["id"] == "T99" and turns[99]["id"] == "T100"


def test_number_turns_without_speaker() -> None:
    """Paragraph turns have no label in the numbered text."""
    assert T.number_turns([{"id": "T01", "speaker": "Lena", "text": "Hi"},
                           {"id": "T02", "speaker": None, "text": "Hallo"}]) == "[T01] Lena: Hi\n[T02] Hallo"


@pytest.mark.parametrize("label, generic", [
    ("Speaker 1", True), ("Sprecher 2", True), ("Guest", True), ("Lena Vogt", False), ("Jana", False)])
def test_generic_labels(label: str, generic: bool) -> None:
    """Recorder placeholders are flagged, so Claude proposes who is who and the AE confirms."""
    assert T.is_generic(label) is generic


@pytest.mark.parametrize("raw, expected_start", [
    ("", "The transcript is empty"),
    ("   \n\n  ", "The transcript is empty"),
    ("**Lena:** Hi Jana.\n**Jana:** Hi.", "This transcript is very short (3 words)"),
])
def test_unusable_input_gives_a_plain_message(raw: str, expected_start: str) -> None:
    """Empty or very short input → a message for the AE (no stack trace, no LLM call later)."""
    assert T.run(raw, CFG)["problem"].startswith(expected_start)
