import Algebra
set_option autoImplicit false
namespace ConsAgent
variable {p : ℕ}

/-- Local evidence after replay of raw rows in the current pair context.
    All equations here are premises on rows, coefficients or representations.
    No constructor accepts a proposed equality merely because a model says so. -/
inductive Local (K : ℕ → Prop) (x y : Env p) (q : ℕ) : Prop where
  | linear (rs : Combination p)
      (rows : ∀ r ∈ rs, eval x r.2 = 0 ∧ eval y r.2 = 0)
      (a : ZMod p) (nz : a ≠ 0) (shape : ∀ z, residual K rs z = a*z q)
  | fixed (v : ZMod p) (a : x q = v) (b : y q = v)
  | aliasWire (w : ℕ) (known : K w) (a : x q = x w) (b : y q = y w)
  | fifth (w : ℕ) (known : K w) (cop : Nat.Coprime 5 (p-1))
      (t v u r : ZMod p) (a : t=x q*x q) (b : v=t*t) (c : x w=x q*v)
      (d : u=y q*y q) (e : r=u*u) (f : y w=y q*r)
  | zeroTest (w : ℕ) (known : K w) (t u a b : ZMod p) (nz : b ≠ 0)
      (r : a*(x w*t)+b*(x q-1)=0) (s : x w*x q=0)
      (r' : a*(y w*u)+b*(y q-1)=0) (s' : y w*y q=0)
  | limbs (rs : Combination p) (rows : ∀ r ∈ rs, eval x r.2=0 ∧ eval y r.2=0)
      (ds : List Limb) (dom : dominant ds) (small : width ds < (p : ℤ))
      (a : (value true ds : ZMod p) = residual K rs x)
      (b : (value false ds : ZMod p) = residual K rs y)
      (d : Limb) (member : d ∈ ds) (u : x q = d.x) (v : y q = d.y)
  | unpack (w : ℕ) (known : K w) (bs cs : List Bool)
      (a : Recovery x (x w) (bits bs : ZMod p)) (b : Recovery y (y w) (bits cs : ZMod p))
      (len : bs.length = cs.length) (small : 2^bs.length-1 < p)
      (readBit : List Bool → ZMod p) (u : x q = readBit bs) (v : y q = readBit cs)
  | strict (w : ℕ) (known : K w) (bs cs : List Bool)
      (a : x w = bits bs) (b : y w = bits cs)
      (len : bs.length = cs.length) (g : Guard p (bits bs)) (h : Guard p (bits cs))
      (readDigits : List Bool → ZMod p) (u : x q = readDigits bs) (v : y q = readDigits cs)
  | forward (ws : List ℕ) (known : ∀ w ∈ ws, K w) (f : List (ZMod p) → ZMod p)
      (u : x q = f (ws.map x)) (v : y q = f (ws.map y))
  | mag (m n B : ℕ) (s r : Bool) (t : ZMod p)
      (a : m ≤ B) (b : n ≤ B) (small : 2*B < p)
      (u : (m : ZMod p) = signed s t) (v : (n : ZMod p) = signed r t)
      (left : x q = m) (right : y q = n)

theorem local_sound [Fact p.Prime] {K : ℕ → Prop} {x y : Env p} {q : ℕ}
    (h : agree K x y) (step : Local K x y q) : x q = y q := by
  cases step with
  | linear rs rows a nz shape => exact span h rs rows q a nz shape
  | fixed _ a b => exact a.trans b.symm
  | aliasWire w k a b => exact a.trans ((h w k).trans b.symm)
  | fifth w k cop _ _ _ _ a b c d e f =>
    exact power_chain cop a b c d e ((h w k).trans f)
  | zeroTest w k _ _ _ _ nz r s u v =>
    rw [zero_test nz r s,zero_test nz u v,h w k]
  | limbs rs rows ds dom small a b d mem u v =>
    rw [u,v,split_limbs h rs rows ds dom small a b d mem]
  | unpack w k _ _ a b len small _ u v =>
    rw [u,v,recovered_pack a b len small (h w k)]
  | strict w k _ _ a b len g j _ u v =>
    rw [u,v,canonical_inj len g j (a.symm.trans ((h w k).trans b))]
  | forward ws ks _ u v =>
    have e : ws.map x = ws.map y := List.map_congr_left (fun w hw => h w (ks w hw))
    rw [u,v,e]
  | mag _ _ _ _ _ _ a b small u v l r =>
    rw [l,r,(magnitude a b small u v).1]

/-- A row with a nonzero magnitude coefficient and opposite residuals
    at the two Boolean values yields the signed expression used above. -/
theorem signed_row [Fact p.Prime] {a m t : ZMod p} (nz : a ≠ 0) (s : Bool)
    (row : a*m + (if s then -t else t) = 0) :
    m = signed s (-t/a) := by
  cases s <;> simp [signed] at row ⊢
  · apply (eq_div_iff nz).mpr
    linear_combination row
  · field_simp
    linear_combination row

/-- A local zero constraint with a nonzero multiplier determines its tile.
    The replay checks the right candidate for all four Boolean inputs. -/
theorem tile_lookup [Fact p.Prime] (a w : ZMod p) (f g : Bool → Bool → ZMod p)
    (nz : a ≠ 0) (table : ∀ i j, a * g i j + f i j = 0)
    (i j : Bool) (row : a*w + f i j = 0) : w = g i j :=
  affine nz row (table i j)
end ConsAgent
