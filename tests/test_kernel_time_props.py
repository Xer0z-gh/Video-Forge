from videoforge.core.model import Keyframe, Property
from videoforge.core.timebase import TPS, frame_ticks, s_to_ticks, snap_to_frame


def test_flick_divides_professional_rates_exactly():
    for fps in (24, 25, 30, 48, 50, 60, 90, 100, 120):
        assert TPS % fps == 0
    for rate in (44100, 48000):
        assert TPS % rate == 0


def test_ntsc_frame_ticks_exact():
    # 29.97 = 30000/1001 fps
    assert frame_ticks(30000, 1001) == TPS * 1001 // 30000
    assert frame_ticks(30000, 1001) * 30000 == TPS * 1001


def test_snap_to_frame():
    ft = frame_ticks(30)
    assert snap_to_frame(ft + ft // 3, 30) == ft
    assert snap_to_frame(ft + 2 * ft // 3, 30) == 2 * ft


def test_property_static():
    assert Property(value=5).value_at(123) == 5


def test_property_linear_interp():
    p = Property(keyframes=[Keyframe(0, 0.0), Keyframe(100, 10.0)])
    assert p.value_at(50) == 5.0
    assert p.value_at(0) == 0.0
    assert p.value_at(100) == 10.0


def test_property_clamps_outside_range():
    p = Property(keyframes=[Keyframe(100, 1.0), Keyframe(200, 2.0)])
    assert p.value_at(0) == 1.0
    assert p.value_at(999) == 2.0


def test_property_hold_interp():
    p = Property(keyframes=[Keyframe(0, 1.0, "hold"), Keyframe(100, 2.0)])
    assert p.value_at(99) == 1.0
    assert p.value_at(100) == 2.0


def test_property_list_lerp():
    p = Property(keyframes=[Keyframe(0, [0.0, 100.0]), Keyframe(10, [10.0, 0.0])])
    assert p.value_at(5) == [5.0, 50.0]


def test_property_string_holds():
    p = Property(keyframes=[Keyframe(0, "left"), Keyframe(100, "right")])
    assert p.value_at(50) == "left"


def test_second_roundtrip():
    assert s_to_ticks(1.0) == TPS
