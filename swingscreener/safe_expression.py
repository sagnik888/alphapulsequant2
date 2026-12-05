"""Small, resource-bounded numpy expression evaluator; NEVER compiles/executes Python text.
This is a deliberately restricted DSL, not a Pine Script runtime. Reject unsupported syntax.
"""
import ast
import math
import operator
import numpy as np


def _safe_div(a, b):
    a_arr = np.asarray(a, dtype=float) if not np.isscalar(a) else a
    b_arr = np.asarray(b, dtype=float) if not np.isscalar(b) else b
    if np.isscalar(a_arr) and np.isscalar(b_arr):
        return float(a_arr) / float(b_arr) if (b_arr != 0 and math.isfinite(b_arr)) else float("nan")
    a_b, b_b = np.broadcast_arrays(np.asarray(a_arr, dtype=float), np.asarray(b_arr, dtype=float))
    valid = np.isfinite(b_b) & (b_b != 0)
    return np.divide(a_b, b_b, out=np.full_like(a_b, np.nan, dtype=float), where=valid)


def _safe_mod(a, b):
    a_arr = np.asarray(a, dtype=float) if not np.isscalar(a) else a
    b_arr = np.asarray(b, dtype=float) if not np.isscalar(b) else b
    if np.isscalar(a_arr) and np.isscalar(b_arr):
        return float(a_arr) % float(b_arr) if (b_arr != 0 and math.isfinite(b_arr)) else float("nan")
    a_b, b_b = np.broadcast_arrays(np.asarray(a_arr, dtype=float), np.asarray(b_arr, dtype=float))
    valid = np.isfinite(b_b) & (b_b != 0)
    return np.mod(a_b, b_b, out=np.full_like(a_b, np.nan, dtype=float), where=valid)


_BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: _safe_div,
    ast.Mod: _safe_mod,
}
_COMPARATORS = {
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}


def safe_expression(expr: str, variables: dict, n: int):
    if len(expr) > 2048 or n <= 0 or n > 10000:
        raise ValueError("Expression/series length limit exceeded")
    tree = ast.parse(expr, mode="eval")
    nodes = list(ast.walk(tree))
    if len(nodes) > 128:
        raise ValueError("Expression complexity limit exceeded")

    def calc(node):
        if isinstance(node, ast.Constant):
            if type(node.value) not in (float, int, bool):
                raise ValueError("Only numeric/boolean constants supported")
            if isinstance(node.value, (int, float)) and (not math.isfinite(node.value) or abs(node.value) > 1e9):
                raise ValueError("Numeric constant out of range")
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in variables:
                raise ValueError("Undefined series or variable: " + node.id)
            return variables[node.id]
        if isinstance(node, ast.UnaryOp):
            x = calc(node.operand)
            if isinstance(node.op, ast.UAdd):
                return +x
            if isinstance(node.op, ast.USub):
                return -x
            if isinstance(node.op, (ast.Not, ast.Invert)):
                return np.logical_not(x)
            raise ValueError("Unsupported unary operator")
        if isinstance(node, ast.BinOp):
            fn = _BINARY.get(type(node.op))
            if not fn:
                raise ValueError("Unsupported binary operator")
            return fn(calc(node.left), calc(node.right))
        if isinstance(node, ast.BoolOp):
            vals = [calc(x) for x in node.values]
            f = np.logical_and if isinstance(node.op, ast.And) else np.logical_or
            if not isinstance(node.op, (ast.And, ast.Or)):
                raise ValueError("Unsupported boolean operator")
            result = vals[0]
            for v in vals[1:]:
                result = f(result, v)
            return result
        if isinstance(node, ast.Compare):
            left = calc(node.left)
            result = True
            for op, right_node in zip(node.ops, node.comparators):
                fn = _COMPARATORS.get(type(op))
                if not fn:
                    raise ValueError("Unsupported comparison")
                right = calc(right_node)
                result = np.logical_and(result, fn(left, right))
                left = right
            return result
        if isinstance(node, ast.IfExp):
            return np.where(calc(node.test), calc(node.body), calc(node.orelse))
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.keywords:
                raise ValueError("Attribute calls/keyword args not supported")
            fun = node.func.id
            vals = [calc(x) for x in node.args]
            if fun == "abs" and len(vals) == 1:
                return np.abs(vals[0])
            if fun == "sqrt" and len(vals) == 1:
                arr = np.asarray(vals[0], dtype=float)
                return np.sqrt(np.where(arr>=0, arr, np.nan))
            if fun == "log" and len(vals) == 1:
                arr = np.asarray(vals[0], dtype=float)
                return np.log(np.where(arr>0, arr, np.nan))
            if fun == "round" and len(vals) in (1, 2):
                decimals = int(vals[1]) if len(vals) == 2 and np.isscalar(vals[1]) else 0
                if not -8 <= decimals <= 8:
                    raise ValueError("round precision must be between -8 and 8")
                return np.round(vals[0], decimals)
            if fun == "floor" and len(vals) == 1:
                return np.floor(vals[0])
            if fun == "ceil" and len(vals) == 1:
                return np.ceil(vals[0])
            if fun == "nz" and len(vals) in (1, 2):
                replacement = vals[1] if len(vals) == 2 else 0.0
                arr = np.asarray(vals[0], dtype=float)
                return np.where(np.isfinite(arr), arr, replacement)
            if fun in ("min", "max") and len(vals) >= 2:
                op = np.minimum if fun == "min" else np.maximum
                result = vals[0]
                for v in vals[1:]:
                    result = op(result, v)
                return result
            raise ValueError("Unsupported function: " + fun)
        raise ValueError("Unsupported syntax: " + type(node).__name__)

    value = calc(tree.body)
    if np.isscalar(value):
        value = np.full(n, value)
    a = np.asarray(value)
    if a.ndim != 1 or len(a) != n or a.dtype.kind not in ("i", "u", "f", "b"):
        raise ValueError("Expression must return one numeric/boolean value per bar")
    # Undefined financial arithmetic remains missing (NaN), not +/-infinity.
    if a.dtype.kind == "f":
        a = np.where(np.isfinite(a), a, np.nan)
    return a
