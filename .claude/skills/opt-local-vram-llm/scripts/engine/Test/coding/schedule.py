def critical_path(tasks):
    order = []; state = {}
    def visit(n):
        if n not in tasks: raise ValueError('unknown')
        if state.get(n) == 1: raise ValueError('cycle')
        if state.get(n) == 2: return
        state[n] = 1
        for d in tasks[n][1]: visit(d)
        state[n] = 2; order.append(n)
    for n in tasks: visit(n)
    ef = {}
    for n in order: ef[n] = max((ef[d] for d in tasks[n][1]), default=0) + tasks[n][0]
    total = max(ef.values(), default=0); lf = {n: total for n in tasks}
    for n in reversed(order):
        for d in tasks[n][1]: lf[d] = min(lf[d], lf[n] - tasks[n][0])
    return total, sorted(n for n in tasks if lf[n] == ef[n])
