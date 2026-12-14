
import csv
import unittest
from pathlib import Path

folder = Path(__file__).parent


class TestDataQuality(unittest.TestCase):

    def setUp(self):
        with open(folder / "validated_data.csv",
                  encoding="utf-8") as file:
            self.data = list(csv.DictReader(file))

    def test_measurement_count(self):
        self.assertEqual(len(self.data), 7)

    def test_expected_measurement_ids(self):
        ids = [row["measurement_id"] for row in self.data]
        self.assertEqual(ids, ["1", "2", "4", "6", "8", "9", "10"])

    def test_csv_columns(self):
        for row in self.data:
            self.assertEqual(
                set(row.keys()),
                {"measurement_id", "distance_m"}
            )

    def test_expected_values(self):
        values = [float(row["distance_m"]) for row in self.data]
        self.assertEqual(
            values,
            [2.10, 2.12, 2.15, 2.09, 2.14, 2.07, 2.10]
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
