import pstats
import sys

p = pstats.Stats(sys.argv[1])
for by in ("tottime", "cumulative"):
    p.sort_stats(by).print_stats(45)
