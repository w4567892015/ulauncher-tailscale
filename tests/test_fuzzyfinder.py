import unittest

from fuzzyfinder import fuzzyfinder


class FuzzyfinderTest(unittest.TestCase):
    def test_tied_unorderable_items_do_not_crash(self):
        items = [object(), object()]
        result = list(fuzzyfinder("st", items, accessor=lambda _: "status"))
        self.assertEqual(len(result), 2)


if __name__ == "__main__":
    unittest.main()
