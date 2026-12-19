from ivm_zset.engine import JoinDistinctView
from ivm_zset.operators import equijoin, incremental_equijoin_delta
from ivm_zset.zset import ZSet


def test_zset_negative_weight_excluded_from_distinct() -> None:
    z = ZSet([("pos", 3), ("neg", -2), ("zero", 1)])
    z.add("zero", -1)
    assert len(z) == 2
    assert z.distinct() == ZSet([("pos", 1)])


def test_multiplicity_drop_2_to_1_emits_zero_distinct_delta() -> None:
    view = JoinDistinctView(key_r=lambda r: r[0], key_s=lambda s: s[0])
    # Epoch 1: weight 2 in R, weight 1 in S -> join multiplicity = 2, distinct = 1
    view.step(ZSet([((1, "a"), 2)]), ZSet([((1, "x"), 1)]))
    assert view.join_state == ZSet([(((1, "a"), (1, "x")), 2)])
    assert view.distinct_state == ZSet([(((1, "a"), (1, "x")), 1)])

    # Epoch 2: delete 1 copy from R -> join multiplicity 2 -> 1; distinct MUST NOT change!
    j_delta, d_delta = view.step(ZSet([((1, "a"), -1)]), ZSet())
    assert j_delta == ZSet([(((1, "a"), (1, "x")), -1)])
    assert d_delta == ZSet()
    assert view.distinct_state == ZSet([(((1, "a"), (1, "x")), 1)])

    # Epoch 3: delete last copy from R -> join multiplicity 1 -> 0; distinct retracts -1!
    _, d_delta3 = view.step(ZSet([((1, "a"), -1)]), ZSet())
    assert d_delta3 == ZSet([(((1, "a"), (1, "x")), -1)])
    assert view.distinct_state == ZSet()


def _key0(row):
    return row[0]


def test_4_epoch_stress_equivalence_against_full_recompute() -> None:
    view = JoinDistinctView(key_r=_key0, key_s=_key0)
    full_r = ZSet()
    full_s = ZSet()
    prev_distinct = ZSet()

    schedule = [
        (ZSet([((1, "a"), 1), ((2, "b"), 2)]), ZSet([((1, "x"), 1), ((2, "y"), 1)])),
        (ZSet([((1, "a"), 1), ((3, "c"), 1)]), ZSet([((1, "x"), 1), ((3, "z"), 2)])),
        (ZSet([((1, "a"), -1), ((2, "b"), -2)]), ZSet([((2, "y"), 1), ((3, "z"), -1)])),
        (ZSet([((1, "a"), -1), ((3, "c"), -1)]), ZSet([((1, "x"), -2), ((3, "z"), -1)])),
    ]
    for dr, ds in schedule:
        full_r = full_r.merge(dr)
        full_s = full_s.merge(ds)
        expected_join = equijoin(full_r, full_s, _key0, _key0)
        expected_distinct = expected_join.distinct()
        expected_d_delta = expected_distinct.sub(prev_distinct)

        _, d_delta = view.step(dr, ds)
        assert view.join_state == expected_join
        assert view.distinct_state == expected_distinct
        assert d_delta == expected_d_delta
        prev_distinct = expected_distinct


def test_incremental_equijoin_delta_direct_bilinear_identity() -> None:
    r0 = ZSet([((1, "r1"), 1)])
    s0 = ZSet([((1, "s1"), 1)])
    dr = ZSet([((1, "r2"), 1), ((2, "r3"), 1)])
    ds = ZSet([((1, "s2"), 1), ((2, "s3"), 1)])
    delta = incremental_equijoin_delta(r0, s0, dr, ds, _key0, _key0)
    expected = equijoin(r0.merge(dr), s0.merge(ds), _key0, _key0).sub(
        equijoin(r0, s0, _key0, _key0)
    )
    assert delta == expected
