"""#112: the new publish scans take time in proportion to the input (split from test_publish_scan_gaps.py so each file stays under the per-file limit on a hosted Mac).

Run: python3 dev/run_tests.py test_publish_scan_linear
Each scan is timed in CPU seconds on 30,000 and on 120,000 repeats of a hostile fragment (best of 3 each, median of 3 ratios: one noisy timing cannot fail it, #1903); the growth must stay near linear.
"""
import unittest

from _paths import ROOT, SRC, TOOLS  # noqa: F401

from clark import publish  # noqa: E402
from _growth import assert_growth  # noqa: E402


# #1903: a scan whose cost per repeat steps up once with the input size (the working set outgrows a cache) is still linear, but a ratio taken across the step reads high.
# "escapes" is the label that fails on the hosted Mac: run 46625502946 (t(n)=0.014 t(4n)=0.091 ratio 6.75), run 45751704385 (t(n)=0.009 t(4n)=0.070 ratio 7.02) and the Mac 10x job
# 142823206968 (2 of 10 failed: 6.77, 7.11). Measured on Linux: 0.28 us per repeat up to 180,000, 0.45 at 360,000, 0.60 from 720,000 up (t(n) 0.008, 0.034, 0.092, 0.202, 0.426, 0.579, 1.155 s
# at 30k, 120k, 240k, 480k, 720k, 960k, 1.92M), so the 30,000 to 120,000 pair is flat on Linux (ratio 3.5) and t(n) is only 8-14 ms. The step sits lower on the Mac, which is not measured.
# Starting at 720,000 puts both runs past the step (30 runs on Linux: ratio 3.75 to 4.30, t(n) 0.53 s, t(4n) 2.1 s).
# "url openers": the same step, measured on Linux only (0.060, 0.117, 0.223, 0.344, 0.709, 1.415 s at 30k, 60k, 90k, 120k, 240k, 480k; ratio 5.3 to 5.7 from 30,000), not seen failing on the Mac.
# Starting at 120,000 gives 3.97 to 4.17 over 30 runs. GROWTH_LIMIT stays 6.5 and a square still fails (a throwaway square read 16.7).
START_SIZE = {"escapes": 720000, "url openers": 120000}


class Linear(unittest.TestCase):
    def test_the_new_scans_are_linear(self):
        # The old check was a wall-clock limit (3 s for 30,000 repeats); it is now the growth from 30,000 to 120,000 repeats in CPU time.
        for name, make in (("open tags", lambda n: "<a " * n), ("open quotes", lambda n: '<a b="' * n),
                           ("entities", lambda n: '<img src="' + "&#47;" * (2 * n) + 'x">'),
                           ("comment openers in style", lambda n: "<style>" + "/*" * n + "</style>"),
                           ("url openers", lambda n: "<style>" + "url(" * n + "</style>"),
                           ("escapes", lambda n: "<style>" + "\\\\" * n + "</style>"), ("hex escapes", lambda n: "<style>" + "\\75 " * n + "</style>"),
                           ("srcset commas", lambda n: '<img srcset="' + "," * n + '">'), ("srcset words", lambda n: '<img srcset="' + "a " * n + '">'),
                           ("style attrs", lambda n: '<a style="' * n), ("ampersands", lambda n: '<a href="' + "&" * n + '">'),
                           ("image-set", lambda n: "<style>" + "image-set(" * n + "</style>")):
            assert_growth(self, lambda size, make=make: publish.outside_addresses(make(size)), START_SIZE.get(name, 30000), name, repeats=3)


if __name__ == "__main__":
    unittest.main()
