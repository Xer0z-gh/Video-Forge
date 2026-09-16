from videoforge.ingest import parse_fps, parse_scene_times, parse_silences

SILENCE_STDERR = """\
Input #0, mov,mp4,m4a, from 'talk.mp4':
[silencedetect @ 000001] silence_start: 12.462
[silencedetect @ 000001] silence_end: 13.662 | silence_duration: 1.2
frame= 100 fps=0.0 q=-0.0 size=N/A
[silencedetect @ 000001] silence_start: 40.1
[silencedetect @ 000001] silence_end: 41.0 | silence_duration: 0.9
"""

SCENE_STDERR = """\
[Parsed_showinfo_1 @ 0x1] n:   0 pts:  12300 pts_time:4.1     duration_time:0.033
[Parsed_showinfo_1 @ 0x1] n:   1 pts:  36000 pts_time:12.0    duration_time:0.033
[other @ 0x2] pts_time:99.0 this line is not from showinfo
"""


def test_parse_silences_pairs():
    assert parse_silences(SILENCE_STDERR) == [[12.462, 13.662], [40.1, 41.0]]


def test_parse_silences_ignores_unterminated_start():
    assert parse_silences("[silencedetect @ 1] silence_start: 5.0\n") == []


def test_parse_scene_times_only_showinfo_lines():
    assert parse_scene_times(SCENE_STDERR) == [4.1, 12.0]


def test_parse_fps():
    assert parse_fps("30/1") == (30, 1)
    assert parse_fps("30000/1001") == (30000, 1001)
    assert parse_fps("25") == (25, 1)
    assert parse_fps(None) == (30, 1)
    assert parse_fps("garbage") == (30, 1)
