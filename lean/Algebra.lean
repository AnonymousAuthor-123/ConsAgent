import Arithmetic
set_option autoImplicit false
namespace ConsAgent
variable {p : ℕ}
abbrev Env (p : ℕ) := ℕ → ZMod p
abbrev Mon := List ℕ
abbrev Poly (p : ℕ) := List (ZMod p × Mon)
def mon (x : Env p) (m : Mon) := (m.map x).prod
def eval (x : Env p) (f : Poly p) := (f.map fun t => t.1 * mon x t.2).sum
def agree (K : ℕ → Prop) (x y : Env p) := ∀ w, K w → x w = y w
noncomputable def proj (K : ℕ → Prop) (f : Poly p) : Poly p := by
  classical
  exact f.filter (fun t => decide (¬ ∀ w ∈ t.2, K w))

theorem project_diff {K : ℕ → Prop} {x y : Env p} (h : agree K x y) (f : Poly p) :
    eval x (proj K f) - eval y (proj K f) = eval x f - eval y f := by
  classical
  induction f with
  | nil => simp [eval,proj]
  | cons t f ih =>
    unfold proj at ih ⊢
    rw [List.filter_cons]
    split
    · simp only [eval,List.map_cons,List.sum_cons] at ih ⊢
      linear_combination ih
    · rename_i e
      have s : ∀ w ∈ t.2, K w := by simpa only [decide_eq_true_eq,not_not] using e
      have m : mon x t.2 = mon y t.2 :=
        congrArg List.prod (List.map_congr_left (fun w hw => h w (s w hw)))
      simp only [eval,List.map_cons,List.sum_cons,m] at ih ⊢
      linear_combination ih

abbrev Combination (p : ℕ) := List (ZMod p × Poly p)
noncomputable def residual (K : ℕ → Prop) (rs : Combination p) (x : Env p) :=
  (rs.map fun r => r.1 * eval x (proj K r.2)).sum

theorem residual_eq {K : ℕ → Prop} {x y : Env p} (h : agree K x y)
    (rs : Combination p) (rows : ∀ r ∈ rs, eval x r.2 = 0 ∧ eval y r.2 = 0) :
    residual K rs x = residual K rs y := by
  unfold residual
  congr 1
  apply List.map_congr_left
  intro r hr
  obtain ⟨a,b⟩ := rows r hr
  have d := project_diff h r.2
  rw [a,b,sub_self] at d
  rw [sub_eq_zero.mp d]

section
variable [Fact p.Prime]
/-- The final coefficient identity is checked symbolically, independently of
    satisfiability. A singleton combination covers the ordinary row rule. -/
theorem span {K : ℕ → Prop} {x y : Env p} (h : agree K x y) (rs : Combination p)
    (rows : ∀ r ∈ rs, eval x r.2 = 0 ∧ eval y r.2 = 0)
    (q : ℕ) (a : ZMod p) (nz : a ≠ 0)
    (shape : ∀ z, residual K rs z = a * z q) : x q = y q := by
  apply mul_left_cancel₀ nz
  simpa only [shape] using residual_eq h rs rows

theorem affine {a b x y : ZMod p} (nz : a ≠ 0)
    (u : a*x+b=0) (v : a*y+b=0) : x=y :=
  mul_left_cancel₀ nz (add_right_cancel (u.trans v.symm))

theorem alias_eq {a x y : ZMod p} (nz : a ≠ 0) (row : a*x-a*y=0) : x=y :=
  mul_left_cancel₀ nz (sub_eq_zero.mp row)

theorem boolean {b : ZMod p} (row : b*b-b=0) : b=0 ∨ b=1 := by
  have h : b*(b-1)=0 := by linear_combination row
  simpa [sub_eq_zero] using mul_eq_zero.mp h

theorem zero_test {x t y a b : ZMod p} (nz : b ≠ 0)
    (row : a*(x*t)+b*(y-1)=0) (gate : x*y=0) :
    y = if x=0 then 1 else 0 := by
  by_cases e : x=0
  · rw [if_pos e]
    rw [e,zero_mul,mul_zero,zero_add] at row
    exact sub_eq_zero.mp ((mul_eq_zero.mp row).resolve_left nz)
  · rw [if_neg e]
    exact (mul_eq_zero.mp gate).resolve_left e

end

/-- Specialization inside a branch is valid only at assignments realizing
    every substituted constant. Both copies must separately satisfy this. -/
def substEnv (c : ℕ → Option (ZMod p)) (x : Env p) : Env p :=
  fun w => (c w).getD (x w)
theorem specialize (c : ℕ → Option (ZMod p)) (x : Env p)
    (ok : ∀ w v, c w = some v → x w = v) : substEnv c x = x := by
  funext w
  unfold substEnv
  cases e : c w with
  | none => rfl
  | some v => exact (ok w v e).symm

/-- Each reverse elimination adds a scaled zero row. The equality also
    allows normalization such as replacing a Boolean square by its bit. -/
inductive Recovery (x : Env p) (start : ZMod p) : ZMod p → Prop
  | base : Recovery x start start
  | step {old next : ZMod p} (prev : Recovery x start old)
      (f : Poly p) (valid : eval x f = 0) (scale : ZMod p)
      (rewriteOK : next = old + scale * eval x f) : Recovery x start next
theorem recover {x : Env p} {a b : ZMod p} (h : Recovery x a b) : a=b := by
  induction h with
  | base => rfl
  | step _ _ valid _ eq ih => simpa [valid,ih] using eq.symm

theorem recovered_pack {x y : Env p} {q : ℕ} {bs cs : List Bool}
    (a : Recovery x (x q) (bits bs : ZMod p)) (b : Recovery y (y q) (bits cs : ZMod p))
    (len : bs.length = cs.length) (small : 2^bs.length-1 < p)
    (eq : x q=y q) : bs=cs :=
  pack_inj len small ((recover a).symm.trans (eq.trans (recover b)))

/-- Bridge a scaled residual to signed integer differences. -/
def value (left : Bool) : List Limb → ℤ
  | [] => 0
  | d::ds => d.a * (if left then d.x else d.y) + value left ds
theorem diff_value (ds : List Limb) : delta ds = value true ds - value false ds := by
  induction ds with
  | nil => simp [value,delta]
  | cons d ds ih => simp [value,delta,ih]; ring

theorem split_limbs {K : ℕ → Prop} {x y : Env p} (h : agree K x y)
    (rs : Combination p) (rows : ∀ r ∈ rs, eval x r.2 = 0 ∧ eval y r.2 = 0)
    (ds : List Limb) (dom : dominant ds) (small : width ds < (p : ℤ))
    (a : (value true ds : ZMod p) = residual K rs x)
    (b : (value false ds : ZMod p) = residual K rs y) :
    ∀ d ∈ ds, d.x=d.y := by
  apply weighted_injective ds dom small
  rw [diff_value,Int.cast_sub,a,b,residual_eq h rs rows,sub_self]
end ConsAgent
