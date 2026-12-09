"""Tests for modules/speed_drop_detector.py (TDD-first, RULE-TDD1)."""
from modules.speed_drop_detector import evaluate_speed_drop


def test_severe_drop_is_high_severity():
    # 94 vs typical ~740 -> ~87% drop
    prior = [740.0, 735.0, 742.0, 738.0, 745.0]
    v = evaluate_speed_drop(94.0, prior)
    assert v.is_drop is True
    assert v.severity == "High"
    assert v.typical_mbps == 740.0
    assert v.drop_pct > 75.0
    assert "94" in v.headline
    assert "740" in v.headline
    assert len(v.steps) >= 3


def test_moderate_drop_is_warning_severity():
    # ~55% drop
    prior = [200.0, 195.0, 205.0, 198.0]
    v = evaluate_speed_drop(90.0, prior)
    assert v.is_drop is True
    assert v.severity == "Warning"


def test_small_dip_is_not_a_drop():
    prior = [200.0, 195.0, 205.0, 198.0]
    v = evaluate_speed_drop(180.0, prior)  # ~10% dip
    assert v.is_drop is False
    assert v.severity == ""


def test_insufficient_history_is_not_a_drop():
    prior = [200.0, 195.0]  # below min_samples default of 4
    v = evaluate_speed_drop(10.0, prior)
    assert v.is_drop is False


def test_low_typical_speed_is_guarded_from_noise():
    prior = [10.0, 12.0, 9.0, 11.0]  # median < floor_mbps default 25
    v = evaluate_speed_drop(2.0, prior)
    assert v.is_drop is False


def test_zero_current_speed_is_not_a_drop():
    prior = [200.0, 195.0, 205.0, 198.0]
    v = evaluate_speed_drop(0.0, prior)
    assert v.is_drop is False


def test_median_is_robust_to_outlier():
    # one wild outlier shouldn't wreck the typical calc
    prior = [200.0, 205.0, 195.0, 5000.0]
    v = evaluate_speed_drop(90.0, prior)
    assert v.typical_mbps == 202.5  # median of the two middle values


# ── 3a: the grade's download evidence comes from Speed Test history ────────────

def _pt(ts, dl, ping=12.0, server="Telenor AB", city="Stockholm"):
    from modules.metric_store_schema import SpeedTestPoint
    return SpeedTestPoint(ts=ts, download_mbps=dl, upload_mbps=100.0, ping_ms=ping,
                          server_name=server, server_city=city, server_country="Sweden")


_NOW = 1_800_000_000.0
_DAY = 86400.0


def test_evidence_is_the_newest_successful_test():
    from modules.speed_drop_detector import latest_download_evidence
    points = [_pt(_NOW - 2 * _DAY, 480.0, server="Obenet AB"),
              _pt(_NOW - 1 * _DAY, 214.6, server="SUNET")]
    ev = latest_download_evidence(points, _NOW)
    assert ev is not None
    assert ev.mbps == 214.6
    assert ev.ts == _NOW - 1 * _DAY
    assert ev.server_name == "SUNET"
    assert ev.server_city == "Stockholm"


def test_evidence_skips_a_failed_test():
    from modules.speed_drop_detector import latest_download_evidence
    points = [_pt(_NOW - 1 * _DAY, 0.0, ping=1_800_000.0, server="PVDataNet"),
              _pt(_NOW - 3 * _DAY, 490.0)]
    ev = latest_download_evidence(points, _NOW)
    assert ev is not None and ev.mbps == 490.0


def test_no_evidence_when_the_newest_success_is_older_than_seven_days():
    from modules.speed_drop_detector import latest_download_evidence
    assert latest_download_evidence([_pt(_NOW - 7.5 * _DAY, 490.0)], _NOW) is None
    assert latest_download_evidence([], _NOW) is None



def test_server_medians_per_server_most_tests_first_failed_and_old_excluded():
    from modules.speed_drop_detector import server_medians
    points = [_pt(_NOW - 1 * _DAY, 214.6, server="SUNET"),
              _pt(_NOW - 2 * _DAY, 580.0), _pt(_NOW - 3 * _DAY, 590.0),
              _pt(_NOW - 4 * _DAY, 560.0),
              _pt(_NOW - 5 * _DAY, 0.0, ping=1_800_000.0, server="SUNET"),
              _pt(_NOW - 40 * _DAY, 100.0, server="Tele2 Sweden")]
    rows = server_medians(points, _NOW, days=30)
    assert [(r.server_name, r.median_mbps, r.tests) for r in rows] == [
        ("Telenor AB", 580.0, 3), ("SUNET", 214.6, 1)]


# ── 3b: what a Speed Test is compared with ────────────────────────────────────

_DAY = 86400.0


def test_reference_is_the_plan_speed_when_one_is_set():
    from modules.speed_drop_detector import download_reference
    now = 1_000 * _DAY
    pts = [_pt(now - i * _DAY, 480.0) for i in range(1, 6)]
    ref = download_reference(pts, now, plan_mbps=500.0)
    assert (ref.kind, ref.mbps) == ("plan", 500.0)


def test_reference_is_the_median_of_the_newest_ten_tests_without_a_plan():
    from modules.speed_drop_detector import download_reference
    now = 1_000 * _DAY
    newest = [_pt(now - i * _DAY, 400.0 + i) for i in range(1, 11)]   # 401..410
    older = [_pt(now - i * _DAY, 50.0) for i in range(11, 20)]        # beyond the newest 10
    ref = download_reference(older + newest, now)
    assert (ref.kind, ref.mbps, ref.tests) == ("median", 405.5, 10)


def test_reference_skips_failed_tests_and_tests_older_than_ninety_days():
    from modules.speed_drop_detector import download_reference
    now = 1_000 * _DAY
    pts = [_pt(now - 1 * _DAY, 400.0), _pt(now - 2 * _DAY, 420.0), _pt(now - 3 * _DAY, 440.0),
           _pt(now - 4 * _DAY, 0.0),                      # failed: nothing measured
           _pt(now - 91 * _DAY, 900.0)]                   # too old to be "usual"
    ref = download_reference(pts, now)
    assert (ref.mbps, ref.tests) == (420.0, 3)


def test_two_tests_are_not_a_baseline():
    from modules.speed_drop_detector import download_reference
    now = 1_000 * _DAY
    assert download_reference([_pt(now - _DAY, 400.0), _pt(now - 2 * _DAY, 420.0)], now) is None


def _owner_history_2026_12_05():
    """The owner's successful tests in the 90 days before 2026-12-05 10:09 (DB, read-only)."""
    import datetime as dt

    def at(s):
        return dt.datetime.strptime(s, "%Y-%m-%d %H:%M").timestamp()
    return [_pt(at("2026-12-05 10:09"), 214.56, server="SUNET"),
            _pt(at("2026-10-14 18:40"), 409.3), _pt(at("2026-10-14 18:39"), 488.17),
            _pt(at("2026-10-14 18:34"), 168.55), _pt(at("2026-10-01 20:54"), 192.56),
            _pt(at("2026-09-21 13:30"), 495.09), _pt(at("2026-09-21 13:28"), 490.73),
            _pt(at("2026-09-21 13:28"), 486.3)]


def test_the_graded_test_is_not_part_of_its_own_baseline():
    from modules.speed_drop_detector import download_reference
    pts = _owner_history_2026_12_05()
    graded = pts[0]
    ref = download_reference(pts, graded.ts + 60, exclude_ts=graded.ts)
    # 214.6 against the 7 tests before it: 44 % of 486 Mbps, not 48 % of 448.
    assert (ref.mbps, ref.tests) == (486.3, 7)


# ── 3d: compare like with like — the same server, when it has enough tests ────

def test_same_server_points_keeps_only_that_server_once_it_has_three_tests():
    from modules.speed_drop_detector import same_server_points
    pts = [_pt(1, 200.0, server="Telia Sweden AB"), _pt(2, 100.0), _pt(3, 104.0),
           _pt(4, 98.0), _pt(5, 210.0, server="KamaTera, Inc.")]
    kept, same = same_server_points(pts, "Telenor AB")
    assert same is True
    assert [p.download_mbps for p in kept] == [100.0, 104.0, 98.0]


def test_same_server_points_falls_back_to_every_server_below_the_minimum():
    from modules.speed_drop_detector import same_server_points
    pts = [_pt(1, 200.0, server="Telia Sweden AB"), _pt(2, 100.0), _pt(3, 104.0)]
    kept, same = same_server_points(pts, "Telenor AB")
    assert same is False
    assert kept == pts
    kept, same = same_server_points(pts, "Telenor AB", min_tests=2)
    assert same is True and len(kept) == 2


def test_same_server_points_without_a_server_name_is_every_server():
    from modules.speed_drop_detector import same_server_points
    pts = [_pt(1, 100.0), _pt(2, 104.0), _pt(3, 98.0)]
    assert same_server_points(pts, "") == (pts, False)


def test_reference_server_is_the_pinned_one_when_it_has_tests_else_the_most_common():
    from modules.speed_drop_detector import reference_server
    pts = [_pt(i, 200.0, server="Telia Sweden AB") for i in range(5)] + \
          [_pt(10 + i, 100.0) for i in range(4)]
    assert reference_server(pts) == "Telia Sweden AB"
    assert reference_server(pts, pinned="Telenor AB") == "Telenor AB"
    assert reference_server(pts, pinned="Bahnhof AB") == "Telia Sweden AB"  # no tests on it
    assert reference_server([]) is None


def test_drop_headline_names_the_server_it_compared_against():
    v = evaluate_speed_drop(80.0, [200.0, 205.0, 198.0, 202.0], server_name="Telenor AB")
    assert v.is_drop
    assert v.headline.endswith("your usual ~201 Mbps on Telenor AB")
    plain = evaluate_speed_drop(80.0, [200.0, 205.0, 198.0, 202.0])
    assert plain.headline.endswith("your usual ~201 Mbps")
