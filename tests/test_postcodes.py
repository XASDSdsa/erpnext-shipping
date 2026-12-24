"""Postcode lookup reads only the bundled table."""

import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

PATH = Path(__file__).resolve().parents[1] / "erpnext_shipping/sf_international/postcodes.py"
spec = importlib.util.spec_from_file_location("postcodes_under_test", PATH)
postcodes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(postcodes)


class Postcodes(unittest.TestCase):
	def test_known_postcodes_need_no_network(self):
		with patch("socket.socket", side_effect=AssertionError("network used")):
			for country, code, province, city in (
				("us", "75071", "TX", "Mckinney"), ("US", "95501-1234", "CA", "Eureka"),
				("CA", "M5V 3L9", "Ontario", None), ("MY", "50000", "Wp Kuala Lumpur", "Kuala Lumpur"),
				("SG", "018956", "Singapore", "Singapore"),
			):
				rows = postcodes.query_postcode(country, code)
				self.assertTrue(rows, code)
				self.assertEqual((rows[0]["province"], rows[0]["post_code"]), (province, code))
				if city:
					self.assertEqual(rows[0]["city"], city)

	def test_unknown_values_return_nothing(self):
		for country, code in (("US", "00000"), ("TH", "10110"), ("SG", "12"), ("", "")):
			self.assertEqual(postcodes.query_postcode(country, code), [])

	def test_region_suggestions(self):
		self.assertIn("TX", postcodes.region_names("US"))
		self.assertIn("Mckinney", postcodes.region_names("US", "Tx"))
		self.assertEqual(postcodes.region_names("TH"), [])


if __name__ == "__main__":
	unittest.main()
