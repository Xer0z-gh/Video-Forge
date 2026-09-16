from videoforge.core.timebase import s_to_ticks, ticks_to_s
from videoforge.core.transcript import TranscriptWord
from videoforge.repurpose import (VIRAL_WEIGHTS, build_candidates,
                                  score_candidate, select_candidates,
                                  split_sentences)

S = s_to_ticks


def sentence_words(text, start_s, wps=2.5):
    """Lay a sentence's words out at wps words/second starting at start_s."""
    toks = text.split()
    step = 1.0 / wps
    return [TranscriptWord(tok, S(start_s + i * step),
                           S(start_s + i * step + step * 0.8), "c1", "t1")
            for i, tok in enumerate(toks)]


def transcript(sentences):
    words, t = [], 0.0
    for text in sentences:
        w = sentence_words(text, t)
        words += w
        t = ticks_to_s(w[-1].end) + 0.1
    return words


def test_split_sentences():
    w = transcript(["First one here.", "Second one now?", "Third exclaims!"])
    sents = split_sentences(w)
    assert len(sents) == 3
    assert sents[1].text.endswith("?")


def test_candidates_respect_length_bounds():
    w = transcript([f"This is filler sentence number {i} for testing padding out."
                    for i in range(20)])
    cands = build_candidates(w, min_s=10, max_s=30)
    assert cands
    for c in cands:
        assert 10 <= c.duration_s <= 30 + 1e-6


def test_question_and_number_hooks_beat_weak_opener():
    q = score_candidate(build_candidates(
        transcript(["Why do most creators fail at this exact thing every time?",
                    "The answer is simpler than you think honestly."]),
        min_s=3, max_s=30)[0])
    weak = score_candidate(build_candidates(
        transcript(["And then we kept going along as usual with the plan.",
                    "So that was basically the whole ordinary situation."]),
        min_s=3, max_s=30)[0])
    assert q.score > weak.score
    assert "question hook" in q.reasons
    assert "weak opener" in weak.reasons


def test_direct_address_and_hook_word():
    c = score_candidate(build_candidates(
        transcript(["You are making a huge mistake with your first video.",
                    "Here is the fix that changes everything for you."]),
        min_s=3, max_s=30)[0])
    assert "direct address" in c.reasons
    assert "hook word" in c.reasons


def test_select_dedups_overlapping_windows():
    w = transcript([f"Sentence number {i} padded to be reasonably long here now."
                    for i in range(30)])
    cands = build_candidates(w, min_s=10, max_s=25)
    chosen = select_candidates(cands, count=3, max_overlap=0.25)
    assert len(chosen) <= 3
    # chosen windows are time-ordered and non-overlapping past the threshold
    for a, b in zip(chosen, chosen[1:]):
        assert a.t0 <= b.t0
        inter = min(a.t1, b.t1) - max(a.t0, b.t0)
        smaller = min(a.t1 - a.t0, b.t1 - b.t0)
        assert inter / smaller <= 0.25 + 1e-9


def test_virality_factors_are_bounded_and_weighted():
    c = score_candidate(build_candidates(
        transcript(["Why do most creators fail at this every single time?",
                    "Because the hook is weak, and that is the whole answer."]),
        min_s=3, max_s=30)[0])
    assert set(c.factors) == {"hook", "emotion", "pace", "length", "loop"}
    assert all(0 <= v <= 100 for v in c.factors.values())
    expected = round(sum(VIRAL_WEIGHTS[k] * v for k, v in c.factors.items()), 1)
    assert abs(c.score - expected) <= 1.0  # score is the weighted factor sum
    assert 0 <= c.score <= 100


def test_high_arousal_hooky_clip_outscores_flat_one():
    viral = score_candidate(build_candidates(
        transcript(["Why is this insane mistake secretly costing you huge money?",
                    "The answer changes everything, and it is honestly shocking."]),
        min_s=3, max_s=30)[0])
    flat = score_candidate(build_candidates(
        transcript(["We then reviewed the quarterly logistics spreadsheet.",
                    "The meeting continued at its usual measured pace."]),
        min_s=3, max_s=30)[0])
    assert viral.score > flat.score + 15
    assert viral.factors["hook"] > flat.factors["hook"]
    assert viral.factors["emotion"] > flat.factors["emotion"]


def test_loop_factor_rewards_clean_resolution():
    resolved = score_candidate(build_candidates(
        transcript(["Here is the setup for the whole situation today.",
                    "And that is the answer you were looking for."]),
        min_s=3, max_s=30)[0])
    dangling = score_candidate(build_candidates(
        transcript(["Here is the setup for the whole situation today",
                    "and then we kept going without ever really"]),
        min_s=3, max_s=30)[0])
    assert resolved.factors["loop"] > dangling.factors["loop"]


def test_title_falls_back_to_first_sentence():
    c = score_candidate(build_candidates(
        transcript(["A memorable opening statement about something.",
                    "Followed by more supporting detail here now."]),
        min_s=3, max_s=30)[0])
    assert c.title.startswith("A memorable opening")
    assert len(c.title) <= 60
