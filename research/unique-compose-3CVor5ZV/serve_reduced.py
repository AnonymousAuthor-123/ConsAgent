"""Experimental first-turn view, using the generic row verifier."""
from residual import EquationView, expression, variables, wire
import serve


def shared_coefficient(rhs, shared):
    """Find v and A in rhs = A(shared)*v + B(shared) for exactly one open v."""
    remaining = variables(rhs) - shared
    if len(remaining) != 1:
        return None
    variable, = remaining
    coefficient = {}
    for monomial, value in rhs.items():
        if monomial.count(variable) > 1:
            return None
        if variable in monomial:
            coefficient[tuple(w for w in monomial if w != variable)] = value
    return variable, coefficient


class DifferenceView(EquationView):
    def build(self, target, known):
        context = super().build(target, known)
        shared = self.inputs | {self.rep[w] for w in known}
        focus = self.rep[target]
        for item in context["equations"]:
            row = item.get("row")
            if row is None:
                continue
            rhs = self.isolate(row, focus)
            if not rhs:
                continue
            factors = shared_coefficient(rhs, shared)
            if factors is None:
                continue
            variable, coeff = factors
            factor = expression(coeff, self.p)
            out, upstream = wire(target), wire(variable)
            sources = sorted(self.sources(row) | self.alias_ids(target))
            context["two_execution_difference"] = dict(
                convention="prime denotes the second execution with the same declared inputs",
                identity=f"{out} - {out}' = ({factor}) * ({upstream} - {upstream}')",
                original_rows=sources,
                shared_factor_wires=[wire(w) for w in sorted(variables(coeff))],
            )
            if variables(coeff):
                context["obligation"] = (
                    f"When {factor} = 0, the identity forces {out} = {out}'. "
                    f"When {factor} != 0, prove {upstream} = {upstream}' using the original rows."
                )
            else:
                context["obligation"] = f"Prove {upstream} = {upstream}' using the original rows."
            break
        return context


if __name__ == "__main__":
    serve.EquationView = DifferenceView
    serve.main()
