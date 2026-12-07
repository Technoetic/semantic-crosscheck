import io, sys
sys.stdout.reconfigure(encoding="utf-8")
p = "skills/semantic-crosscheck/scripts/semantic_crosscheck/__init__.py"
s = io.open(p, encoding="utf-8").read()
if '"0.44.0"' in s:
    s = s.replace('"0.44.0"', '"0.45.0"')
    io.open(p, "w", encoding="utf-8", newline="").write(s)
print("VERSION line:", [l for l in s.splitlines() if "VERSION" in l])
