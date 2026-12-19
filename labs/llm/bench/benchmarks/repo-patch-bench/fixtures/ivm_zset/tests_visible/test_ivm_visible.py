from ivm_zset.engine import JoinDistinctView
from ivm_zset.operators import equijoin
from ivm_zset.zset import ZSet


def test_zset_cancels_zero_weights() -> None:
    z = ZSet([("a", 2), ("a", -2), ("b", 1)])
    assert len(z) == 1
    assert z == ZSet([("b", 1)])


def test_simultaneous_first_epoch_insert_matches_full_recompute() -> None:
    view = JoinDistinctView(key_r=lambda r: r[0], key_s=lambda s: s[0])
    dr = ZSet([((1, "eng"), 1)])
    ds = ZSet([((1, "west"), 1)])
    j_delta, d_delta = view.step(dr, ds)

    expected = equijoin(dr, ds, lambda r: r[0], lambda s: s[0])
    assert j_delta == expected
    assert view.join_state == expected
    assert d_delta == expected.distinct()
    assert view.distinct_state == expected.distinct()


def test_distinct_retraction_on_delete() -> None:
    view = JoinDistinctView(key_r=lambda r: r[0], key_s=lambda s: s[0])
    view.step(ZSet([((1, "eng"), 1)]), ZSet([((1, "west"), 1)]))
    _, d_delta = view.step(ZSet([((1, "eng"), -1)]), ZSet())
    assert d_delta == ZSet([(((1, "eng"), (1, "west")), -1)])
    assert view.distinct_state == ZSet()
