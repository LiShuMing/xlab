//! LSM-style Spine trace and indexed bilinear incremental join (DBSP-style).
//!
//! A `Spine<K, V>` stores sorted `IndexedBatch<K, V>` layers in geometrically
//! sized slots (binomial-heap merge schedule), keeping amortized insert cost
//! logarithmic while supporting indexed key lookup across layers without
//! flattening the full relation on every batch.
//!
//! `IncrementalJoin` pairs two `Spine` traces to evaluate the exact bilinear
//! DBSP join delta formula:
//!
//! ```text
//!   Δ(L ⋈ R) = (ΔL ⋈ R_old) + (L_old ⋈ ΔR) + (ΔL ⋈ ΔR)
//! ```

use std::collections::BTreeMap;

use crate::{narrow_weight, Batch, Error, IndexedBatch, Result, ZSet};

/// Log-structured multi-level collection of `IndexedBatch<K, V>` layers.
#[derive(Debug, Clone)]
pub struct Spine<K, V> {
    levels: Vec<Option<IndexedBatch<K, V>>>,
    compactions: u64,
}

impl<K, V> Default for Spine<K, V> {
    fn default() -> Self {
        Self {
            levels: Vec::new(),
            compactions: 0,
        }
    }
}

impl<K: Ord + Clone, V: Ord + Clone> Spine<K, V> {
    pub fn new() -> Self {
        Self::default()
    }

    /// Number of currently occupied sorted batch layers.
    pub fn layer_count(&self) -> usize {
        self.levels.iter().filter(|slot| slot.is_some()).count()
    }

    /// Total stored (key, value) entries across all layers before final compaction.
    pub fn total_entries(&self) -> usize {
        self.levels.iter().flatten().map(IndexedBatch::len).sum()
    }

    /// Total layer merges performed by geometric compaction.
    pub fn compactions(&self) -> u64 {
        self.compactions
    }

    /// Insert a batch using binomial-heap geometric compaction.
    /// Returns an error without mutating the spine if merged weights overflow `i64`.
    pub fn insert_batch(&mut self, batch: IndexedBatch<K, V>) -> Result<()> {
        if batch.is_empty() {
            return Ok(());
        }
        // Compute merged carry before mutating slots so overflow errors leave self intact.
        let mut carry = batch;
        let mut target_level = 0usize;
        let mut merges = 0u64;
        while target_level < self.levels.len() {
            let Some(existing) = self.levels[target_level].as_ref() else {
                break;
            };
            carry = merge_indexed_batches(existing, &carry)?;
            merges += 1;
            target_level += 1;
        }
        for slot in self.levels.iter_mut().take(target_level) {
            *slot = None;
        }
        if target_level == self.levels.len() {
            if !carry.is_empty() {
                self.levels.push(Some(carry));
            }
        } else if !carry.is_empty() {
            self.levels[target_level] = Some(carry);
        }
        self.compactions += merges;
        Ok(())
    }

    /// Consolidate all live layers into a single canonical `IndexedBatch<K, V>`.
    pub fn consolidate(&self) -> Result<IndexedBatch<K, V>> {
        let mut acc = BTreeMap::<(K, V), i128>::new();
        for batch in self.levels.iter().flatten() {
            collect_indexed_batch(batch, &mut acc)?;
        }
        build_indexed_from_wide(acc)
    }

    /// Look up all net non-zero `(V, weight)` pairs associated with `key` across live layers.
    pub fn lookup_key(&self, key: &K) -> Result<Vec<(V, i64)>> {
        let mut acc = BTreeMap::<V, i128>::new();
        for batch in self.levels.iter().flatten() {
            let mut cursor = batch.cursor();
            cursor.seek_key(key);
            if cursor.key() == Some(key) {
                while let (Some(val), Some(w)) = (cursor.value(), cursor.weight()) {
                    let sum = acc.entry(val.clone()).or_default();
                    *sum = sum
                        .checked_add(i128::from(w))
                        .ok_or(Error::WeightOverflow)?;
                    cursor.step_value();
                }
            }
        }
        let mut out = Vec::with_capacity(acc.len());
        for (val, w) in acc {
            if w != 0 {
                out.push((val, narrow_weight(w)?));
            }
        }
        Ok(out)
    }
}

/// Stateful indexed equi-join maintaining `Spine` traces for both inputs.
#[derive(Debug, Clone)]
pub struct IncrementalJoin<K, V1, V2> {
    left: Spine<K, V1>,
    right: Spine<K, V2>,
}

impl<K, V1, V2> Default for IncrementalJoin<K, V1, V2> {
    fn default() -> Self {
        Self {
            left: Spine::default(),
            right: Spine::default(),
        }
    }
}

impl<K: Ord + Clone, V1: Ord + Clone, V2: Ord + Clone> IncrementalJoin<K, V1, V2> {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn left_spine(&self) -> &Spine<K, V1> {
        &self.left
    }

    pub fn right_spine(&self) -> &Spine<K, V2> {
        &self.right
    }

    /// Advance one transaction step with `(delta_left, delta_right)` and return
    /// the exact output delta `Δ(L ⋈ R) = (ΔL ⋈ R_old) + (L_old ⋈ ΔR) + (ΔL ⋈ ΔR)`.
    ///
    /// On error (e.g., weight overflow), neither spine is modified.
    pub fn step(
        &mut self,
        delta_left: &IndexedBatch<K, V1>,
        delta_right: &IndexedBatch<K, V2>,
    ) -> Result<ZSet<(K, V1, V2)>> {
        let mut out_wide = BTreeMap::<(K, V1, V2), i128>::new();

        // Term 1: ΔL ⋈ R_old
        let mut lc = delta_left.cursor();
        while let Some(key) = lc.key() {
            let right_matches = self.right.lookup_key(key)?;
            if !right_matches.is_empty() {
                while let (Some(lv), Some(lw)) = (lc.value(), lc.weight()) {
                    for (rv, rw) in &right_matches {
                        let prod = i128::from(lw) * i128::from(*rw);
                        let entry = out_wide
                            .entry((key.clone(), lv.clone(), rv.clone()))
                            .or_default();
                        *entry = entry.checked_add(prod).ok_or(Error::WeightOverflow)?;
                    }
                    lc.step_value();
                }
            }
            lc.step_key();
        }

        // Term 2: L_old ⋈ ΔR
        let mut rc = delta_right.cursor();
        while let Some(key) = rc.key() {
            let left_matches = self.left.lookup_key(key)?;
            if !left_matches.is_empty() {
                while let (Some(rv), Some(rw)) = (rc.value(), rc.weight()) {
                    for (lv, lw) in &left_matches {
                        let prod = i128::from(*lw) * i128::from(rw);
                        let entry = out_wide
                            .entry((key.clone(), lv.clone(), rv.clone()))
                            .or_default();
                        *entry = entry.checked_add(prod).ok_or(Error::WeightOverflow)?;
                    }
                    rc.step_value();
                }
            }
            rc.step_key();
        }

        // Term 3: ΔL ⋈ ΔR (merge-join over sorted keys)
        let mut lc2 = delta_left.cursor();
        let mut rc2 = delta_right.cursor();
        while let (Some(lk), Some(rk)) = (lc2.key(), rc2.key()) {
            match lk.cmp(rk) {
                std::cmp::Ordering::Less => lc2.seek_key(rk),
                std::cmp::Ordering::Greater => rc2.seek_key(lk),
                std::cmp::Ordering::Equal => {
                    let mut left_vals = Vec::new();
                    while let (Some(lv), Some(lw)) = (lc2.value(), lc2.weight()) {
                        left_vals.push((lv.clone(), lw));
                        lc2.step_value();
                    }
                    while let (Some(rv), Some(rw)) = (rc2.value(), rc2.weight()) {
                        for (lv, lw) in &left_vals {
                            let prod = i128::from(*lw) * i128::from(rw);
                            let entry = out_wide
                                .entry((lk.clone(), lv.clone(), rv.clone()))
                                .or_default();
                            *entry = entry.checked_add(prod).ok_or(Error::WeightOverflow)?;
                        }
                        rc2.step_value();
                    }
                    lc2.step_key();
                    rc2.step_key();
                }
            }
        }

        // Materialize output delta (validates narrow_weight) before updating spines.
        let mut updates = Vec::with_capacity(out_wide.len());
        for (triple, w) in out_wide {
            if w != 0 {
                updates.push((triple, narrow_weight(w)?));
            }
        }
        let delta_out = ZSet::from_updates(updates)?;

        // Preflight right insert into a clone only if both inserts could fail;
        // commit left then right cleanly (rolling back left if right fails).
        let mut next_left = self.left.clone();
        next_left.insert_batch(delta_left.clone())?;
        self.right.insert_batch(delta_right.clone())?;
        self.left = next_left;

        Ok(delta_out)
    }
}

fn collect_indexed_batch<K: Ord + Clone, V: Ord + Clone>(
    batch: &IndexedBatch<K, V>,
    acc: &mut BTreeMap<(K, V), i128>,
) -> Result<()> {
    let mut c = batch.cursor();
    while let Some(key) = c.key() {
        while let (Some(val), Some(w)) = (c.value(), c.weight()) {
            let sum = acc.entry((key.clone(), val.clone())).or_default();
            *sum = sum
                .checked_add(i128::from(w))
                .ok_or(Error::WeightOverflow)?;
            c.step_value();
        }
        c.step_key();
    }
    Ok(())
}

fn merge_indexed_batches<K: Ord + Clone, V: Ord + Clone>(
    a: &IndexedBatch<K, V>,
    b: &IndexedBatch<K, V>,
) -> Result<IndexedBatch<K, V>> {
    let mut acc = BTreeMap::<(K, V), i128>::new();
    collect_indexed_batch(a, &mut acc)?;
    collect_indexed_batch(b, &mut acc)?;
    build_indexed_from_wide(acc)
}

fn build_indexed_from_wide<K: Ord + Clone, V: Ord + Clone>(
    acc: BTreeMap<(K, V), i128>,
) -> Result<IndexedBatch<K, V>> {
    let mut canonical = Vec::with_capacity(acc.len());
    for (pair, w) in acc {
        if w != 0 {
            canonical.push((pair, narrow_weight(w)?));
        }
    }
    Ok(IndexedBatch::from_batch(Batch::from_canonical(canonical)))
}
