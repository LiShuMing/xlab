/-!
Unified zero-dependency Mini-WAL MVCC Key-Value Store formal model in Lean 4:
models append-only `put`/`del` WAL logs, MVCC snapshot lookup `lookupAt`,
and compaction `compact`, with a machine-checked proof (`compact_preserves_lookup`)
that compaction preserves every key's lookup result for all logs and keys.
-/

set_option autoImplicit false

namespace Xlab.WalKv

/-- A single WAL mutation operation. -/
inductive WalOp where
  | put (key : String) (val : String)
  | del (key : String)
  deriving Repr, DecidableEq

/-- Lookup on a newest-first WAL log (head is the most recent record). -/
def lookupNewest : List WalOp → String → Option String
  | [], _ => none
  | .put k' v :: rest, k => if k = k' then some v else lookupNewest rest k
  | .del k' :: rest, k => if k = k' then none else lookupNewest rest k

/-- Lookup on an oldest-first append-only WAL log. -/
def lookup (log : List WalOp) (k : String) : Option String :=
  lookupNewest log.reverse k

/-- MVCC snapshot read: evaluates only the first `snap` records of an oldest-first log. -/
def lookupAt (log : List WalOp) (snap : Nat) (k : String) : Option String :=
  lookup (log.take snap) k

/-- Compacts a newest-first log by keeping only the first live `put` for each unseen key
and dropping overwritten entries and tombstones. -/
def compactNewest (seen : List String) : List WalOp → List WalOp
  | [] => []
  | .put k v :: rest =>
      if k ∈ seen then compactNewest seen rest
      else .put k v :: compactNewest (k :: seen) rest
  | .del k :: rest =>
      if k ∈ seen then compactNewest seen rest
      else compactNewest (k :: seen) rest

/-- Compacts an oldest-first WAL log into an equivalent minimal oldest-first log. -/
def compact (log : List WalOp) : List WalOp :=
  (compactNewest [] log.reverse).reverse

/-- Once `k` is in `seen`, `compactNewest` never emits any record for `k`. -/
theorem lookupNewest_compactNewest_of_mem
    (seen : List String) (log : List WalOp) (k : String) (h : k ∈ seen) :
    lookupNewest (compactNewest seen log) k = none := by
  induction log generalizing seen with
  | nil => rfl
  | cons op rest ih =>
      cases op with
      | put k' v =>
          by_cases hmem : k' ∈ seen
          · simp [compactNewest, hmem, ih seen h]
          · have hne : k ≠ k' := fun heq => hmem (heq ▸ h)
            have hmem2 : k ∈ k' :: seen := List.mem_cons_of_mem k' h
            simp [compactNewest, hmem, lookupNewest, hne, ih (k' :: seen) hmem2]
      | del k' =>
          by_cases hmem : k' ∈ seen
          · simp [compactNewest, hmem, ih seen h]
          · have hmem2 : k ∈ k' :: seen := List.mem_cons_of_mem k' h
            simp [compactNewest, hmem, ih (k' :: seen) hmem2]

/-- Core invariant: for any key not yet in `seen`, compaction preserves `lookupNewest`. -/
theorem lookupNewest_compactNewest_of_not_mem
    (seen : List String) (log : List WalOp) (k : String) (h : k ∉ seen) :
    lookupNewest (compactNewest seen log) k = lookupNewest log k := by
  induction log generalizing seen with
  | nil => rfl
  | cons op rest ih =>
      cases op with
      | put k' v =>
          by_cases heq : k = k'
          · subst heq
            simp [compactNewest, h, lookupNewest]
          · by_cases hmem : k' ∈ seen
            · simp [compactNewest, hmem, lookupNewest, heq, ih seen h]
            · have hnot : k ∉ k' :: seen := by
                simp [heq, h]
              simp [compactNewest, hmem, lookupNewest, heq, ih (k' :: seen) hnot]
      | del k' =>
          by_cases heq : k = k'
          · subst heq
            have hmem_new : k ∈ k :: seen := List.mem_cons_self
            simp [compactNewest, h, lookupNewest,
              lookupNewest_compactNewest_of_mem (k :: seen) rest k hmem_new]
          · by_cases hmem : k' ∈ seen
            · simp [compactNewest, hmem, lookupNewest, heq, ih seen h]
            · have hnot : k ∉ k' :: seen := by
                simp [heq, h]
              simp [compactNewest, hmem, lookupNewest, heq, ih (k' :: seen) hnot]

/-- Main theorem: for ALL WAL logs and ALL keys, compaction preserves lookup semantics. -/
theorem compact_preserves_lookup (log : List WalOp) (k : String) :
    lookup (compact log) k = lookup log k := by
  unfold lookup compact
  rw [List.reverse_reverse]
  exact lookupNewest_compactNewest_of_not_mem [] log.reverse k (by simp)

/-- Canonical golden scenario matching Go / Rust / Python / TS / Java / C++ / OCaml. -/
def goldenLog : List WalOp :=
  [ .put "user:1" "alice"
  , .put "user:2" "bob"
  , .put "user:1" "alice-v2"
  , .del "user:2"
  ]

end Xlab.WalKv
