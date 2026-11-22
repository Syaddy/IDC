import unittest

from detection import classify_greyscale_coverage_state, classify_inspection_box_state


class GreyscaleCoverageThresholdTests(unittest.TestCase):
    def test_values_below_min_stay_blue_ignored(self):
        self.assertEqual(classify_greyscale_coverage_state(10.0, 20.0, 80.0), "ignored")

    def test_values_in_range_turn_red_missing(self):
        self.assertEqual(classify_greyscale_coverage_state(20.0, 20.0, 80.0), "missing")
        self.assertEqual(classify_greyscale_coverage_state(50.0, 20.0, 80.0), "missing")
        self.assertEqual(classify_greyscale_coverage_state(80.0, 20.0, 80.0), "missing")

    def test_values_above_max_turn_green_pass(self):
        self.assertEqual(classify_greyscale_coverage_state(81.0, 20.0, 80.0), "pass")

    def test_zero_coverage_with_zero_min_and_positive_max_is_red_missing(self):
        self.assertEqual(classify_greyscale_coverage_state(0.0, 0.0, 17.0), "missing")
        self.assertEqual(classify_greyscale_coverage_state(17.0, 0.0, 17.0), "missing")
        self.assertEqual(classify_greyscale_coverage_state(17.1, 0.0, 17.0), "pass")

    def test_inspection_results_map_to_box_states(self):
        self.assertEqual(classify_inspection_box_state("P"), "pass")
        self.assertEqual(classify_inspection_box_state("F"), "fail")
        self.assertEqual(classify_inspection_box_state("SKIP"), "ignore")


if __name__ == "__main__":
    unittest.main()
