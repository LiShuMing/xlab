"""Regression checks for the independent experiment verifier itself."""

import unittest

from experiment import assert_bags, oracle_add, oracle_bag, row_equal


class VerifierTests(unittest.TestCase):
    def test_integer_keys_and_counts_are_exact(self):
        self.assertFalse(row_equal((1_000_000_000,), (1_000_000_001,)))
        with self.assertRaises(AssertionError):
            assert_bags({(1_000_000_000,): 1}, {(1_000_000_001,): 1}, "integer")

    def test_real_roundoff_only(self):
        self.assertTrue(row_equal((None, "x", 0.1 + 0.2), (None, "x", 0.3)))
        self.assertFalse(row_equal((None,), (0,)))
        self.assertFalse(row_equal(("1",), (1,)))

    def test_signed_multiplicity_cannot_be_hidden(self):
        expected = {(1,): -2, (2,): 1}
        assert_bags(dict(expected), expected, "signed")
        with self.assertRaises(AssertionError):
            assert_bags({(1,): 2, (2,): 1}, expected, "wrong sign")
        with self.assertRaises(AssertionError):
            assert_bags({(1,): -1, (2,): 1}, expected, "wrong weight")

    def test_oracle_subtraction_retains_retractions(self):
        old = oracle_bag([(1,), (1,), (2,)])
        new = oracle_bag([(1,), (3,)])
        delta = oracle_add(new, old, sign=-1)
        self.assertEqual(delta, {(1,): -1, (2,): -1, (3,): 1})
        self.assertEqual(oracle_add(old, delta), new)


if __name__ == "__main__":
    unittest.main()
