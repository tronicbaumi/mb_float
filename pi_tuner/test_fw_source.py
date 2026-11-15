"""Self-test of the firmware source updater on a temporary copy (the real file is not touched)."""
import os, shutil, tempfile, sys
import fw_source as fs
tmp = tempfile.mkdtemp(); cfg = os.path.join(tmp, "mcf_config.h")
shutil.copy(fs.DEFAULT_CONFIG, cfg); fs.BACKUP_DIR = os.path.join(tmp, "bk"); fs.LOG_FILE = os.path.join(tmp, "log.txt")
src = fs.FirmwareSource(cfg)
print("current:", {n: src.value(n) for n in ("MCF_KP_ID", "MCF_KP_W", "MCF_RS", "MCF_L0", "MCF_KE_MECH", "MCF_FLUX_E", "MCF_PLL_KFILT_ESDQ")})
upd = fs.tuner_updates(kp_d=0.3256, ki_d=587.0, kp_q=0.3592, ki_q=502.15, kp_w=0.01709, ki_w=0.194,
                       rs=0.2335, l0=1.48e-4, flux_e=0.00931, pole_pairs=4, k_esdq=600.0)
ch = src.changed_only(src.plan(upd))
d = src.diff(ch); print(d)
bk = src.apply(ch, note="selftest")
src2 = fs.FirmwareSource(cfg)
ok = abs(src2.value("MCF_KP_ID") - 0.3256) < 1e-6 and abs(src2.value("MCF_KI_ID") - 587.0) < 1e-3 \
     and abs(src2.value("MCF_KP_W") - 0.01709) < 1e-7 and abs(src2.value("MCF_FLUX_E") - 0.00931) < 1e-7 \
     and "MCF_KE_MECH" in d and os.path.exists(bk)
# untouched lines identical
a = open(fs.DEFAULT_CONFIG).read().split("\n"); b = open(cfg).read().split("\n")
nchg = sum(1 for x, y in zip(a, b) if x != y); ok &= (len(a) == len(b)) and nchg == len(ch)
print("changed lines", nchg, "of", len(a), "| backup", os.path.basename(bk)); print(open(fs.LOG_FILE).read())
print("FW SOURCE TEST:", "PASS" if ok else "FAIL"); shutil.rmtree(tmp); sys.exit(0 if ok else 1)
