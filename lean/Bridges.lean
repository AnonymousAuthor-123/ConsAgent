import Soundness
set_option autoImplicit false
namespace ConsAgent
variable {p : ℕ}

/-- Expand A*B-C into an uncollected list of terms. Wire 0 may stay in
    the monomial because sat requires x 0 = 1. -/
def timesTerm (t : ℕ × ZMod p) (b : LC p) : Poly p :=
  b.map (fun u => (t.2*u.2,[t.1,u.1]))
def expand (r : Row p) : Poly p :=
  r.a.flatMap (fun t => timesTerm t r.b) ++ r.c.map (fun t => (-t.2,[t.1]))

theorem eval_append (x : Env p) (f g : Poly p) :
    eval x (f++g) = eval x f + eval x g := by simp [eval]
theorem eval_times (x : Env p) (t : ℕ × ZMod p) (b : LC p) :
    eval x (timesTerm t b) = (t.2*x t.1)*lc x b := by
  induction b with
  | nil => simp [timesTerm,eval,lc]
  | cons u b ih =>
    change t.2*u.2*mon x [t.1,u.1] + eval x (timesTerm t b) =
      (t.2*x t.1)*(u.2*x u.1 + lc x b)
    rw [ih]
    simp [mon]
    ring
theorem eval_expand (x : Env p) (r : Row p) :
    eval x (expand r) = lc x r.a * lc x r.b - lc x r.c := by
  have mul (a : LC p) : eval x (a.flatMap fun t => timesTerm t r.b) = lc x a * lc x r.b := by
    induction a with
    | nil => simp [lc,eval]
    | cons t a ih =>
      rw [List.flatMap_cons,eval_append,eval_times,ih]
      change _ = (t.2*x t.1 + lc x a) * lc x r.b
      ring
  have neg (c : LC p) : eval x (c.map fun t => (-t.2,[t.1])) = -lc x c := by
    induction c with
    | nil => simp [lc,eval]
    | cons t c ih =>
      change -t.2*mon x [t.1] + eval x (c.map fun u => (-u.2,[u.1])) =
        -(t.2*x t.1 + lc x c)
      rw [ih]
      simp [mon]
      ring
  rw [expand,eval_append,mul,neg,sub_eq_add_neg]

theorem original_row {C : Circuit p} {x : Env p} (h : sat C x) {r : Row p}
    (mem : r ∈ C.rows) : eval x (expand r) = 0 := by
  rw [eval_expand]
  exact sub_eq_zero.mpr (h.2 r mem)

/-- Normalization may reorder factors and collect coefficients. A normalized
    identity is required for all assignments realizing the recorded substitutions. -/
theorem normalized_row {C : Circuit p} {x : Env p} (h : sat C x) {r : Row p}
    (mem : r ∈ C.rows) (c : ℕ → Option (ZMod p)) (f : Poly p)
    (ok : ∀ w v, c w = some v → x w = v)
    (rewriteOK : ∀ z, z 0=1 → eval z f = eval (substEnv c z) (expand r)) :
    eval x f = 0 := by
  rw [rewriteOK x h.1,specialize c x ok,original_row h mem]

/-- A complete raw-row span step. The coefficient check is an identity
    on arbitrary assignments, not an implication assuming the desired result. -/
theorem raw_span {C : Circuit p} {T : Tools C} {G K} (prior : Trace T G K)
    (q : ℕ) (a : ZMod p) (nz : a ≠ 0) (rs : Combination p)
    (source : ∀ t ∈ rs, ∃ r ∈ C.rows, t.2 = expand r)
    (shape : ∀ z, residual K rs z = a*z q) : Trace T G (add K q) := by
  apply Trace.derive prior
  intro x y h _ _
  refine Local.linear rs ?_ a nz shape
  intro t ht
  obtain ⟨r,mem,e⟩ := source t ht
  rw [e]
  exact ⟨original_row h.1 mem,original_row h.2.1 mem⟩

/-- General packed bound used by bounded_split. All summands are
    nonnegative integer weights multiplied by checked Boolean digits. -/
def packNat : List (ℕ × Bool) → ℕ
  | [] => 0
  | t::ts => t.1*t.2.toNat + packNat ts
theorem packed_bound (ts : List (ℕ × Bool)) : packNat ts ≤ (ts.map Prod.fst).sum := by
  induction ts with
  | nil => simp [packNat]
  | cons t ts ih =>
    rcases t with ⟨w,b⟩
    cases b <;> simp [packNat] <;> omega

theorem bounded_limb [Fact p.Prime] (ts : List (ℕ × Bool)) (x : ZMod p)
    (row : x = packNat ts) (small : (ts.map Prod.fst).sum < p) :
    x.val ≤ (ts.map Prod.fst).sum := by
  have h := packed_bound ts
  rw [row,ZMod.val_natCast_of_lt (lt_of_le_of_lt h small)]
  exact h

/-- Extracting an individual bit from the shared integer is valid even
    when the integer is a branch-local constant. -/
theorem bit_at (bs : List Bool) (i : ℕ) :
    (bs[i]?.getD false).toNat = (bits bs / 2^i) % 2 := by
  induction bs generalizing i with
  | nil => simp [bits]
  | cons b bs ih =>
    cases i with
    | zero => cases b <;> simp [bits]
    | succ i =>
      rw [pow_succ', ← Nat.div_div_eq_div_mul]
      have e : bits (b::bs) / 2 = bits bs := by cases b <;> simp [bits]; omega
      rw [e]
      simpa using ih i

/-- From the signed-row pattern, derive the exhaustive cover itself. -/
theorem sign_cover [Fact p.Prime] {a t : ZMod p} (nz : a ≠ 0)
    {m n B : ℕ} {i j : Bool} (u : m ≤ B) (v : n ≤ B) (small : 2*B < p)
    (l : a*(m:ZMod p)+(if i then -t else t)=0)
    (r : a*(n:ZMod p)+(if j then -t else t)=0) :
    m=n ∧ (i=j ∨ (m=0 ∧ n=0)) :=
  magnitude u v small (signed_row nz i l) (signed_row nz j r)

/-- No trusted positive tool facts are required to instantiate the framework. -/
def emptyTools (C : Circuit p) : Tools C where
  native := fun _ => False
  plugin := fun _ => False
  nativeOK := fun _ _ _ _ _ h => h.elim
  pluginOK := fun _ _ _ _ _ h => h.elim

/-- Direct admission of a finite covered derivation. -/
theorem accept_unique [Fact p.Prime] {C : Circuit p} {T : Tools C} {K}
    (tr : Trace T (root p) K) (covered : ∀ w ∈ C.outputs, K w) :
    Unique C :=
  (consagent_sound (T:=T) (r:=⟨true,false,.other⟩)
    ⟨fun _ => ⟨K,tr,covered⟩, by simp⟩).1 rfl

theorem accept_nonunique [Fact p.Prime] {C : Circuit p} {a b : List ℕ}
    (h : checkPair C a b = true) : Nonunique C ∧ ¬ Unique C :=
  (consagent_sound (T:=emptyTools C) (r:=⟨false,true,.other⟩)
    ⟨by simp, fun _ => ⟨a,b,h⟩⟩).2 rfl
end ConsAgent
