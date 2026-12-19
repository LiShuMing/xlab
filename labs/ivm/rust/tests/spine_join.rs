use ivm_radix_lab::{Error, IncrementalJoin, IndexedBatch, Spine, ZSet};

fn full_equi_join(left: &ZSet<(u64, i64)>, right: &ZSet<(u64, i64)>) -> ZSet<(u64, i64, i64)> {
    left.join(
        right,
        |&(lk, lv), &(rk, rv)| {
            if lk == rk {
                Some((lk, lv, rv))
            } else {
                None
            }
        },
    )
    .expect("full equi-join should not overflow in test")
}

#[test]
fn spine_geometric_compaction_and_cancellation() {
    let mut spine = Spine::<u64, i64>::new();
    for step in 0..15u64 {
        let b = IndexedBatch::from_updates([((step % 5, step as i64), 1)]).unwrap();
        spine.insert_batch(b).unwrap();
    }
    assert!(spine.compactions() > 0);
    assert!(spine.layer_count() <= 4);

    // Retract every inserted record and verify full cancellation.
    for step in 0..15u64 {
        let b = IndexedBatch::from_updates([((step % 5, step as i64), -1)]).unwrap();
        spine.insert_batch(b).unwrap();
    }
    assert!(spine.consolidate().unwrap().is_empty());
    assert!(spine.lookup_key(&0).unwrap().is_empty());
}

#[test]
fn incremental_join_matches_independent_full_scan_over_50_batches() {
    let mut join = IncrementalJoin::<u64, i64, i64>::new();
    let mut left_ref = ZSet::<(u64, i64)>::new();
    let mut right_ref = ZSet::<(u64, i64)>::new();
    let mut materialized = ZSet::<(u64, i64, i64)>::new();

    let mut state = 0x5EED_1234_ABCD_EF01u64;
    let mut next_u64 = || {
        state ^= state << 13;
        state ^= state >> 7;
        state ^= state << 17;
        state
    };

    for round in 0..50 {
        let mut l_updates = Vec::new();
        let mut r_updates = Vec::new();

        if round % 7 != 0 {
            for _ in 0..6 {
                let k = next_u64() % 12;
                let v = (next_u64() % 5) as i64;
                let w = if next_u64() % 3 == 0 { -1 } else { 1 };
                l_updates.push(((k, v), w));
            }
        }
        if round % 9 != 0 {
            for _ in 0..6 {
                let k = next_u64() % 12;
                let v = (next_u64() % 5) as i64;
                let w = if next_u64() % 3 == 0 { -1 } else { 1 };
                r_updates.push(((k, v), w));
            }
        }

        let dl = IndexedBatch::from_updates(l_updates.clone()).unwrap();
        let dr = IndexedBatch::from_updates(r_updates.clone()).unwrap();

        let delta_out = join.step(&dl, &dr).unwrap();
        materialized = materialized.added(&delta_out).unwrap();

        left_ref = left_ref
            .added(&ZSet::from_updates(l_updates).unwrap())
            .unwrap();
        right_ref = right_ref
            .added(&ZSet::from_updates(r_updates).unwrap())
            .unwrap();

        let expected = full_equi_join(&left_ref, &right_ref);
        assert_eq!(
            materialized, expected,
            "mismatch between incremental join and full recompute at round {round}"
        );
    }
}

#[test]
fn incremental_join_overflow_leaves_state_unchanged() {
    let mut join = IncrementalJoin::<u64, i64, i64>::new();
    let dl0 = IndexedBatch::from_updates([((1, 10), i64::MAX)]).unwrap();
    let dr0 = IndexedBatch::from_updates([((1, 20), 1)]).unwrap();
    let out0 = join.step(&dl0, &dr0).unwrap();
    assert_eq!(out0.weight(&(1, 10, 20)), i64::MAX);

    let before_left = join.left_spine().consolidate().unwrap();
    let before_right = join.right_spine().consolidate().unwrap();

    // Inserting weight +1 on (1, 10) overflows left spine weight; must fail atomically.
    let dl1 = IndexedBatch::from_updates([((1, 10), 1)]).unwrap();
    let dr1 = IndexedBatch::from_updates([((2, 30), 1)]).unwrap();
    assert_eq!(join.step(&dl1, &dr1), Err(Error::WeightOverflow));
    assert_eq!(join.left_spine().consolidate().unwrap(), before_left);
    assert_eq!(join.right_spine().consolidate().unwrap(), before_right);
}
