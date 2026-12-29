def response_times(tasks):
    out = []
    for i, (c, t, d, j, b) in enumerate(tasks):
        w = c + b
        while w + j <= d:
            n = c + b + sum(-(-(w + jj) // tt) * cc for cc, tt, _, jj, _ in tasks[:i])
            if n == w:
                break
            w = n
        out.append(w + j if w + j <= d else None)
    return out
