import os
import tempfile
import unittest
import zipfile

from orders.export import export_xlsx


class ExportTest(unittest.TestCase):
    def test_creates_a_workbook(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "orders.xlsx")
            export_xlsx(path, status="paid")
            self.assertTrue(zipfile.is_zipfile(path))


if __name__ == "__main__":
    unittest.main()
