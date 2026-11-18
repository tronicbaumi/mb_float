"""patch: per-phase dead-time model in the simulator"""
p = "pi_tuner_core.py"
s = open(p, encoding="utf-8").read()


def rep(old, new, n=1):
    global s
    assert s.count(old) == n, (old[:90], s.count(old))
    s = s.replace(old, new)


rep("""        # dead-time drop: proportional to the bus voltage; it saturates above a current that grows for small L
        self.dead_v = 0.011 * vdc if dead_v is None else dead_v
        self.dead_scale = float(np.clip(0.13e-3 / (0.5 * (ld + lq)), 0.03, 3.0)) if dead_knee is None else dead_knee""",
    """        # dead-time drop per phase: proportional to the bus voltage, linear below a phase current that grows for small
        # L (PWM ripple); board values: 0.13 V at 13.8 V, knee 0.75 A with 134 uH
        self.dead_v = 0.0094 * vdc if dead_v is None else dead_v
        self.dead_scale = float(np.clip(0.1e-3 / (0.5 * (ld + lq)), 0.02, 3.0)) if dead_knee is None else dead_knee""")
rep('''    def _dead(self, i: float) -> float:
        """dead-time drop [V] at current i: a clipped line (triangular PWM ripple)"""
        return self.dead_v * min(max(i / self.dead_scale, -1.0), 1.0)''', '''    def _dead(self, i: float) -> float:
        """dead-time drop [V] on the d axis of the locked test at d current i (per phase: clipped line)"""
        return float(dead_d_curve(i, self.dead_v, self.dead_scale))

    def _dead_dq(self, i_d: float, i_q: float, c: float = 1.0, s_: float = 0.0):
        """dead-time drop in dq at the rotor angle (cos c, sin s_)"""
        ia = i_d * c - i_q * s_
        ib = i_d * s_ + i_q * c
        da, db = dead_ab(ia, ib, self.dead_v, self.dead_scale)
        da, db = float(da), float(db)
        return da * c + db * s_, -da * s_ + db * c''')
rep("""        im = np.maximum(np.hypot(ia, ib), 1e-9)
        dv = np.array([self._dead(x) for x in im])
        # firmware: e = v - rs*i - l0*di/dt with the applied voltage lacking the dead-time drop
        es_a = e_a + dv * ia / im + (self.R - rs_fw) * ia - (l0_fw - 0.5 * (self.Ld + self.Lq)) * (-w_f * ib)
        es_b = e_b + dv * ib / im + (self.R - rs_fw) * ib - (l0_fw - 0.5 * (self.Ld + self.Lq)) * (w_f * ia)""",
    """        dva, dvb = dead_ab(ia, ib, self.dead_v, self.dead_scale)
        # firmware: e = v - rs*i - l0*di/dt with the applied voltage lacking the dead-time drop
        es_a = e_a + dva + (self.R - rs_fw) * ia - (l0_fw - 0.5 * (self.Ld + self.Lq)) * (-w_f * ib)
        es_b = e_b + dvb + (self.R - rs_fw) * ib - (l0_fw - 0.5 * (self.Ld + self.Lq)) * (w_f * ia)""")
rep("""        pid[2] = min(max(self.R * id_ + self._dead(id_), -vlim), vlim)
        piq[2] = min(max(self.R * iq_ + self._dead(iq_), -vlim), vlim)""", """        dd0, dq0 = self._dead_dq(id_, iq_)
        pid[2] = min(max(self.R * id_ + dd0, -vlim), vlim)
        piq[2] = min(max(self.R * iq_ + dq0, -vlim), vlim)""")
rep("""            va_d_eff = va_d - self._dead(id_)
            va_q_eff = va_q - self._dead(iq_)""", """            th_sim += w * ts
            ddv, dqv = self._dead_dq(id_, iq_, math.cos(th_sim), math.sin(th_sim)) if w else self._dead_dq(id_, iq_)
            va_d_eff = va_d - ddv
            va_q_eff = va_q - dqv""")
rep("""        iq0 = float(self.v[FW.IREF_Q])
        for k in range(total):""", """        iq0 = float(self.v[FW.IREF_Q])
        th_sim = 0.0
        for k in range(total):""")
open(p, "w", encoding="utf-8").write(s)
print("ok")
