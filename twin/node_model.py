"""The small model of one node (ideas.md 12.3, step 3), with the same method for every node.

History without hand-made features: each input passes through a bank of first-order exponential
filters with time constants from seconds to tens of minutes. A first-order filter bank is the
simplest orthonormal-basis model of a linear system's memory (Laguerre and Kautz models: Wahlberg,
"System identification using Laguerre models", IEEE Trans. Automatic Control 36(5), 1991). The
network then maps the present inputs and their filtered history to the node's outputs. Nothing in
it is specific to one machine type: a new node gives its input and output signal names only.

The network: a linear map plus a small multilayer perceptron (tanh) on the same features,
y = L x + MLP(x), trained in two stages. First L by ridge least squares, then the MLP on what L
leaves (Adam on the mean squared error of the standardized outputs, early stopping on a
validation split, fixed seed). The linear part carries the near-linear relations (an outlet
temperature that follows its inlet), so the model extends them past the range of its training
data. A tanh network alone saturates there, and one trained jointly with L takes part of the
linear relation and saturates with it.

Coverage: the model keeps the range of every feature in its training data. `coverage()` gives the
share of samples whose features stay inside that range (with a margin). Outside it the residual
means "the model does not know", not "fault" (ideas.md 12.7, cold start).

Gaps: a missing input sample holds the last good value in the filters, and the node does not judge the
samples of the gap and of the recovery after it (`fill_gaps`, `gap_ok`).

Prediction = value, residual = measured - predicted. The model never feeds its own outputs back
(an output-error structure on the inputs only), so a fault cannot hide in the model's memory of
the faulty output.
"""
import json
import os

import numpy as np

DEFAULT_TAUS = (5.0, 30.0, 120.0, 600.0, 1800.0)
CONST_SCALE = os.environ.get("VISR_CONST_SCALE", "1") != "0"     # a constant feature gets the scale 1 (fit)


class FilterBank:
    """First-order filters y' = (u - y) / tau for every input and every tau. Exact discrete step
    for a sample time dt with the input held over the step."""

    def __init__(self, n_in, taus=DEFAULT_TAUS):
        self.taus = np.asarray(taus, dtype=float)
        self.n_in = n_in
        self.state = None

    def reset(self, u0):
        self.state = np.repeat(np.asarray(u0, dtype=float)[:, None], len(self.taus), axis=1)

    def step(self, u, dt):
        u = np.asarray(u, dtype=float)
        if self.state is None:
            self.reset(u)
        a = np.exp(-dt / self.taus)[None, :]
        self.state = u[:, None] + (self.state - u[:, None]) * a
        return self.state.ravel()

    def run(self, U, dt):
        """Filter a whole input series U (T x n_in). Returns T x (n_in * n_tau), columns input-major
        (input 0 at every tau, then input 1, ...), as `step` gives them.

        The same recurrence as `step` from a state reset to U[0]: y[k] = a y[k-1] + (1 - a) u[k] with
        a = exp(-dt / tau) and y[-1] = u[0]. Computed with matrix products instead of a Python loop
        over the samples (`_scan`). The result equals the sample loop to rounding, about 1e-14 of the
        signal (twin/tests/test_node_model.py). Numpy only (no scipy in forge's venv)."""
        U = np.asarray(U, dtype=float)
        T, n = U.shape
        a = np.exp(-dt / self.taus)
        y = _scan(a, (1.0 - a)[:, None, None] * U[None], np.repeat(U[:1], len(a), axis=0))
        self.state = y[:, -1, :].T.copy()                                 # n_in x n_tau, as after `step`
        return y.transpose(1, 2, 0).reshape(T, n * len(a))


SCAN_BLOCK = 32


def _scan(a, X, y0, B=SCAN_BLOCK):
    """y[k] = a y[k-1] + X[k] along axis 1, from y[-1] = y0. a: (n_tau,), X: (n_tau, T, n), y0:
    (n_tau, n). In blocks of B samples: inside a block the response from a zero start is a lower
    triangular matrix of powers of a. The states at the block ends follow the same recurrence with
    a^B, solved by the same function (so the work grows as T B, not T^2). Every weight is a power of
    a <= 1, so nothing grows."""
    nt, T, n = X.shape
    i = np.arange(min(T, B))
    d = i[:, None] - i[None, :]
    M = np.where(d[None] >= 0, a[:, None, None] ** np.maximum(d, 0)[None], 0.0)    # n_tau x B x B
    decay = a[:, None] ** (i + 1)[None]                                             # n_tau x B
    if T <= B:
        return M @ X + decay[:, :, None] * y0[:, None, :]
    nb = -(-T // B)
    Xp = np.concatenate([X, np.zeros((nt, nb * B - T, n))], axis=1).reshape(nt, nb, B, n)
    Xb = Xp.transpose(0, 2, 1, 3).reshape(nt, B, nb * n)                             # one product per tau
    loc = (M @ Xb).reshape(nt, B, nb, n).transpose(0, 2, 1, 3)                        # zero start
    ends = _scan(a ** B, loc[:, :, -1, :], y0, B)                                     # state after each block
    prev = np.concatenate([y0[:, None, :], ends[:, :-1]], axis=1)                     # state before each block
    y = loc + decay[:, None, :, None] * prev[:, :, None, :]
    return y.reshape(nt, nb * B, n)[:, :T]


def fill_gaps(U):
    """The gap rule for a missing input (2026-11-16, audit E-2). A sample of an input that is not a finite
    number (a lost poll, an instrument with no reading) takes the last good value of that input, and the
    values before the first good one take that first value. So the filters keep a finite state: before
    this rule one missing sample stayed in every filter of the input for the rest of the run, and the
    node said "do not know" from then on. Returns (the filled inputs, the samples with a missing input);
    the inputs themselves and None when nothing is missing (no copy, the same numbers)."""
    U = np.asarray(U, dtype=float)
    fin = np.isfinite(U)
    if fin.all():
        return U, None
    T = len(U)
    idx = np.where(fin, np.arange(T)[:, None], -1)
    last = np.maximum.accumulate(idx, axis=0)                 # the last good sample at or before each one
    first = np.where(fin.any(axis=0), fin.argmax(axis=0), 0)  # the first good sample of each input
    src = np.where(last >= 0, last, first[None, :])
    return np.take_along_axis(U, src, axis=0), ~fin.all(axis=1)


def gap_ok(miss, recover):
    """The samples a node can judge with a missing input in the run: not a sample of a gap, and not the
    samples after a gap while the filters still hold the value they were given in it. The recovery lasts
    as long as the gap did, at most `recover` samples (the longest filter time constant: a project
    choice, the same for every node). miss: a boolean per sample, or None (no gap: all True is not
    built, the caller skips the mask)."""
    miss = np.asarray(miss, bool)
    ok = ~miss
    edge = np.flatnonzero(np.diff(np.concatenate([[0], miss.astype(np.int8), [0]])))
    for s, e in zip(edge[::2], edge[1::2]):                   # a gap is the samples s to e - 1
        ok[e:e + min(e - s, recover)] = False
    return ok


class NodeModel:
    def __init__(self, inputs, outputs, hidden=(32, 32), taus=DEFAULT_TAUS, seed=7):
        self.inputs, self.outputs = list(inputs), list(outputs)
        self.hidden, self.taus, self.seed = tuple(hidden), tuple(taus), seed
        self.params = None
        self.norm = None

    # ------------------------------------------------------------------ features --
    def features(self, U, dt):
        U = fill_gaps(U)[0]                  # a missing input holds its last good value (the gap rule)
        fb = FilterBank(len(self.inputs), self.taus)
        return np.hstack([U, fb.run(U, dt)])

    def gap_mask(self, U, dt):
        """True where the gap rule lets the node judge a sample (`gap_ok`), one per row of U; None when
        no input is missing."""
        miss = fill_gaps(U)[1]
        return None if miss is None else gap_ok(miss, int(max(self.taus) / dt))

    # --------------------------------------------------------------------- network --
    def _init(self, n_x, n_y):
        rng = np.random.default_rng(self.seed)
        sizes = [n_x, *self.hidden, n_y]
        self.params = []
        for a, b in zip(sizes[:-1], sizes[1:]):
            self.params.append([rng.normal(0.0, np.sqrt(1.0 / a), (a, b)), np.zeros(b)])
        self.params.append([np.zeros((n_x, n_y)), np.zeros(n_y)])     # the linear path

    def _forward(self, X):
        mlp = self.params[:-1]
        acts = [X]
        h = X
        for i, (W, b) in enumerate(mlp):
            z = h @ W + b
            h = np.tanh(z) if i < len(mlp) - 1 else z
            acts.append(h)
        Wl, bl = self.params[-1]
        acts[-1] = acts[-1] + X @ Wl + bl
        return acts

    def _grads(self, X, Y):
        acts = self._forward(X)
        n = X.shape[0]
        d = 2.0 * (acts[-1] - Y) / (n * Y.shape[1])
        grads = [None] * len(self.params)
        grads[-1] = [X.T @ d, d.sum(axis=0)]
        mlp = self.params[:-1]
        for i in range(len(mlp) - 1, -1, -1):
            W, b = mlp[i]
            grads[i] = [acts[i].T @ d, d.sum(axis=0)]
            if i > 0:
                d = (d @ W.T) * (1.0 - acts[i] ** 2)
        return grads, float(np.mean((acts[-1] - Y) ** 2))

    def n_weights(self):
        return int(sum(W.size + b.size for W, b in self.params))

    # -------------------------------------------------------------------- training --
    def fit(self, U, Y, dt, epochs=200, batch=256, lr=3e-3, val_frac=0.2, patience=20, log=None):
        """U: T x n_in inputs, Y: T x n_out outputs, sampled every dt seconds. The validation
        split is the last val_frac of the series (no shuffling across it: the test is on time
        the model has not seen)."""
        X = self.features(np.asarray(U, float), dt)
        Y = np.asarray(Y, float)
        xm, xsd = X.mean(0), X.std(0)
        # A feature that is constant in the fit data (a state that the fit days never have) gets the
        # scale 1 (2026-11-16, audit E-9). With the scale 1e-9 a later value that differs by 1 entered
        # the network as 1e9, and the rounding noise of the constant column, scaled up, moved its
        # weights in training. CONST_SCALE = False gives the old scale back (to compare two scores).
        const = (xsd <= 1e-12 * np.maximum(1.0, np.abs(xm))) if CONST_SCALE else np.zeros(len(xsd), bool)
        self.norm = {"xm": xm, "xs": np.where(const, 1.0, xsd + 1e-9), "ym": Y.mean(0), "ys": Y.std(0) + 1e-9,
                     "xlo": X.min(0), "xhi": X.max(0)}
        Xn = (X - self.norm["xm"]) / self.norm["xs"]
        Yn = (Y - self.norm["ym"]) / self.norm["ys"]
        n_val = int(len(Xn) * val_frac)
        Xt, Yt, Xv, Yv = Xn[:-n_val], Yn[:-n_val], Xn[-n_val:], Yn[-n_val:]
        self._init(Xn.shape[1], Yn.shape[1])
        # stage 1: the linear path by ridge least squares on the training part
        A = np.hstack([Xt_ := Xn[:-n_val], np.ones((len(Xt_), 1))])
        lam = 1e-3 * len(A)
        sol = np.linalg.solve(A.T @ A + lam * np.eye(A.shape[1]), A.T @ Yn[:-n_val])
        self.params[-1] = [sol[:-1], sol[-1]]
        rng = np.random.default_rng(self.seed + 1)
        m = [[np.zeros_like(W), np.zeros_like(b)] for W, b in self.params]
        v = [[np.zeros_like(W), np.zeros_like(b)] for W, b in self.params]
        b1, b2, step = 0.9, 0.999, 0
        best, best_params, wait = np.inf, None, 0
        for ep in range(epochs):
            idx = rng.permutation(len(Xt))
            for k in range(0, len(idx), batch):
                j = idx[k:k + batch]
                g, _ = self._grads(Xt[j], Yt[j])
                step += 1
                for p, gg, mm, vv in zip(self.params[:-1], g[:-1], m[:-1], v[:-1]):   # stage 2: MLP only
                    for q in range(2):
                        mm[q] = b1 * mm[q] + (1 - b1) * gg[q]
                        vv[q] = b2 * vv[q] + (1 - b2) * gg[q] ** 2
                        mh = mm[q] / (1 - b1 ** step)
                        vh = vv[q] / (1 - b2 ** step)
                        p[q] = p[q] - lr * mh / (np.sqrt(vh) + 1e-8)
            val = float(np.mean((self._forward(Xv)[-1] - Yv) ** 2))
            if log:
                log(ep, val)
            if val < best - 1e-6:
                best, wait = val, 0
                best_params = [[W.copy(), b.copy()] for W, b in self.params]
            else:
                wait += 1
                if wait >= patience:
                    break
        self.params = best_params
        return best

    # ------------------------------------------------------------------ prediction --
    def predict(self, U, dt):
        return self._predict_x(self.features(np.asarray(U, float), dt))

    def _predict_x(self, X):
        return self._forward((X - self.norm["xm"]) / self.norm["xs"])[-1] * self.norm["ys"] + self.norm["ym"]

    def residuals(self, U, Y, dt):
        return np.asarray(Y, float) - self.predict(U, dt)

    def covered(self, U, dt, margin=0.10):
        """Per sample: True when every feature lies inside its training range, widened by
        `margin` of that range on each side, and the gap rule lets the node judge the sample."""
        U = np.asarray(U, float)
        cov, ok = self._covered_x(self.features(U, dt), margin), self.gap_mask(U, dt)
        return cov if ok is None else cov & ok

    def _covered_x(self, X, margin):
        span = self.norm["xhi"] - self.norm["xlo"]
        lo, hi = self.norm["xlo"] - margin * span, self.norm["xhi"] + margin * span
        return np.all((X >= lo) & (X <= hi), axis=1)

    def residuals_covered(self, U, Y, dt, margin=0.10):
        """`residuals` and `covered` from one pass of the features (the same values)."""
        U = np.asarray(U, float)
        X = self.features(U, dt)
        cov, ok = self._covered_x(X, margin), self.gap_mask(U, dt)
        return np.asarray(Y, float) - self._predict_x(X), (cov if ok is None else cov & ok)

    # --------------------------------------------------------------------- storage --
    def save(self, path):
        arrs = {f"W{i}": W for i, (W, _) in enumerate(self.params)}
        arrs.update({f"b{i}": b for i, (_, b) in enumerate(self.params)})
        arrs.update({f"n_{k}": v for k, v in self.norm.items()})
        meta = {"inputs": self.inputs, "outputs": self.outputs, "hidden": self.hidden,
                "taus": self.taus, "seed": self.seed}
        np.savez(path, meta=json.dumps(meta), **arrs)

    @classmethod
    def load(cls, path):
        z = np.load(path)
        meta = json.loads(str(z["meta"]))
        m = cls(meta["inputs"], meta["outputs"], meta["hidden"], meta["taus"], meta["seed"])
        n = len(meta["hidden"]) + 2
        m.params = [[z[f"W{i}"], z[f"b{i}"]] for i in range(n)]
        m.norm = {k: z[f"n_{k}"] for k in ("xm", "xs", "ym", "ys", "xlo", "xhi")}
        return m
