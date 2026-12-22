"""
music.py -- the songs the generated firmware plays through the motor windings (menu Options > EE of the MC tuner)

The melodies are kept in fw_template/music_songs.json (notation: see its "notation" entry): one string per bar, tokens like
E5/4 (E in octave 5, a quarter note), C5/4. (dotted), F#5/8, R/2 (a half rest).  On export they become the note table
mcf/mcf_music_songs.h of the generated project: frequency [Hz], sounding time [ms] and length [ms] of each note.

The firmware (mcf_motor.c, MCF_MUSIC_BUILD) plays the selected song over and over (a pause in between) from the motor
start until the stop, or from button 2 until button 2 again: a sinusoidal d-axis current at the note frequency - at
standstill on a fixed axis (zero mean torque: the rotor does not turn, the windings / the rotor vibrate audibly), while
running on top of the d current of the motor (no torque from it).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import fw_source

SONGS_FILE = os.path.join(fw_source.HERE, "fw_template", "music_songs.json")
HEADER_NAME = "mcf_music_songs.h"

# the menu entry is not meant for every user: only the SHA-256 of the password is kept here
_PASSWORD_SHA256 = "d37f094a6b5214f1c3751bfaf2edd02490d17d8b3bd496c123d64af5dff02c84"

NOTE_STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
LENGTHS = (1, 2, 4, 8, 16, 32)
TOKEN = re.compile(r"^(?:(?P<p>[A-Ga-g])(?P<acc>#|b)?(?P<oct>[0-8])|(?P<rest>[Rr]))(?:/(?P<len>\d+))?(?P<dot>\.)?$")
HZ_MIN, HZ_MAX = 50.0, 4000.0          # the control loop (>= 10 kHz) still makes a clean sine up to a few kHz
TEMPO_MIN, TEMPO_MAX = 30.0, 400.0
ART_MIN, ART_MAX = 0.5, 1.0
GAP_MIN_MS = 12                        # silence after each note at least this long (repeated notes stay separate)
AMP_MIN, AMP_MAX = 0.05, 10.0          # current amplitude of the generated firmware [A]


def check_password(text: str) -> bool:
    """True for the password of the menu Options > EE"""
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest() == _PASSWORD_SHA256


def note_hz(midi: int) -> float:
    """equal temperament, A4 (MIDI 69) = 440 Hz"""
    return 440.0 * 2.0 ** ((midi - 69) / 12.0)


def note_name(midi: int) -> str:
    names = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
    return f"{names[midi % 12]}{midi // 12 - 1}"


def parse_token(tok: str) -> Tuple[Optional[int], float]:
    """'E5/4' -> (MIDI number, length in quarter notes); a rest -> (None, length).  ValueError when not a note."""
    m = TOKEN.match(tok)
    if not m:
        raise ValueError(f"'{tok}' is not a note (e.g. E5/4, F#5/8, C5/4., R/2)")
    den = int(m.group("len") or 4)
    if den not in LENGTHS:
        raise ValueError(f"'{tok}': length /{den} - use one of {', '.join('/' + str(n) for n in LENGTHS)}")
    q = 4.0 / den * (1.5 if m.group("dot") else 1.0)
    if m.group("rest"):
        return None, q
    step = NOTE_STEPS[m.group("p").upper()] + {"#": 1, "b": -1}.get(m.group("acc") or "", 0)
    return 12 * (int(m.group("oct")) + 1) + step, q


@dataclass
class Song:
    id: str
    title: str
    credit: str = ""
    time: Tuple[int, int] = (4, 4)
    tempo_bpm: float = 120.0
    articulation: float = 0.88
    transpose: int = 0
    bars: List[List[Tuple[Optional[int], float]]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def notes(self) -> List[Tuple[Optional[int], float]]:
        """(MIDI number or None for a rest, length in quarter notes), transposed"""
        return [(None if n is None else n + self.transpose, q) for bar in self.bars for n, q in bar]

    def firmware_notes(self) -> List[Tuple[float, int, int, str]]:
        """(frequency [Hz] or 0, sounding time [ms], length [ms], name) of each note as the firmware plays it"""
        out = []
        ms_q = 60000.0 / self.tempo_bpm
        for n, q in self.notes:
            ms = max(1, int(round(q * ms_q)))
            if n is None:
                out.append((0.0, 0, ms, "rest"))
                continue
            on = min(int(round(ms * self.articulation)), ms - GAP_MIN_MS)
            out.append((note_hz(n), max(on, min(ms, 20)), ms, note_name(n)))
        return out

    @property
    def seconds(self) -> float:
        return sum(n[2] for n in self.firmware_notes()) / 1000.0

    def range_hz(self) -> Tuple[float, float]:
        hz = [note_hz(n) for n, _q in self.notes if n is not None]
        return (min(hz), max(hz)) if hz else (0.0, 0.0)


def _song(d: dict, k: int) -> Song:
    where = f"song {k + 1}"
    if not isinstance(d, dict):
        raise ValueError(f"{where}: not an object")
    title = str(d.get("title") or "").strip()
    if not title:
        raise ValueError(f"{where}: no title")
    where = f"song {k + 1} '{title}'"
    try:
        num, den = (int(x) for x in str(d.get("time") or "4/4").split("/"))
    except ValueError:
        raise ValueError(f"{where}: time '{d.get('time')}' - write it as 4/4, 3/4 ...") from None
    if not (1 <= num <= 16 and den in LENGTHS):
        raise ValueError(f"{where}: time {num}/{den} not usable")
    tempo = float(d.get("tempo_bpm") or 120)
    if not TEMPO_MIN <= tempo <= TEMPO_MAX:
        raise ValueError(f"{where}: tempo_bpm {tempo:g} outside {TEMPO_MIN:g} ... {TEMPO_MAX:g}")
    art = float(d.get("articulation") if d.get("articulation") is not None else 0.88)
    if not ART_MIN <= art <= ART_MAX:
        raise ValueError(f"{where}: articulation {art:g} outside {ART_MIN:g} ... {ART_MAX:g}")
    tr = int(d.get("transpose") or 0)
    if abs(tr) > 36:
        raise ValueError(f"{where}: transpose {tr} - at most 3 octaves")
    raw = d.get("notes")
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"{where}: no notes")
    bars = []
    for i, s in enumerate(raw):
        for part in str(s).split("|"):
            toks = part.split()
            if not toks:
                continue
            try:
                bars.append([parse_token(t) for t in toks])
            except ValueError as exc:
                raise ValueError(f"{where}, bar {len(bars) + 1}: {exc}") from None
    song = Song(id=str(d.get("id") or re.sub(r"\W+", "_", title.lower())).strip("_"), title=title,
                credit=str(d.get("credit") or ""), time=(num, den), tempo_bpm=tempo, articulation=art, transpose=tr, bars=bars)
    # the bars against the time signature (the first may be a pick-up, the last may be short)
    full = num * 4.0 / den
    for i, bar in enumerate(bars):
        q = sum(x[1] for x in bar)
        short_ok = (i == 0 or i == len(bars) - 1) and q < full
        if abs(q - full) > 1e-6 and not short_ok:
            song.warnings.append(f"{where}: bar {i + 1} has {q:g} quarter notes, {num}/{den} needs {full:g}")
    for n, _q in song.notes:
        if n is not None and not HZ_MIN <= note_hz(n) <= HZ_MAX:
            raise ValueError(f"{where}: {note_name(n)} ({note_hz(n):.0f} Hz) outside {HZ_MIN:g} ... {HZ_MAX:g} Hz")
    if len(song.notes) > 2000:
        raise ValueError(f"{where}: more than 2000 notes")
    return song


def load_songs(path: str = SONGS_FILE) -> List[Song]:
    """the songs of the file; ValueError / OSError with the reason when it is not usable"""
    with open(path, encoding="utf-8") as fh:
        try:
            data = json.load(fh)
        except ValueError as exc:
            raise ValueError(f"{os.path.basename(path)}: not valid JSON ({exc})") from None
    songs = data.get("songs") if isinstance(data, dict) else None
    if not isinstance(songs, list) or not songs:
        raise ValueError(f"{os.path.basename(path)}: no songs")
    if len(songs) > 32:
        raise ValueError(f"{os.path.basename(path)}: at most 32 songs")
    return [_song(d, k) for k, d in enumerate(songs)]


def default_amp(iq_max: float) -> float:
    """current amplitude of the music: a quarter of the speed-PI current limit, 0.3 ... 3 A"""
    if not (isinstance(iq_max, (int, float)) and math.isfinite(iq_max) and iq_max > 0):
        return 1.0
    return round(min(3.0, max(0.3, 0.25 * iq_max)), 2)


def summary(songs: Sequence[Song]) -> List[Dict]:
    """[{k, id, title, credit, notes, bars, seconds, lo_hz, hi_hz, tempo_bpm, time, warnings}] for the GUI"""
    out = []
    for k, s in enumerate(songs, start=1):
        lo, hi = s.range_hz()
        out.append(dict(k=k, id=s.id, title=s.title, credit=s.credit, notes=sum(1 for n, _q in s.notes if n is not None),
                        bars=len(s.bars), seconds=round(s.seconds, 1), lo_hz=round(lo), hi_hz=round(hi), tempo_bpm=s.tempo_bpm,
                        time=f"{s.time[0]}/{s.time[1]}", warnings=list(s.warnings)))
    return out


def _c_comment(text: str) -> str:
    return text.replace("*/", "* /")


def songs_header(songs: Sequence[Song], source: str = SONGS_FILE) -> str:
    """mcf/mcf_music_songs.h of a generated project: the note tables (included only by mcf_motor.c)"""
    lines = ["/**",
             f" * {HEADER_NAME} -- the songs of the music player (MCF_MUSIC_BUILD), GENERATED by the MC tuner GUI from",
             f" * {_c_comment(os.path.basename(source))}.  Included only by mcf_motor.c.",
             " *",
             " * Play song k over and over: mcf.motor[0].music.play = k (X2Cscope); 0 stops it.  One note: frequency [Hz]",
             " * (0 = rest), the time it sounds [ms] and its length [ms] (the rest of it is silence).",
             " */",
             "#ifndef MCF_MUSIC_SONGS_H",
             "#define MCF_MUSIC_SONGS_H",
             "",
             "#include <stdint.h>",
             "",
             "typedef struct { float hz; uint16_t onMs; uint16_t ms; } MCF_MUSIC_NOTE;",
             "typedef struct { const MCF_MUSIC_NOTE *notes; uint16_t count; } MCF_MUSIC_SONG;",
             "",
             f"#define MCF_MUSIC_SONG_COUNT  {len(songs)}u",
             ""]
    for k, s in enumerate(songs, start=1):
        fn = s.firmware_notes()
        lo, hi = s.range_hz()
        lines.append(f"/* song {k}: {_c_comment(s.title)}" + (f" - {_c_comment(s.credit)}" if s.credit else "") + " */")
        lines.append(f"/* {len(s.bars)} bars, {s.time[0]}/{s.time[1]}, {s.tempo_bpm:g} bpm, {len(fn)} notes, {s.seconds:.1f} s, "
                     f"{lo:.0f} ... {hi:.0f} Hz */")
        lines.append(f"static const MCF_MUSIC_NOTE mcfMusicSong{k}[{len(fn)}] = {{")
        for hz, on, ms, name in fn:
            lines.append(f"    {{ {hz:9.3f}f, {on:4d}u, {ms:4d}u }},   /* {name} */")
        lines.append("};")
        lines.append("")
    lines.append("static const MCF_MUSIC_SONG mcfMusicSongs[MCF_MUSIC_SONG_COUNT] = {")
    for k, s in enumerate(songs, start=1):
        lines.append(f"    {{ mcfMusicSong{k}, {len(s.firmware_notes())}u }},   /* {k}: {_c_comment(s.title)} */")
    lines += ["};", "", "#endif /* MCF_MUSIC_SONGS_H */", ""]
    return "\n".join(lines)


GAP_DEFAULT_S = 3.0                    # silence between the repetitions of the song [s]
GAP_MAX_S = 60.0


def readme_lines(songs: Sequence[Song], cfg: dict) -> List[str]:
    """the section of the generated project's README.md"""
    k = int(cfg.get("song") or 1)
    title = songs[k - 1].title if 1 <= k <= len(songs) else "?"
    gap = float(cfg.get("gap", GAP_DEFAULT_S))
    lines = ["## Music through the motor",
             "",
             f"Compiled in from the menu *Options > EE* of the MC tuner (`MCF_MUSIC_BUILD`, songs in `mcf/{HEADER_NAME}`, generated",
             f"from `MC_tuner/fw_template/music_songs.json`). The selected song (`music.select`, start value `MCF_MUSIC_SELECT` = {k}:",
             f"{title}) plays **over and over** with {gap:g} s of silence in between (`music.gap`, `MCF_MUSIC_GAP`). Nothing plays",
             "after power-up. It starts",
             "",
             "* when the **motor is started** (button 1 + potentiometer, or `cmd.runRemote`): it plays while the motor runs and ends",
             "  when the motor is stopped;",
             "* with **button 2** (one-motor project), at standstill or while the motor runs: it plays until button 2 is pressed",
             "  again (a start or a stop of the motor does not end it). Over X2Cscope the same with `mcf.motor[k].music.play` =",
             "  song number (0 stops).",
             "",
             "How it sounds: a sinusoidal d-axis current at the frequency of each note.",
             "",
             "* **Motor stopped** (`music.mode` 1): on a fixed axis (0 deg el). The mean torque is zero, so the rotor does not turn;",
             "  the windings and the rotor vibrate audibly.",
             "* **Motor running** (`music.mode` 2): added to the d current reference of the running motor (estimated d axis: no",
             "  torque from it with a surface magnet rotor, the speed loop is not disturbed). Its amplitude is reduced so that",
             "  |id| + |iq| stays below 90 % of the |idq| fault (`MCF_FAULT_I_MAG`): a heavily loaded motor plays softer. Muted",
             "  (`music.mode` 3, the song goes on) while the motor starts, stops, coasts or runs on the HFI observer.",
             "* The current follows the note with the d / q PI plus the feed-forward Rs i + Ld di/dt. The supervision (overcurrent,",
             "  |idq|, undervoltage) runs as in the active states; a fault ends the song.",
             "",
             f"Writable: `music.amp` (current amplitude, start value `MCF_MUSIC_AMP` = {cfg.get('amp', 0):.2f} A, at most the speed-PI",
             "current limit), `music.tempo` (speed factor 0.25 ... 4), `music.select`, `music.gap`, `music.whileRunning` (0: the motor",
             "start plays nothing and ends a song, standstill only). Monitor: `active`, `mode`, `song`, `note`, `freq`, `idRef`,",
             "`played` (repetitions).",
             "",
             "| Song | Title | Notes | Length | Range |",
             "|---|---|---|---|---|"]
    for i, s in enumerate(songs, start=1):
        lo, hi = s.range_hz()
        lines.append(f"| {i} | {s.title} | {sum(1 for n, _q in s.notes if n is not None)} | {s.seconds:.1f} s | "
                     f"{lo:.0f} ... {hi:.0f} Hz |")
    return lines + [""]


def export_rows(cfg: Optional[dict], songs: Optional[Sequence[Song]] = None) -> list:
    """informational rows of the export table while the music is on (nothing goes into mcf_config_mK.h)"""
    if not cfg or not cfg.get("en"):
        return []
    try:
        songs = list(songs) if songs is not None else load_songs()
    except (OSError, ValueError) as exc:
        return [("EE: music through the motor", "ERROR", "", str(exc), "- (information)", None)]
    c = clean_cfg(cfg, len(songs))
    return [("EE: music through the motor", "on", "", "Options > EE: from the motor start until the stop, or button 2",
             "- (information)", None),
            ("EE: song (played over and over)", f"{c['song']}: {songs[c['song'] - 1].title}", "",
             f"{len(songs)} songs in the firmware; X2Cscope mcf.motor[0].music.select", "- (information)", None),
            ("EE: silence between the repetitions", f"{c['gap']:g}", "s", "music.gap", "- (information)", None),
            ("EE: music current amplitude", f"{c['amp']:.2f}", "A", "d-axis sine, zero mean torque", "- (information)", None)]


def clean_cfg(cfg: Optional[dict], n_songs: int) -> Optional[dict]:
    """{en, amp, song, gap} of the export context -> the values the export uses (None: music off)"""
    if not isinstance(cfg, dict) or not cfg.get("en"):
        return None

    def num(key, default):
        try:
            v = float(cfg.get(key, default))
        except (TypeError, ValueError):
            return default
        return v if math.isfinite(v) else default
    song = int(num("song", 1))
    return dict(en=True, amp=min(AMP_MAX, max(AMP_MIN, num("amp", 1.0))), song=song if 1 <= song <= n_songs else 1,
                gap=min(GAP_MAX_S, max(0.0, num("gap", GAP_DEFAULT_S))))
