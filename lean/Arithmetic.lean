import ComparatorRuntime
import Mathlib.FieldTheory.Finite.Basic
import Mathlib.Tactic.Linarith
import Mathlib.Tactic.FieldSimp
import Mathlib.Tactic.LinearCombination

set_option autoImplicit false
namespace ConsAgent
open RuntimeComparator
variable {p : ℕ}

/-- Most significant limb first. Signs are allowed. The range is an integer range. -/
structure Limb where
  a : ℤ
  b : ℤ
  x : ℤ
  y : ℤ
def width : List Limb → ℤ
  | [] => 0
  | d :: ds => |d.a| * d.b + width ds
def delta : List Limb → ℤ
  | [] => 0
  | d :: ds => d.a * (d.x - d.y) + delta ds
def dominant : List Limb → Prop
  | [] => True
  | d :: ds => 0 ≤ d.x ∧ d.x ≤ d.b ∧ 0 ≤ d.y ∧ d.y ≤ d.b ∧
      width ds < |d.a| ∧ dominant ds

theorem delta_bound (ds : List Limb) (h : dominant ds) : |delta ds| ≤ width ds := by
  induction ds with
  | nil => simp [delta,width]
  | cons d ds ih =>
    obtain ⟨a,b,c,e,_,t⟩ := h
    have k : |d.x-d.y| ≤ d.b := abs_le.mpr (by constructor <;> omega)
    rw [delta,width]
    apply (abs_add_le _ _).trans
    rw [abs_mul]
    exact add_le_add (mul_le_mul_of_nonneg_left k (abs_nonneg _)) (ih t)

theorem digits_equal (ds : List Limb) (h : dominant ds) (z : delta ds = 0) :
    ∀ d ∈ ds, d.x = d.y := by
  induction ds with
  | nil => simp
  | cons d ds ih =>
    obtain ⟨_,_,_,_,gt,t⟩ := h
    rw [delta] at z
    have eq : d.x = d.y := by
      by_contra ne
      have one : 1 ≤ |d.x-d.y| := by rw [le_abs]; omega
      have k := mul_le_mul_of_nonneg_left one (abs_nonneg d.a)
      rw [mul_one, ← abs_mul, show d.a*(d.x-d.y) = -delta ds by linarith, abs_neg] at k
      exact (not_le_of_gt gt) (k.trans (delta_bound ds t))
    rw [eq,sub_self,mul_zero,zero_add] at z
    intro e he
    rcases List.mem_cons.mp he with rfl | hm
    · exact eq
    · exact ih t z e hm

theorem weighted_injective (ds : List Limb) (h : dominant ds) (small : width ds < (p : ℤ))
    (same : (delta ds : ZMod p) = 0) : ∀ d ∈ ds, d.x = d.y := by
  apply digits_equal ds h
  have lt := lt_of_le_of_lt (delta_bound ds h) small
  have eq : ((delta ds).natAbs : ZMod p) = 0 := by
    rcases le_total 0 (delta ds) with a | a
    · have e : ((delta ds).natAbs : ℤ) = delta ds := by rw [Int.natCast_natAbs, abs_of_nonneg a]
      simpa only [Int.cast_natCast] using (show (((delta ds).natAbs : ℤ) : ZMod p) = 0 by rw [e,same])
    · have e : ((delta ds).natAbs : ℤ) = -delta ds := by rw [Int.natCast_natAbs, abs_of_nonpos a]
      simpa only [Int.cast_natCast] using (show (((delta ds).natAbs : ℤ) : ZMod p) = 0 by rw [e,Int.cast_neg,same,neg_zero])
  rw [← Int.natCast_natAbs] at lt
  have z := bounded_cast_injective p (delta ds).natAbs 0 (by omega) (by omega) (by simpa using eq)
  omega

def bits : List Bool → ℕ
  | [] => 0
  | b :: bs => b.toNat + 2 * bits bs

theorem bit_bound (bs : List Bool) : bits bs < 2 ^ bs.length := by
  induction bs with
  | nil => simp [bits]
  | cons b bs ih => cases b <;> simp [bits,pow_succ] <;> omega

theorem bit_inj {xs ys : List Bool} (len : xs.length = ys.length)
    (same : bits xs = bits ys) : xs = ys := by
  induction xs generalizing ys with
  | nil => simpa using len.symm
  | cons b bs ih =>
    cases ys with
    | nil => simp at len
    | cons c cs =>
      simp only [List.length_cons,Nat.succ.injEq] at len
      simp only [bits] at same
      have h : b = c ∧ bits bs = bits cs := by
        cases b <;> cases c <;> simp at * <;> omega
      rw [h.1,ih len h.2]

theorem pack_inj {xs ys : List Bool} (len : xs.length = ys.length)
    (small : 2 ^ xs.length - 1 < p) (same : (bits xs : ZMod p) = bits ys) : xs = ys := by
  have a := bit_bound xs
  have b := bit_bound ys
  rw [← len] at b
  exact bit_inj len (bounded_cast_injective p _ _ (by omega) (by omega) same)

/-- Actual comparator guard. The replayed Boolean truth tables give total,
    the accumulator pack supplies low/high and the zero bit at position 127. -/
structure Guard (p n : ℕ) where
  tiles : List (ℤ × ℤ)
  table : ℕ
  acc : ℕ
  low : ℕ
  high : ℕ
  valid : Valid tiles
  size : tiles.length = 127
  lhs : leftValue tiles = n
  rhs : rightValue tiles = ((p-1 : ℕ) : ℤ)
  sum : (table : ℤ) = total (2^128) 0 tiles
  big : 2^135 < p
  accBound : acc < 2^135
  equal : (table : ZMod p) = acc
  lowBound : low < 2^127
  zeroBit : acc = low + 2^128 * high

theorem tile_bound (i : ℕ) (xs : List (ℤ × ℤ)) (sz : i + xs.length ≤ 127) :
    total (2^128) i xs ≤ (xs.length : ℤ) * 2^128 := by
  induction xs generalizing i with
  | nil => simp [total]
  | cons d ds ih =>
    simp only [List.length_cons] at sz
    have h := ih (i+1) (by omega)
    have a : (2:ℤ)^i ≤ 2^128 := pow_le_pow_right₀ (by decide) (by omega)
    have b : 0 ≤ (2:ℤ)^i := by positivity
    simp only [total,List.length_cons,Nat.cast_add,Nat.cast_one]
    split_ifs <;> linarith

theorem canonical_bound {n : ℕ} (g : Guard p n) : n < p := by
  have h := tile_bound 0 g.tiles (by rw [g.size])
  rw [← g.sum,g.size] at h
  norm_num at h
  have st : g.table < p := by have := g.big; norm_num at this; omega
  have b := bound_comparator p n (p-1) g.table g.acc g.low g.high g.tiles false
    g.valid g.size g.lhs g.rhs g.sum st (g.accBound.trans g.big) g.equal g.lowBound
    (by simpa using g.zeroBit)
  have hp := g.big
  have hn : ¬ p-1 < n := fun h' => Bool.false_ne_true (b.mpr h')
  omega

theorem canonical_inj {xs ys : List Bool} (len : xs.length = ys.length)
    (a : Guard p (bits xs)) (b : Guard p (bits ys))
    (same : (bits xs : ZMod p) = bits ys) : xs = ys :=
  bit_inj len (bounded_cast_injective p _ _ (canonical_bound a) (canonical_bound b) same)

/-- A sign change forces both bounded representatives to be zero.
    t may be any shared polynomial, including zero. -/
def signed (s : Bool) (t : ZMod p) := if s then -t else t
theorem magnitude {m n B : ℕ} {s r : Bool} {t : ZMod p}
    (a : m ≤ B) (b : n ≤ B) (small : 2*B < p)
    (u : (m : ZMod p) = signed s t) (v : (n : ZMod p) = signed r t) :
    m = n ∧ (s = r ∨ (m = 0 ∧ n = 0)) := by
  by_cases e : s = r
  · subst r
    exact ⟨bounded_cast_injective p _ _ (by omega) (by omega) (u.trans v.symm), Or.inl rfl⟩
  have z : (m : ZMod p) + n = 0 := by
    rw [u,v]
    cases s <;> cases r <;> simp_all [signed]
  have k := cast_sum_zero p m n z
  rw [Nat.mod_eq_of_lt (by omega : m+n < p)] at k
  omega


variable [Fact p.Prime]
theorem power_inj {d : ℕ} (pos : d ≠ 0) (cop : d.Coprime (p-1))
    {x y : ZMod p} (h : x^d = y^d) : x = y := by
  by_cases a : x = 0
  · subst x
    by_contra b
    exact pow_ne_zero d (Ne.symm b) (h.symm.trans (zero_pow pos))
  by_cases b : y = 0
  · exact False.elim (pow_ne_zero d a (by rw [h,b,zero_pow pos]))
  have k : (Nat.card (ZMod p)ˣ).Coprime d := by
    rw [Nat.card_eq_fintype_card,ZMod.card_units]
    exact cop.symm
  have eq : Units.mk0 x a = Units.mk0 y b := by
    apply (powCoprime k).injective
    rw [powCoprime_apply,powCoprime_apply]
    apply Units.ext
    simpa using h
  exact congrArg Units.val eq

theorem power_chain (cop : Nat.Coprime 5 (p-1)) {x t v z y u w : ZMod p}
    (a : t=x*x) (b : v=t*t) (c : z=x*v)
    (e : u=y*y) (f : w=u*u) (g : z=y*w) : x=y := by
  apply power_inj (by decide : 5 ≠ 0) cop
  rw [a] at b
  rw [e] at f
  rw [b] at c
  rw [f] at g
  calc x^5 = x*(x*x*(x*x)) := by ring
       _ = y*(y*y*(y*y)) := c.symm.trans g
       _ = y^5 := by ring

def scalar : ℕ := 21888242871839275222246405745257275088548364400416034343698204186575808495617
theorem scalar_coprime : Nat.Coprime 5 (scalar-1) := by decide
end ConsAgent
