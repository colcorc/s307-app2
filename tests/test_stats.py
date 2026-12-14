"""Unit tests for stats.py, checked against hand-computed values.

Run from the project folder:   python -m unittest discover -s tests -v
"""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import stats  # noqa: E402


class PoissonTail(unittest.TestCase):
    def test_brief_value(self):
        # P(X >= 8 | lambda = 0.4) = 1.14e-8 (from the brief)
        self.assertAlmostEqual(stats.poisson_tail(8, 0.4) / 1.14e-8, 1.0, delta=0.01)

    def test_complement_of_cdf(self):
        lam = 2.5
        cdf = sum(math.exp(-lam) * lam ** i / math.factorial(i) for i in range(3))
        self.assertAlmostEqual(stats.poisson_tail(3, lam), 1 - cdf, places=12)

    def test_edges(self):
        self.assertEqual(stats.poisson_tail(0, 3.0), 1.0)
        self.assertEqual(stats.poisson_tail(2, 0.0), 0.0)
        self.assertAlmostEqual(stats.poisson_tail(1, 0.2), 1 - math.exp(-0.2), places=12)


class BinomialTail(unittest.TestCase):
    def test_full_week_trigger(self):
        # P(X >= 5 | n = 7, r = 0.30) = 0.0288 (from the brief)
        self.assertAlmostEqual(stats.binom_tail(5, 7, 0.30), 0.02880, places=4)

    def test_bank_wave_vendor(self):
        # 6 of 6 on a rail with share 0.30: 0.3^6 = 0.000729
        self.assertAlmostEqual(stats.binom_tail(6, 6, 0.30), 0.000729, places=9)
        self.assertAlmostEqual(stats.bonferroni(0.000729, 15), 0.010935, places=9)

    def test_edges(self):
        self.assertEqual(stats.binom_tail(0, 5, 0.2), 1.0)
        self.assertEqual(stats.binom_tail(6, 5, 0.2), 0.0)
        self.assertAlmostEqual(stats.binom_tail(1, 3, 0.5), 0.875, places=12)


class FisherCombined(unittest.TestCase):
    def test_hand_computed(self):
        # p = 0.05, 0.10: X = -2 ln(0.005) = 10.597; df = 4
        # sf = e^{-X/2} (1 + X/2) = 0.005 * (1 + 5.2983) = 0.031492
        out = stats.fisher_combined([0.05, 0.10])
        self.assertEqual(out["df"], 4)
        self.assertAlmostEqual(out["chi2"], 10.5966, places=3)
        self.assertAlmostEqual(out["p"], 0.031492, places=5)

    def test_df2_is_exponential(self):
        self.assertAlmostEqual(stats.chi2_sf_even(3.0, 2), math.exp(-1.5), places=12)

    def test_single_p_returns_itself(self):
        # with one test, Fisher's p equals that p
        self.assertAlmostEqual(stats.fisher_combined([0.2])["p"], 0.2, places=12)

    def test_ignores_none(self):
        self.assertEqual(stats.fisher_combined([None, None])["p"], None)


class Cosine(unittest.TestCase):
    def test_values(self):
        self.assertAlmostEqual(stats.cosine([1, 0], [0, 1]), 0.0)
        self.assertAlmostEqual(stats.cosine([1, 2, 3], [2, 4, 6]), 1.0)
        self.assertAlmostEqual(stats.cosine([1, 0], [-1, 0]), -1.0)
        self.assertAlmostEqual(stats.cosine([1, 1], [1, 0]), 1 / math.sqrt(2))
        self.assertEqual(stats.cosine([0, 0], [1, 1]), 0.0)

    def test_cohesion(self):
        self.assertIsNone(stats.cohesion([[1, 0]]))
        # pairs: (a,b)=0, (a,c)=1, (b,c)=0 -> mean 1/3
        self.assertAlmostEqual(stats.cohesion([[1, 0], [0, 1], [2, 0]]), 1 / 3)


class Permutation(unittest.TestCase):
    def setUp(self):
        import random
        rng = random.Random(1)
        self.library = [[rng.gauss(0, 1) for _ in range(6)] for _ in range(60)]

    def test_p_in_range_and_stable(self):
        case = self.library[:4]
        a = stats.permutation_cohesion(case, self.library, draws=500)
        b = stats.permutation_cohesion(case, self.library, draws=500)
        self.assertGreater(a["p"], 0)
        self.assertLessEqual(a["p"], 1)
        self.assertEqual(a["p"], b["p"])          # fixed seed -> same answer
        self.assertTrue(0 <= a["relatedness_index"] <= 100)
        self.assertEqual(sum(a["null"]["counts"]), 500)

    def test_identical_outages_are_related(self):
        case = [[1, 2, 0, 0, 1, 0]] * 3
        out = stats.permutation_cohesion(case, self.library, draws=500)
        self.assertAlmostEqual(out["cohesion"], 1.0)
        self.assertLess(out["p"], 0.01)
        self.assertGreater(out["relatedness_index"], 99)

    def test_single_outage(self):
        out = stats.permutation_cohesion([[1, 0]], self.library, draws=10)
        self.assertIsNone(out["p"])


class Tests(unittest.TestCase):
    def test_timing_single_outage(self):
        t = stats.timing_test(1, 1, 120, 115, 1978, 1)
        self.assertGreater(t["p"], 0.05)
        self.assertIn("One outage", t["reading"])

    def test_shared_vendor(self):
        vendors = [{"vendor_id": 1, "name": "Rail", "k": 6, "share": 0.30, "orgs": []},
                   {"vendor_id": 2, "name": "Cloud", "k": 2, "share": 0.30, "orgs": []},
                   {"vendor_id": 3, "name": "Unused", "k": 0, "share": 0.10, "orgs": []}]
        out = stats.shared_vendor_test(6, vendors)
        self.assertEqual(out["inputs"]["m_vendors_tested"], 2)
        self.assertEqual(out["top_vendor"]["name"], "Rail")
        self.assertAlmostEqual(out["p"], 0.000729 * 2, places=9)

    def test_rule(self):
        sig, ns = {"p": 0.001}, {"p": 0.5}
        self.assertEqual(stats.rule(ns, sig, sig)["ruling"], "Coincidence")
        self.assertEqual(stats.rule(sig, sig, sig)["ruling"], "Common Cause")
        self.assertEqual(stats.rule(sig, ns, sig)["ruling"], "Common Pressure")
        self.assertEqual(stats.rule(sig, ns, ns)["ruling"], "Unexplained Cluster")
        self.assertEqual(stats.rule(sig, {"p": None}, ns)["ruling"], "Unexplained Cluster")

    def test_pearson_and_fit(self):
        self.assertAlmostEqual(stats.pearson([1, 2, 3, 4], [2, 4, 6, 8]), 1.0)
        fit = stats.linreg([0, 1, 2, 3], [1, 3, 5, 7])
        self.assertAlmostEqual(fit["a"], 1.0)
        self.assertAlmostEqual(fit["b"], 2.0)

    def test_formatting(self):
        self.assertEqual(stats.fmt_p(0.0291), "0.029")
        self.assertEqual(stats.fmt_p(2.3e-7), "2.3e-07")
        self.assertEqual(stats.one_in(2.3e-7), "1 in 4.3 million")
        self.assertEqual(stats.one_in(5.3e-14), "1 in 19 trillion")
        self.assertEqual(stats.one_in(0.0021), "1 in 480")


if __name__ == "__main__":
    unittest.main()
