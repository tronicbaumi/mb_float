"""splice dev/<file> into pi_tuner_core.py between two marker strings: python dev/splice.py file start_marker end_marker"""
import sys

p = "pi_tuner_core.py"
s = open(p, encoding="utf-8").read()
new = open(sys.argv[1], encoding="utf-8").read()
a = s.index(sys.argv[2])
b = s.index(sys.argv[3], a)
s = s[:a] + new + s[b:]
for old, rep in zip(sys.argv[4::2], sys.argv[5::2]):
    assert s.count(old) == 1, old
    s = s.replace(old, rep)
open(p, "w", encoding="utf-8").write(s)
print("spliced", len(new), "chars")
