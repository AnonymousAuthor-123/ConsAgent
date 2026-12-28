import Trace
set_option autoImplicit false
namespace ConsAgent
variable {p : ℕ} [Fact p.Prime]

/-- Parsed canonical integer arrays. Well-formed wire indices and the original
    circuit identity belong to the parser/binding contract. -/
def decode (p : ℕ) (a : List ℕ) : Env p := fun i => (a[i]?.getD 0 : ℕ)
def rowOK (x : Env p) (r : Row p) : Bool :=
  decide (lc x r.a * lc x r.b = lc x r.c)
def witnessOK (C : Circuit p) (a : List ℕ) : Bool :=
  decide (a.length = C.size) && a.all (fun v => decide (v < p)) &&
  decide (a[0]? = some 1) && C.rows.all (rowOK (decode p a))
def checkPair (C : Circuit p) (a b : List ℕ) : Bool :=
  witnessOK C a && witnessOK C b &&
  C.inputs.all (fun i => decide (decode p a i = decode p b i)) &&
  C.outputs.any (fun i => decide (decode p a i ≠ decode p b i))

theorem witness_sound {C : Circuit p} {a : List ℕ} (h : witnessOK C a = true) :
    a.length = C.size ∧ (∀ v ∈ a, v < p) ∧ sat C (decode p a) := by
  simp only [witnessOK,Bool.and_eq_true,decide_eq_true_eq,List.all_eq_true] at h
  obtain ⟨⟨⟨len,range⟩,one⟩,rows⟩ := h
  refine ⟨len,range,?_,?_⟩
  · simp [decode,one]
  · intro r hr
    simpa only [rowOK,decide_eq_true_eq,holds] using rows r hr

theorem pair_sound {C : Circuit p} {a b : List ℕ} (h : checkPair C a b = true) :
    Nonunique C := by
  simp only [checkPair,Bool.and_eq_true,List.all_eq_true,List.any_eq_true,decide_eq_true_eq] at h
  obtain ⟨⟨⟨l,r⟩,inputs⟩,outputs⟩ := h
  exact ⟨decode p a,decode p b,⟨(witness_sound l).2.2,(witness_sound r).2.2,inputs⟩,outputs⟩

inductive Verdict where
  | unique | nonunique | unknown | conflict
  deriving DecidableEq, Repr
inductive Full where
  | sat | unsat | other
  deriving DecidableEq, Repr

/-- Mirrors portfolio.py. Even a full-query result is only a conflict signal. -/
def verdict (positive negative : Bool) (full : Full) : Verdict :=
  if (positive && negative) || (positive && full == .sat) || (negative && full == .unsat)
  then .conflict
  else if negative then .nonunique else if positive then .unique else .unknown

structure Report where
  positive : Bool
  negative : Bool
  full : Full
def Report.outcome (r : Report) := verdict r.positive r.negative r.full

/-- Contract of admission, stated in terms of evidence rather than verdict truth.
    The two flags are bound to the same immutable parsed circuit. -/
structure Admitted {C : Circuit p} (T : Tools C) (r : Report) : Prop where
  proof : r.positive = true → ∃ K, Trace T (root p) K ∧ ∀ w ∈ C.outputs, K w
  witness : r.negative = true → ∃ a b, checkPair C a b = true

theorem flags (r : Report) :
    (r.outcome = .unique → r.positive = true) ∧
    (r.outcome = .nonunique → r.negative = true) := by
  rcases r with ⟨a,b,c⟩
  cases a <;> cases b <;> cases c <;> decide

theorem consagent_sound {C : Circuit p} {T : Tools C} {r : Report} (h : Admitted T r) :
    (r.outcome = .unique → Unique C) ∧
    (r.outcome = .nonunique → Nonunique C ∧ ¬ Unique C) := by
  constructor
  · intro u
    obtain ⟨_,tr,cov⟩ := h.proof ((flags r).1 u)
    exact output_closure tr cov
  · intro n
    obtain ⟨_,_,ok⟩ := h.witness ((flags r).2 n)
    exact ⟨pair_sound ok,(opposite C).mp (pair_sound ok)⟩

/-- History includes any randomness, tool feedback, schedule and model output.
    Only the admission process has a contract. No assumption on the policy. -/
theorem policy_sound {C : Circuit p} {T : Tools C} {History Proposal : Type}
    (admitReport : Proposal → Report) (checked : ∀ a, Admitted T (admitReport a))
    (policy : History → Proposal) (hist : History) :
    ((admitReport (policy hist)).outcome = .unique → Unique C) ∧
    ((admitReport (policy hist)).outcome = .nonunique → Nonunique C ∧ ¬ Unique C) :=
  consagent_sound (checked (policy hist))

theorem no_opposite_answers {C : Circuit p} {T U : Tools C} {r s : Report}
    (a : Admitted T r) (b : Admitted U s) (yes : r.outcome = .unique)
    (no : s.outcome = .nonunique) : False :=
  ((consagent_sound b).2 no).2 ((consagent_sound a).1 yes)
end ConsAgent
