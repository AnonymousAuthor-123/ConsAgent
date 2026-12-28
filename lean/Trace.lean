import Local
set_option autoImplicit false
namespace ConsAgent
variable {p : ℕ}
abbrev LC (p : ℕ) := List (ℕ × ZMod p)
structure Row (p : ℕ) where
  a : LC p
  b : LC p
  c : LC p
def lc (x : Env p) (l : LC p) := (l.map fun t => t.2 * x t.1).sum
def holds (x : Env p) (r : Row p) := lc x r.a * lc x r.b = lc x r.c
structure Circuit (p : ℕ) where
  size : ℕ
  rows : List (Row p)
  inputs : List ℕ
  outputs : List ℕ
def sat (C : Circuit p) (x : Env p) := x 0=1 ∧ ∀ r ∈ C.rows, holds x r
def pair (C : Circuit p) (x y : Env p) :=
  sat C x ∧ sat C y ∧ ∀ w ∈ C.inputs, x w=y w
def Unique (C : Circuit p) := ∀ x y, pair C x y → ∀ w ∈ C.outputs, x w=y w
def Nonunique (C : Circuit p) := ∃ x y, pair C x y ∧ ∃ w ∈ C.outputs, x w ≠ y w

theorem opposite (C : Circuit p) : Nonunique C ↔ ¬ Unique C := by
  classical
  constructor
  · rintro ⟨x,y,h,w,hw,ne⟩ u
    exact ne (u x y h w hw)
  · intro h
    by_contra n
    apply h
    intro x y k w hw
    by_contra ne
    exact n ⟨x,y,k,w,hw,ne⟩

abbrev Ctx (p : ℕ) := Env p → Env p → Prop
abbrev Known := ℕ → Prop
def Sound (C : Circuit p) (G : Ctx p) (K : Known) :=
  ∀ x y, pair C x y → G x y → agree K x y
def root (p : ℕ) : Ctx p := fun _ _ => True
def seed (C : Circuit p) : Known := fun q => q=0 ∨ q ∈ C.inputs
def add (K : Known) (q : ℕ) : Known := fun w => w=q ∨ K w
def both (G H : Ctx p) : Ctx p := fun x y => G x y ∧ H x y

/-- The only external positive wire facts. Instantiate with the precise
    elementary facts certified by the native tool or optional plugin.
    The predicate is fixed for a circuit, independent of the search policy. -/
structure Tools (C : Circuit p) where
  native : Known
  plugin : Known
  nativeOK : Sound C (root p) native
  pluginOK : Sound C (root p) plugin

/-- The semantic obligation behind an accepted UNSAT response. B may omit
    unused shared wires. SAT, timeout and a bare status string provide no proof. -/
def NoModel (S : List (Row p)) (B : Known) (q : ℕ) :=
  ¬ ∃ x y : Env p, x 0=1 ∧ y 0=1 ∧ (∀ r ∈ S, holds x r ∧ holds y r) ∧
      agree B x y ∧ x q ≠ y q

theorem slice_sound {C : Circuit p} {G : Ctx p} {K B : Known} {S : List (Row p)} {q : ℕ}
    (prior : Sound C G K) (sub : ∀ r ∈ S, r ∈ C.rows)
    (boundary : ∀ w, B w → K w) (unsat : NoModel S B q)
    {x y : Env p} (ok : pair C x y) (ctx : G x y) : x q=y q := by
  by_contra ne
  exact unsat ⟨x,y,ok.1.1,ok.2.1.1,
    fun r hr => ⟨ok.1.2 r (sub r hr),ok.2.1.2 r (sub r hr)⟩,
    fun w hw => prior x y ok ctx w (boundary w hw),ne⟩

/-- Finite accepted derivations. A contextual premise is scoped by G.
    Only join can export branch conclusions to the parent. -/
inductive Trace {C : Circuit p} (T : Tools C) : Ctx p → Known → Prop where
  | start (G) : Trace T G (seed C)
  | native (G) : Trace T G T.native
  | plugin (G) : Trace T G T.plugin
  | restrict {G H K} (prev : Trace T G K) : Trace T (both G H) K
  | assumeEq {G K} (prev : Trace T G K) (q : ℕ)
      (hyp : ∀ x y, G x y → x q=y q) : Trace T G (add K q)
  | derive {G K} (prev : Trace T G K) (q : ℕ)
      (evidence : ∀ x y, pair C x y → G x y → agree K x y → Local K x y q) :
      Trace T G (add K q)
  | slice {G K} (prev : Trace T G K) (q : ℕ) (S : List (Row p)) (B : Known)
      (sub : ∀ r ∈ S, r ∈ C.rows) (boundary : ∀ w, B w → K w)
      (unsat : NoModel S B q) : Trace T G (add K q)
  | merge {G K L} (a : Trace T G K) (b : Trace T G L) : Trace T G (fun w => K w ∨ L w)
  | weaken {G K L} (prev : Trace T G K) (sub : ∀ w, L w → K w) : Trace T G L
  | join {G K L R} (prev : Trace T G K) (A B : Ctx p)
      (cover : ∀ x y, pair C x y → G x y → agree K x y → A x y ∨ B x y)
      (left : Trace T (both G A) L) (right : Trace T (both G B) R) :
      Trace T G (fun w => K w ∨ (L w ∧ R w))

theorem extend {x y : Env p} {K : Known} {q : ℕ} (h : agree K x y)
    (e : x q=y q) : agree (add K q) x y := by
  intro w hw
  rcases hw with rfl | k
  · exact e
  · exact h w k

theorem trace_sound [Fact p.Prime] {C : Circuit p} {T : Tools C} {G K}
    (tr : Trace T G K) : Sound C G K := by
  induction tr with
  | start =>
    intro x y ok _ w hw
    rcases hw with rfl | hi
    · exact ok.1.1.trans ok.2.1.1.symm
    · exact ok.2.2 w hi
  | native => exact fun x y h _ => T.nativeOK x y h trivial
  | plugin => exact fun x y h _ => T.pluginOK x y h trivial
  | restrict _ ih => exact fun x y h g => ih x y h g.1
  | assumeEq _ _ hyp ih => exact fun x y h g => extend (ih x y h g) (hyp x y g)
  | derive _ _ ev ih =>
    intro x y h g
    have k := ih x y h g
    exact extend k (local_sound k (ev x y h g k))
  | slice _ _ _ _ sub b u ih =>
    exact fun x y h g => extend (ih x y h g) (slice_sound ih sub b u h g)
  | merge _ _ a b =>
    intro x y h g w hw
    exact hw.elim (a x y h g w) (b x y h g w)
  | weaken _ sub ih => exact fun x y h g w hw => ih x y h g w (sub w hw)
  | join _ _ _ cover _ _ ih l r =>
    intro x y h g w hw
    have k := ih x y h g
    rcases hw with known | ⟨u,v⟩
    · exact k w known
    · exact (cover x y h g k).elim (fun a => l x y h ⟨g,a⟩ w u) (fun b => r x y h ⟨g,b⟩ w v)

/-- Specialization of join to the actual sign-equality / zero-magnitude split.
    The alternatives may overlap. Both copies are constrained in the zero branch. -/
def sameWire (p w : ℕ) : Ctx p := fun x y => x w=y w
def zeroBoth (p w : ℕ) : Ctx p := fun x y => x w=0 ∧ y w=0
theorem signed_join {C : Circuit p} {T : Tools C} {G K L R} (prev : Trace T G K)
    (s m : ℕ)
    (cert : ∀ x y, pair C x y → G x y → agree K x y →
      ∃ (a b B : ℕ) (i j : Bool) (t : ZMod p),
        a ≤ B ∧ b ≤ B ∧ 2*B < p ∧ (a : ZMod p)=signed i t ∧ (b : ZMod p)=signed j t ∧
        x s=i.toNat ∧ y s=j.toNat ∧ x m=a ∧ y m=b)
    (l : Trace T (both G (sameWire p s)) L) (r : Trace T (both G (zeroBoth p m)) R) :
    Trace T G (fun w => K w ∨ (L w ∧ R w)) := by
  refine Trace.join prev _ _ ?_ l r
  intro x y h g k
  obtain ⟨a,b,B,i,j,t,u,v,small,e,f,si,sj,ma,mb⟩ := cert x y h g k
  rcases (magnitude u v small e f).2 with eq | ⟨a0,b0⟩
  · left; unfold sameWire; rw [si,sj,eq]
  · right; unfold zeroBoth; simp [ma,mb,a0,b0]

theorem output_closure [Fact p.Prime] {C : Circuit p} {T : Tools C} {K}
    (tr : Trace T (root p) K) (covered : ∀ w ∈ C.outputs, K w) : Unique C :=
  fun x y h w hw => trace_sound tr x y h trivial w (covered w hw)
end ConsAgent
