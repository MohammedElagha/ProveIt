import unittest

from orders.listing import list_orders


class ListingTest(unittest.TestCase):
    def test_filter_and_total(self):
        result = list_orders(status="paid")
        self.assertEqual(result["total"], 75)
        self.assertTrue(all(o["status"] == "paid" for o in result["rows"]))

    def test_default_page_size(self):
        self.assertEqual(len(list_orders()["rows"]), 20)


if __name__ == "__main__":
    unittest.main()
