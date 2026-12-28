import Bridges
set_option autoImplicit false
namespace ConsAgent.Examples
variable {p : ℕ} [Fact p.Prime]

/-- k0018, in the original wire order. The symbolic prime generalizes the
    scalar field. The raw coefficient p-1 is represented by -1. -/
def firstRow (p : ℕ) : Row p := ⟨[(2,1)],[(3,1)],[(0,1),(1,-1)]⟩
def secondRow (p : ℕ) : Row p := ⟨[(2,1)],[(1,1)],[]⟩
def isZeroCircuit (p : ℕ) : Circuit p := ⟨4,[firstRow p,secondRow p],[2],[1]⟩

theorem zero_rows {x : Env p} (h : sat (isZeroCircuit p) x) :
    1*(x 2*x 3)+1*(x 1-1)=0 ∧ x 2*x 1=0 := by
  have a := h.2 (firstRow p) (by simp [isZeroCircuit])
  have b := h.2 (secondRow p) (by simp [isZeroCircuit])
  simp [holds,firstRow,secondRow,lc,h.1] at a b
  refine ⟨?_,mul_eq_zero.mpr b⟩
  linear_combination a

theorem k0018_unique : Unique (isZeroCircuit p) := by
  let C := isZeroCircuit p
  have tr : Trace (emptyTools C) (root p) (add (seed C) 1) := by
    apply Trace.derive (Trace.start _)
    intro x y h _ _
    exact Local.zeroTest 2 (Or.inr (by simp [C,isZeroCircuit])) (x 3) (y 3) 1 1
      one_ne_zero (zero_rows h.1).1 (zero_rows h.1).2 (zero_rows h.2.1).1 (zero_rows h.2.1).2
  apply accept_unique tr
  intro w hw
  have e : w=1 := by simpa [C,isZeroCircuit] using hw
  exact Or.inl e

-- A missing second row permits a genuine pair at input 1.
local instance : Fact (Nat.Prime 13) := ⟨by decide⟩
def broken : Circuit 13 := ⟨4,[firstRow 13],[2],[1]⟩
theorem missing_row_nonunique : Nonunique broken ∧ ¬ Unique broken :=
  accept_nonunique (a:=[1,1,1,0]) (b:=[1,0,1,1]) (by decide)

/-- Input value zero is allowed. Empty input lists also have ordinary semantics. -/
def free : Circuit 13 := ⟨3,[],[2],[1]⟩
def noInputs : Circuit 13 := ⟨2,[],[],[1]⟩
theorem zero_input_value : Nonunique free ∧ ¬ Unique free :=
  accept_nonunique (a:=[1,0,0]) (b:=[1,1,0]) (by decide)
theorem empty_inputs : Nonunique noInputs ∧ ¬ Unique noInputs :=
  accept_nonunique (a:=[1,0]) (b:=[1,1]) (by decide)

-- A candidate satisfying the slice fails on the original second row.
example : checkPair (isZeroCircuit 13) [1,1,1,0] [1,0,1,1] = false := by decide
example : checkPair free [1,0,0] [1,1,1] = false := by decide -- different inputs
example : checkPair free [1,0,0] [1,0,0] = false := by decide -- same output
example : checkPair free [1,0,0] [0,1,0] = false := by decide -- wire zero
example : checkPair free [1,0,0] [1,1] = false := by decide -- truncated
example : checkPair free [1,0,0] [1,14,0] = false := by decide -- noncanonical
example : verdict true true .other = .conflict := by decide
example : verdict true false .sat = .conflict := by decide
example : verdict false true .unsat = .conflict := by decide
example : verdict false false .sat = .unknown := by decide
example : verdict false false .unsat = .unknown := by decide
-- Removing the range premise permits opposite signs with different magnitudes.
example : (6 : ZMod 13) = signed false 6 ∧ (7 : ZMod 13) = signed true 6 ∧
    (6 : ℕ) ≠ 7 := by decide
-- Removing no-wrap allows two different four-bit encodings.
example : (1 : ZMod 13) = (14 : ℕ) ∧ (1 : ℕ) ≠ 14 := by decide
-- Removing coprimality, the fifth power need not be injective.
example : (3 : ZMod 11)^5 = 1^5 ∧ (3 : ZMod 11) ≠ 1 := by decide
-- A false shared boundary makes the slice contradictory for a free output.
theorem bogus_boundary : NoModel (p:=13) [] (fun w => w=1) 1 := by
  rintro ⟨x,y,_,_,_,h,ne⟩
  exact ne (h 1 rfl)
theorem no_free_positive {K} (tr : Trace (emptyTools noInputs) (root 13) K) : ¬ K 1 := by
  intro h
  apply empty_inputs.2
  apply accept_unique tr
  simpa [noInputs] using h
end ConsAgent.Examples
