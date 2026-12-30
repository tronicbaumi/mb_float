"""
test_ai_speed.py -- neural speed controller (ai_speed.py = fw_template/mcf_ai_speed.c): gradient, repeatable training,
comparison with the PI from 0.3 to 5 times the inertia, estimator, cache; export + build of the generated project.

    python test_ai_speed.py [--nobuild]
"""
import dataclasses
import os
import shutil
import sys
import tempfile

import numpy as np

import ai_speed as ai
import fw_export
import mplab_project

ok = True


def check(cond, text):
    global ok
    print(("ok    " if cond else "FAIL  ") + text)
    ok = ok and bool(cond)


def main():
    p = ai.Plant()
    net = ai.Net(seed=3)
    ep = ai._episodes(p, np.random.default_rng(0), 8, 200)
    _c, g = ai.rollout_grad(net, p, ep)
    worst = 0.0
    for k in (0, 9, 33, 50, 97, ai.Net.N - 1):
        h = 1e-6
        net.w[k] += h
        hi = ai.rollout_grad(net, p, ep)[0]
        net.w[k] -= 2 * h
        lo = ai.rollout_grad(net, p, ep)[0]
        net.w[k] += h
        worst = max(worst, abs((hi - lo) / (2 * h) - g[k]) / max(abs(g[k]), 1e-6))
    check(worst < 1e-3, f"gradient through the loop agrees with finite differences ({worst:.1e})")
    x = np.array([[0.0, 0.0, 0.0, 0.7]])
    check(float(net.step(x)[0][0]) == 0.0, "nothing happening: the network output is exactly zero")

    a, b = ai.train(p, iters=30), ai.train(p, iters=30)
    check(np.array_equal(a.w, b.w), "training is repeatable")

    tmp = tempfile.mkdtemp(prefix="ai_")
    try:
        cache = os.path.join(tmp, "cache.json")
        res = ai.train_cached(p, cache=cache)
        print(ai.report(res["rows"]))
        check(not res["problems"], "gate: at least as good as the PI for 0.3x ... 5x inertia " + "; ".join(res["problems"]))
        again = ai.train_cached(p, cache=cache)
        check(again["cached"] and again["weights"] == res["weights"], "second call: from the cache")
        for r in res["rows"]:
            if r["name"] == "AI":
                check(abs(r["j_est"] / r["j"] - 1.0) < 0.2, f"inertia {r['j']:g} x estimated as {r['j_est']:.2f} x")
        bad = [dict(r, ripple=50.0) if r["name"] == "AI" else r for r in res["rows"]]
        check(ai.gate(bad), "gate refuses an unstable network")

        hall = dataclasses.replace(p, tau_w=ai.TAU_W_SENSOR)
        res_h = ai.train_cached(hall, cache=cache)
        print(ai.report(res_h["rows"]))
        check(not res_h["problems"], "gate with Hall-like speed feedback " + "; ".join(res_h["problems"]))

        wild = ai.Net(np.array(res["weights"]) * 12.0 * np.where(np.arange(ai.Net.N) >= ai.Net.N - 8, -1.0, 1.0))
        ctl = ai.AiController(p, wild)
        n = 3000
        r_cmd = np.concatenate([np.full(n // 2, 300.0), np.full(n // 2, 450.0)])
        _r, w, _u = ai.simulate(p, ctl, 1.0, r_cmd, np.full(n, p.load_friction))
        check(ctl.fallback and abs(w[-1] - 450.0) < 10.0, f"an unstable network: fallback to the PI ({w[-1]:.0f} rad/s)")
        good = ai.AiController(p, ai.Net(np.array(res["weights"])), trim=True)
        ai.simulate(p, good, 1.0, r_cmd, np.full(n, p.load_friction))
        check(not good.fallback, "the trained network with trim: no fallback")

        if "--nobuild" not in sys.argv:
            build(tmp, p, res["weights"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS" if ok else "FAILED")
    return 0 if ok else 1


def build(tmp, p, weights):
    for name, updates in (("pi", {ai.MODE_MACRO: 0.0}), ("aic", ai.firmware_values(p, weights))):
        r = fw_export.export_project(tmp, name, updates, log=lambda t: None)
        with open(os.path.join(r.project_dir, "mcf", "mcf_app_config.h"), encoding="utf-8") as fh:
            app = fh.read()
        check(f"MCF_AI_BUILD            {int(name == 'aic')}u" in app, f"{name}: configuration")
        if mplab_project.find_compiler():
            good, out = fw_export.build_project(r.project_dir, log=lambda t: None)
            check(good, f"{name}: build " + " | ".join(ln.strip() for ln in out.splitlines()
                                                       if "error:" in ln or "warning:" in ln and "mcf_" in ln
                                                       or "Total" in ln and "memory used" in ln)[:600])
    try:
        fw_export.export_project(tmp, "bad", {ai.MODE_MACRO: 1.0}, log=lambda t: None)
        check(False, "AI without weights refused")
    except ValueError:
        check(True, "AI without weights refused")


if __name__ == "__main__":
    sys.exit(main())
