import argparse
import sys
import time

p = argparse.ArgumentParser()
p.add_argument("--count", type=int, default=5)
p.add_argument("--delay", type=float, default=0.2)
p.add_argument("--fail", action="store_true")
p.add_argument("--output", default="dummy.txt")
a = p.parse_args()

for i in range(1, a.count + 1):
    print(f"step {i}/{a.count}", flush=True)
    time.sleep(a.delay)
if a.fail:
    print("something went wrong", file=sys.stderr, flush=True)
    sys.exit(1)
with open(a.output, "w") as f:
    f.write("ok\n")
print("finished", flush=True)