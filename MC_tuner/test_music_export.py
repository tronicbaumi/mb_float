"""Music through the motor (menu Options > EE; music.py, fw_template/music_songs.json, MCF_MUSIC_BUILD):

  * the songs file parses: Jingle Bells and We Wish You a Merry Christmas, every bar fits its time signature, the notes are
    where they should be (first notes, frequencies, lengths at the tempo)
  * the password check, the notation errors
  * an export with the music writes mcf/mcf_music_songs.h, MCF_MUSIC_BUILD 1, the README section; without it none of that
  * both projects build (headless XC-DSC) without warnings in mcf/, are boot-loader compatible, and the music one has the
    X2Cscope variables mcf.motor[0].music.*

    python test_music_export.py [--no-build]
"""
import glob
import json
import os
import re
import shutil
import sys
import tempfile

import boot_compat
import fw_export as fe
import mplab_project
import music

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
ok = True


def check(name, cond, info=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""))


# ---------------------------------------------------------------- the songs file
songs = music.load_songs()
titles = [s.title for s in songs]
check("songs file: Jingle Bells, We Wish You a Merry Christmas, Autumn Rain",
      titles == ["Jingle Bells", "We Wish You a Merry Christmas", "Autumn Rain"], ", ".join(titles))
check("every bar fits the time signature", not any(s.warnings for s in songs), "; ".join(w for s in songs for w in s.warnings))
jb, ww, ar = songs
check("Autumn Rain: 16 bars 4/4, A minor (starts and ends on A5)", len(ar.bars) == 16 and ar.notes[0][0] == 81
      and ar.notes[-1] == (81, 4.0))
first = [music.note_name(n) for n, _q in jb.notes[:11]]
check("Jingle Bells starts E E E, E E E, E G C D E", first == ["E5"] * 7 + ["G5", "C5", "D5", "E5"], " ".join(first))
check("Jingle Bells ends on C5 (whole note)", jb.notes[-1] == (72, 4.0), str(jb.notes[-1]))
ww_first = [music.note_name(n) for n, _q in ww.notes[:6]]
check("We Wish You starts D G G A G F#", ww_first == ["D5", "G5", "G5", "A5", "G5", "F#5"], " ".join(ww_first))
check("We Wish You ends on G5 (dotted half)", ww.notes[-1] == (79, 3.0), str(ww.notes[-1]))
check("A4 = 440 Hz, C5 = 523.25 Hz", abs(music.note_hz(69) - 440) < 1e-9 and abs(music.note_hz(72) - 523.251) < 1e-3)
fn = jb.firmware_notes()
q_ms = 60000 / jb.tempo_bpm
check("note lengths follow the tempo", fn[0][2] == round(q_ms) and fn[2][2] == round(2 * q_ms), f"{fn[0][2]} / {fn[2][2]} ms")
check("every note ends with silence (>= 12 ms)", all(ms - on >= music.GAP_MIN_MS for hz, on, ms, _n in fn if hz > 0))
check("songs in the motor's range (400 ... 2000 Hz)", all(400 <= lo and hi <= 2000 for lo, hi in (s.range_hz() for s in songs)))

# ---------------------------------------------------------------- notation, password
for bad in ("H5/4", "E5/3", "E9", "E5//4", "X"):
    try:
        music.parse_token(bad)
        check(f"'{bad}' refused", False)
    except ValueError:
        pass
check("tokens: F#5/8 Bb4/2. R/4", music.parse_token("F#5/8") == (78, 0.5) and music.parse_token("Bb4/2.") == (70, 3.0)
      and music.parse_token("R/4") == (None, 1.0))
check("password MCHP1234 accepted, others refused",
      music.check_password("MCHP1234") and not music.check_password("mchp1234") and not music.check_password(""))
tmpd = tempfile.mkdtemp(prefix="music_")
bad_file = os.path.join(tmpd, "bad.json")
with open(bad_file, "w", encoding="utf-8") as fh:
    json.dump({"songs": [{"title": "x", "time": "4/4", "notes": ["E5/4 E5/4 E5/4"]}]}, fh)
check("a single short bar is allowed (pick-up / last bar)", not music.load_songs(bad_file)[0].warnings)
with open(bad_file, "w", encoding="utf-8") as fh:
    json.dump({"songs": [{"title": "x", "time": "4/4", "notes": ["E5/1", "E5/4", "E5/1"]}]}, fh)
check("a short bar in the middle is reported", music.load_songs(bad_file)[0].warnings)
with open(bad_file, "w", encoding="utf-8") as fh:
    json.dump({"songs": [{"title": "x", "notes": ["E5/4 Q5"]}]}, fh)
try:
    music.load_songs(bad_file)
    check("a wrong note is refused with the bar", False)
except ValueError as exc:
    check("a wrong note is refused with the bar", "bar 1" in str(exc) and "Q5" in str(exc), str(exc))
check("clean_cfg: off / limits", music.clean_cfg({"en": False}, 2) is None
      and music.clean_cfg({"en": True, "amp": 99, "song": 7, "gap": 99}, 2) == dict(en=True, amp=music.AMP_MAX, song=1,
                                                                                       gap=music.GAP_MAX_S)
      and music.clean_cfg({"en": True}, 2) == dict(en=True, amp=1.0, song=1, gap=3.0))

# ---------------------------------------------------------------- export
sets = sorted(glob.glob(os.path.join(ROOT, "generated", "*.X", "parameters.json")))
base = fe.load_parameter_set(sets[0])[0] if sets else dict(macros={"MCF_POLE_PAIRS": 7.0, "MCF_I_RATED": 8.0, "MCF_IQ_MAX": 8.0,
                                                                   "MCF_FAULT_I_PEAK": 20.0})
macros = {k: v for k, v in base["macros"].items() if not k.startswith(("MCF_HALL_", "MCF_QEI_"))}
oc = macros.get("MCF_FAULT_I_PEAK", 20.0)
MUSIC = dict(amp=1.5, song=2, gap=3.0)
r_on = fe.export_project(tmpd, "music_on", macros, opt_level="2", oc_peak_a=oc, log=lambda m: None, music_cfg=MUSIC)
r_off = fe.export_project(tmpd, "music_off", macros, opt_level="2", oc_peak_a=oc, log=lambda m: None)


def read(r, rel):
    p = os.path.join(r.project_dir, rel)
    return open(p, encoding="utf-8").read() if os.path.exists(p) else ""


hdr = read(r_on, "mcf/mcf_music_songs.h")
check("music: mcf/mcf_music_songs.h with all songs", "MCF_MUSIC_SONG_COUNT  3u" in hdr and "mcfMusicSong3[" in hdr
      and "Microchip" in hdr)
cfg_on, cfg_off = read(r_on, "mcf/mcf_app_config.h"), read(r_off, "mcf/mcf_app_config.h")
check("music: MCF_MUSIC_BUILD 1, amplitude 1.5 A, song 2, 3 s pause, the motor start plays it",
      re.search(r"MCF_MUSIC_BUILD\s+1u", cfg_on) and re.search(r"MCF_MUSIC_AMP\s+1\.500f", cfg_on)
      and re.search(r"MCF_MUSIC_SELECT\s+2u", cfg_on) and re.search(r"MCF_MUSIC_GAP\s+3\.000f", cfg_on)
      and re.search(r"MCF_MUSIC_RUNNING\s+1u", cfg_on) and "AUTOPLAY" not in cfg_on)
readme = read(r_on, "README.md")
check("music: README section (over and over, motor start, button 2)", "## Music through the motor" in readme
      and "over and over" in readme and "**motor is started**" in readme and "**button 2**" in readme)
rows = {r[0]: r[1] for r in music.export_rows(dict(MUSIC, en=True), songs)}
check("export rows: song 2, 3 s", rows.get("EE: song (played over and over)", "").startswith("2: We Wish You")
      and rows.get("EE: silence between the repetitions") == "3", str(rows))
check("music: header in the project file", "mcf/mcf_music_songs.h" in mplab_project.files(r_on.project_dir))
check("no music: no header, MCF_MUSIC_BUILD 0, no README section",
      not read(r_off, "mcf/mcf_music_songs.h") and re.search(r"MCF_MUSIC_BUILD\s+0u", cfg_off)
      and "## Music through the motor" not in read(r_off, "README.md"))
r_again = fe.export_project(tmpd, "music_on", macros, opt_level="2", oc_peak_a=oc, log=lambda m: None, overwrite=True)
check("export again without music removes the header", not read(r_again, "mcf/mcf_music_songs.h"))
r_on = fe.export_project(tmpd, "music_on", macros, opt_level="2", oc_peak_a=oc, log=lambda m: None, overwrite=True,
                         music_cfg=MUSIC)

# ---------------------------------------------------------------- the player in the firmware source (no host compiler)
src = open(os.path.join(fe.TEMPLATE_DIR, "mcf_motor.c"), encoding="utf-8").read()
app = open(os.path.join(fe.TEMPLATE_DIR, "mcf_app.c"), encoding="utf-8").read()
check("firmware: the song repeats after the pause (MusicPause, no stop at the end)",
      "MusicPause(m);" in src and "the pause is over: the song again" in src)
check("firmware: the motor start plays the selected song, the stop ends it",
      "m->music.x.byRun = 1u;" in src and "(u->x.byRun != 0u) && ((s == MCF_ST_STOPPING)" in src)
check("firmware: nothing after power-up, button 2 plays the selected song",
      "MCF_MUSIC_AUTOPLAY" not in src + app and "m0->music.play = ((m0->music.select" in app)

if "--no-build" in sys.argv:
    print("builds skipped (--no-build)")
elif not mplab_project.find_compiler():
    print("XC-DSC not found: builds skipped")
else:
    import logging
    from pyx2cscope.parser.generic_parser import GenericParser
    logging.getLogger().setLevel(logging.ERROR)
    for tag, r in (("music", r_on), ("no music", r_off)):
        good, out = fe.build_project(r.project_dir, log=lambda m: None)
        check(f"{tag}: project builds", good, "" if good else "\n".join(l for l in out.splitlines() if "error" in l.lower())[:600])
        warns = [l for l in out.splitlines() if "warning:" in l and "FIRT" not in l and "mcf_" in l]
        check(f"{tag}: no compiler warnings in mcf/", not warns, " | ".join(warns[:3]))
        if not good:
            continue
        err, _ = boot_compat.check_project(r.project_dir)
        check(f"{tag}: boot loader compatible", not err, "; ".join(err))
        gp = GenericParser(r.hex_path[:-3] + "elf")

        def has(path):
            return gp.get_var_info(f"mcf.motor[0].{path}") is not None or gp.get_var_info(f"mcf.motor.{path}[0]") is not None
        names = ["music.play", "music.select", "music.gap", "music.songs", "music.amp", "music.tempo", "music.whileRunning",
                 "music.active", "music.mode",
                 "music.song", "music.note", "music.freq", "music.idRef", "music.played"]
        missing = [n for n in names if not has(n)]
        if tag.startswith("music"):
            check(f"{tag}: X2Cscope variables mcf.motor[0].music.*", not missing, ", ".join(missing))
        else:
            check("no music: no mcf.motor[0].music", len(missing) == len(names))

shutil.rmtree(tmpd, ignore_errors=True)
print("MUSIC EXPORT TEST:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
