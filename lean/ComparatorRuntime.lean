import Mathlib.Data.ZMod.Basic
import Lean.Elab.Tactic.Omega
import Mathlib.Tactic.Ring
import Mathlib.Tactic.NormNum

namespace RuntimeComparator
def leftValue : List (Int × Int) → Int
| [] => 0
| d::ds => d.1 + 4 * leftValue ds
def rightValue : List (Int × Int) → Int
| [] => 0
| d::ds => d.2 + 4 * rightValue ds
def score : List (Int × Int) → Int
| [] => 0
| d::ds => (if d.1 < d.2 then 1 else if d.2 < d.1 then -1 else 0) + 2 * score ds
def Valid (xs : List (Int × Int)) : Prop :=
  ∀ d ∈ xs, 0 ≤ d.1 ∧ d.1 < 4 ∧ 0 ≤ d.2 ∧ d.2 < 4

theorem score_spec (xs : List (Int × Int)) (h : Valid xs) :
  (score xs < 0 ↔ rightValue xs < leftValue xs) ∧
  (score xs = 0 ↔ leftValue xs = rightValue xs) ∧
  (0 < score xs ↔ leftValue xs < rightValue xs) := by
  induction xs with
  | nil => simp [score,leftValue,rightValue]
  | cons d ds ih =>
    have hd := h d (by simp)
    have ht : Valid ds := fun e he => h e (by simp [he])
    have hi := ih ht
    simp only [score,leftValue,rightValue]
    split_ifs <;> omega

theorem score_bound (xs : List (Int × Int)) :
  -(2 : Int)^xs.length < score xs ∧ score xs < (2 : Int)^xs.length := by
  induction xs with
  | nil => simp [score]
  | cons d ds ih =>
    simp only [score,List.length_cons,pow_succ]
    split_ifs <;> omega

theorem bounded_cast_injective (p a b : Nat) (ha : a < p) (hb : b < p)
    (he : (a : ZMod p) = (b : ZMod p)) : a = b := by
  have hm := (ZMod.natCast_eq_natCast_iff' a b p).mp he
  simpa [Nat.mod_eq_of_lt ha,Nat.mod_eq_of_lt hb] using hm

theorem sign_bit (s g : Int)
    (hl : -(170141183460469231731687303715884105728 : Int) < s)
    (hu : s < 170141183460469231731687303715884105728) :
    ((g * 340282366920938463463374607431768211456 + s) /
       170141183460469231731687303715884105728) % 2 = 1 ↔ s < 0 := by
  omega

def greaterCount : List (Int × Int) → Int
| [] => 0
| d::ds => (if d.2 < d.1 then 1 else 0) + greaterCount ds
def total (m : Int) : Nat → List (Int × Int) → Int
| _, [] => 0
| i, d::ds => (if d.1 < d.2 then (2:Int)^i else
    if d.2 < d.1 then m-(2:Int)^i else 0) + total m (i+1) ds

theorem total_decomposition (m : Int) (i : Nat) (xs : List (Int × Int)) :
    total m i xs = m * greaterCount xs + (2:Int)^i * score xs := by
  induction xs generalizing i with
  | nil => simp [total,greaterCount,score]
  | cons d ds ih =>
    simp only [total,greaterCount,score,ih,pow_succ]
    split_ifs <;> first | omega | ring

theorem comparator_semantics (xs : List (Int × Int)) (h : Valid xs)
    (hn : xs.length = 127) :
    (total 340282366920938463463374607431768211456 0 xs /
      170141183460469231731687303715884105728) % 2 = 1 ↔
      rightValue xs < leftValue xs := by
  have hb := score_bound xs
  norm_num [hn] at hb
  rw [total_decomposition]
  simp only [pow_zero,one_mul]
  rw [mul_comm (340282366920938463463374607431768211456 : Int)]
  exact (sign_bit (score xs) (greaterCount xs) hb.1 hb.2).trans (score_spec xs h).1

theorem bit_from_packing (low high n : Nat) (b : Bool)
    (hl : low < 170141183460469231731687303715884105728)
    (he : n = low + 170141183460469231731687303715884105728 * (if b then 1 else 0) +
      340282366920938463463374607431768211456 * high) :
    ((n : Int) / 170141183460469231731687303715884105728) % 2 =
      (if b then 1 else 0) := by
  cases b <;> simp at * <;> omega

theorem cast_sum_zero (p a b : Nat) (h : (a : ZMod p) + (b : ZMod p) = 0) :
    (a+b) % p = 0 := by
  have he : ((a+b : Nat) : ZMod p) = ((0 : Nat) : ZMod p) := by simpa using h
  have hm := (ZMod.natCast_eq_natCast_iff' (a+b) 0 p).mp he
  simpa using hm

theorem signed_residue_unique (a b : Nat)
    (ha : a < 21888242871839275222246405745257275088548364400416034343698204186575808495617)
    (hb : b < 21888242871839275222246405745257275088548364400416034343698204186575808495617)
    (hs : (10944121435919637611123202872628637544274182200208017171849102093287904247808 < a) ↔
      (10944121435919637611123202872628637544274182200208017171849102093287904247808 < b))
    (hr : a=b ∨ (a+b)%21888242871839275222246405745257275088548364400416034343698204186575808495617=0) : a=b := by
  omega

theorem bound_comparator (p encoded ct sumTable sumBits low high : Nat)
    (xs : List (Int × Int)) (bit : Bool)
    (hv : Valid xs) (hn : xs.length = 127)
    (hleft : leftValue xs = (encoded : Int)) (hright : rightValue xs = (ct : Int))
    (htotal : (sumTable : Int) = total 340282366920938463463374607431768211456 0 xs)
    (htable : sumTable < p) (hbits : sumBits < p)
    (heq : (sumTable : ZMod p) = (sumBits : ZMod p))
    (hlow : low < 170141183460469231731687303715884105728)
    (hpack : sumBits = low + 170141183460469231731687303715884105728 * (if bit then 1 else 0) +
      340282366920938463463374607431768211456 * high) :
    bit = true ↔ ct < encoded := by
  have hs := bounded_cast_injective p sumTable sumBits htable hbits heq
  have hb := bit_from_packing low high sumBits bit hlow hpack
  have hc := comparator_semantics xs hv hn
  rw [hleft,hright,←htotal,hs] at hc
  rw [hb] at hc
  cases bit <;> simp at * <;> omega

theorem encoded_pair_unique (a b : Nat)
    (x y : ZMod 21888242871839275222246405745257275088548364400416034343698204186575808495617)
    (hx : x = a) (hy : y = b)
    (ha : a < 21888242871839275222246405745257275088548364400416034343698204186575808495617)
    (hb : b < 21888242871839275222246405745257275088548364400416034343698204186575808495617)
    (hs : (10944121435919637611123202872628637544274182200208017171849102093287904247808 < a) ↔
      (10944121435919637611123202872628637544274182200208017171849102093287904247808 < b))
    (hr : x=y ∨ x+y=0) : x=y := by
  rcases hr with h | h
  · exact h
  · have hzero := cast_sum_zero _ a b (by simpa [hx,hy] using h)
    have he := signed_residue_unique a b ha hb hs (Or.inr hzero)
    simp [hx,hy,he]
end RuntimeComparator
