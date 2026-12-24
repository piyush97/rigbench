import re

def eval_rpn(tokens):
    if not tokens:
        raise ValueError("empty")
    stack = []
    for tok in tokens:
        if re.fullmatch(r"-?\d+", tok):
            stack.append(int(tok))
        elif tok in ("+", "-", "*", "/", "%", "**"):
            if len(stack) < 2:
                raise ValueError("too few operands")
            b, a = stack.pop(), stack.pop()
            if tok == "+": stack.append(a + b)
            elif tok == "-": stack.append(a - b)
            elif tok == "*": stack.append(a * b)
            elif tok == "/":
                if b == 0: raise ZeroDivisionError("division by zero")
                stack.append(a / b)
            elif tok == "%":
                if b == 0: raise ZeroDivisionError("modulo by zero")
                stack.append(a % b)
            else: stack.append(a ** b)
        else:
            raise ValueError(f"unknown token: {tok!r}")
    if len(stack) != 1:
        raise ValueError("leftover operands")
    return stack[0]
