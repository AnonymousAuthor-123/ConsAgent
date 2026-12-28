import Bridges
set_option autoImplicit false
namespace ConsAgent
variable {p : ℕ}

/-- Reusable inverse propagation, with the domain check explicit. -/
theorem inverse_on {A B : Type} {D : A → Prop} {f : A → B}
    (inj : ∀ a b, D a → D b → f a = f b → a = b)
    {a b : A} (da : D a) (db : D b) (eq : f a = f b) : a = b :=
  inj a b da db eq

/-- Worked composition. The decoded raw relations for each satisfying execution
    give a Boolean sign, a bounded signed magnitude, and q = sign * magnitude.
    At zero, sign can be free. The proof does not require it globally shared. -/
def SignedRows (C : Circuit p) (w s m q B : ℕ) : Prop :=
  ∀ x, sat C x → ∃ (i : Bool) (n : ℕ), n ≤ B ∧ x s=i.toNat ∧ x m=n ∧
    (n : ZMod p) = signed i (x w) ∧ x q = x s * x m

theorem signed_composition {C : Circuit p} {T : Tools C} {G K}
    (prior : Trace T G K) {w s m q B : ℕ} (known : K w) (small : 2*B < p)
    (rows : SignedRows C w s m q B) : Trace T G (add K q) := by
  have mag : Trace T G (add K m) := by
    apply Trace.derive prior
    intro x y h _ k
    obtain ⟨i,a,u,_,ma,e,_⟩ := rows x h.1
    obtain ⟨j,b,v,_,mb,f,_⟩ := rows y h.2.1
    rw [← k w known] at f
    exact Local.mag a b B i j (x w) u v small e f ma mb
  have l : Trace T (both G (sameWire p s)) (add (add (add K m) s) q) := by
    apply Trace.derive (Trace.assumeEq (Trace.restrict mag) s (fun _ _ g => g.2))
    intro x y h _ _
    obtain ⟨_,_,_,_,_,_,a⟩ := rows x h.1
    obtain ⟨_,_,_,_,_,_,b⟩ := rows y h.2.1
    refine Local.forward [s,m] ?_ (fun z => z[0]?.getD 0 * z[1]?.getD 0) (by simpa using a) (by simpa using b)
    intro v hv
    simp at hv
    rcases hv with rfl | rfl
    · exact Or.inl rfl
    · exact Or.inr (Or.inl rfl)
  have r : Trace T (both G (zeroBoth p m)) (add (add K m) q) := by
    apply Trace.derive (Trace.restrict mag)
    intro x y h ctx _
    obtain ⟨_,_,_,_,_,_,a⟩ := rows x h.1
    obtain ⟨_,_,_,_,_,_,b⟩ := rows y h.2.1
    exact Local.fixed 0 (by rw [a,ctx.2.1,mul_zero]) (by rw [b,ctx.2.2,mul_zero])
  have cover : ∀ x y, pair C x y → G x y → agree (add K m) x y →
      ∃ (a b D : ℕ) (i j : Bool) (t : ZMod p),
        a ≤ D ∧ b ≤ D ∧ 2*D < p ∧ (a : ZMod p)=signed i t ∧ (b : ZMod p)=signed j t ∧
        x s=i.toNat ∧ y s=j.toNat ∧ x m=a ∧ y m=b := by
    intro x y h _ k
    obtain ⟨i,a,u,si,ma,e,_⟩ := rows x h.1
    obtain ⟨j,b,v,sj,mb,f,_⟩ := rows y h.2.1
    rw [← k w (Or.inr known)] at f
    exact ⟨a,b,B,i,j,x w,u,v,small,e,f,si,sj,ma,mb⟩
  apply Trace.weaken (signed_join mag s m cover l r)
  intro v hv
  rcases hv with eq | old
  · exact Or.inr ⟨Or.inl eq,Or.inl eq⟩
  · exact Or.inl (Or.inr old)

/-- This corollary requires no native or plugin facts. -/
theorem signed_output [Fact p.Prime] {C : Circuit p} {w s m q B : ℕ}
    (input : w ∈ C.inputs) (small : 2*B < p) (rows : SignedRows C w s m q B)
    (out : C.outputs = [q]) : Unique C := by
  have t : Trace (emptyTools C) (root p) (seed C) := Trace.start _
  apply accept_unique (signed_composition t (Or.inr input) small rows)
  intro v hv
  exact Or.inl (by simpa [out] using hv)
end ConsAgent
