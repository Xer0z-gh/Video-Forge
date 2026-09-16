from videoforge.core.captions import (ass_karaoke, ass_static, group_transcript,
                                       srt)
from videoforge.core.timebase import s_to_ticks
from videoforge.core.transcript import TranscriptWord

S = s_to_ticks


def words(pairs):
    """pairs: list of (text, start_s, end_s)."""
    return [TranscriptWord(t, S(a), S(b), "c1", "t1") for t, a, b in pairs]


def test_group_splits_on_sentence_end():
    w = words([("Hello", 0, 0.4), ("there.", 0.4, 0.9),
               ("Next", 1.0, 1.4), ("part", 1.4, 1.8)])
    groups = group_transcript(w, max_words=10)
    assert len(groups) == 2
    assert groups[0].text == "Hello there."
    assert groups[1].text == "Next part"


def test_group_respects_max_words():
    w = words([(f"w{i}", i * 0.3, i * 0.3 + 0.25) for i in range(10)])
    groups = group_transcript(w, max_words=3, max_chars=200, max_dur_s=100)
    assert all(len(g.words) <= 3 for g in groups)
    assert sum(len(g.words) for g in groups) == 10


def test_group_respects_duration_cap():
    w = words([("a", 0, 0.2), ("b", 2.0, 2.2), ("c", 4.5, 4.7)])
    groups = group_transcript(w, max_words=99, max_chars=200, max_dur_s=3.0)
    # a..b within 3s together; c is >3s from a so it starts a new group
    assert len(groups) == 2


def test_static_ass_structure():
    g = group_transcript(words([("Test", 0, 0.5), ("line.", 0.5, 1.0)]))
    ass = ass_static(g, portrait=False, uppercase=False)
    assert "PlayResX: 1920" in ass
    assert "Dialogue: 0,0:00:00.00,0:00:01.00,Cap,,0,0,0,,Test line." in ass


def test_portrait_uses_vertical_resolution():
    g = group_transcript(words([("Hi", 0, 0.5)]))
    assert "PlayResX: 1080" in ass_static(g, portrait=True)
    assert "PlayResY: 1920" in ass_static(g, portrait=True)


def test_karaoke_has_per_word_k_timing():
    g = group_transcript(words([("one", 0, 0.5), ("two", 0.5, 1.0)]),
                         max_words=10)
    ass = ass_karaoke(g, portrait=True, uppercase=True)
    # word 1 spans to word 2's start = 0.5s = 50cs
    assert "{\\k50}ONE" in ass
    assert "{\\k50}TWO" in ass


def test_caption_escaping_neutralizes_braces_and_backslash():
    g = group_transcript(words([("{evil}", 0, 0.5), ("a\\b", 0.5, 1.0)]),
                         max_words=10)
    line = [ln for ln in ass_static(g).splitlines() if ln.startswith("Dialogue")][0]
    assert "{evil}" not in line
    assert "(evil)" in line
    assert "\\b" not in line.split(",,")[-1]


def test_srt_numbering_and_timestamps():
    g = group_transcript(words([("the", 0, 0.4), ("first.", 0.4, 1.0),
                                ("a", 1.5, 1.8), ("second.", 1.8, 2.5)]))
    out = srt(g)
    assert out.startswith("1\n00:00:00,000 --> 00:00:01,000\nthe first.")
    assert "2\n00:00:01,500 --> 00:00:02,500\na second." in out
