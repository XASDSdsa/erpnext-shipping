"""Ordering from SF is a step of its own; no site and no SF requests."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_shipping_regressions import ValidationError, load_shipping, make_doc

FORM = {
	"product_code": "10", "product_name": "国际小包", "total_weight": 0.5, "parcel_quantity": 1, "is_battery": 1,
	"declared_value": 20, "ename": "Billiard goods", "cname": "台球", "length": 10, "width": 8, "height": 5,
	"receiver": {"country": "US", "post_code": "75071", "province": "TX", "city": "MCKINNEY", "company": "Shop"},
}


class PlaceOrder(unittest.TestCase):
	def setUp(self):
		self.shipping = s = load_shipping()
		self.doc = make_doc(docstatus=0, status="Draft", shipment_id="", awb_number="", sf_form_json=json.dumps(FORM))
		self.doc.check_permission = Mock()
		s.frappe.get_doc = Mock(return_value=self.doc)
		s._has_field = Mock(return_value=True)
		s._is_sf_shipment = Mock(return_value=True)
		s.is_enabled = Mock(return_value=True)
		for name in ("_require_shipping_mutation", "validate_shipment_delivery_notes", "_require_submitted_delivery_note",
			"_create_order_body_from_form", "_queue_sf_initial_booking"):
			setattr(s, name, Mock())
		s._sender_from_warehouse = Mock(return_value={"contact": "Sender"})
		s._resolve_product = Mock(return_value=("10", "国际小包"))

	def test_books_the_saved_form_once(self):
		self.assertEqual(self.shipping.place_sf_order("SHIP-1"), {"queued": True})
		self.doc.check_permission.assert_called_once_with("write")
		doc, form = self.shipping._queue_sf_initial_booking.call_args.args
		self.assertIs(doc, self.doc)
		self.assertEqual(form["receiver"]["city"], "MCKINNEY")
		self.shipping.create_order.assert_not_called()

	def test_an_incomplete_form_is_refused_before_anything_is_queued(self):
		self.shipping._create_order_body_from_form.side_effect = ValidationError("Please fill")
		with self.assertRaises(ValidationError):
			self.shipping.place_sf_order("SHIP-1")
		self.shipping._queue_sf_initial_booking.assert_not_called()

	def test_a_booked_or_cancelled_shipment_cannot_be_ordered(self):
		for change in ({"shipment_id": "SF1", "awb_number": "SF1"}, {"status": "Cancelled"}):
			with self.subTest(change=change):
				for key, value in change.items():
					setattr(self.doc, key, value)
				with self.assertRaises(ValidationError):
					self.shipping.place_sf_order("SHIP-1")
		self.shipping._queue_sf_initial_booking.assert_not_called()

	def test_estimate_sends_what_the_form_shows_and_a_refusal_is_an_answer(self):
		self.shipping.estimate_price.return_value = {"total": 92.0}
		self.assertEqual(self.shipping.estimate_sf_freight(json.dumps(FORM)), {"total": 92.0})
		body = self.shipping.estimate_price.call_args.args[0]
		self.assertEqual((body["orderExpress"], body["cargoTotalWeight"], body["dcode"], body["dprovince"], body["isBat"]),
			("10", 0.5, "75071", "TX", 1))
		self.shipping.estimate_price.side_effect = ValidationError("预估计价失败")
		self.assertEqual(self.shipping.estimate_sf_freight(json.dumps(FORM)), {"message": "预估计价失败"})

	def test_us_postcode_uses_the_order_page_and_falls_back(self):
		self.shipping.us_postcode.return_value = {"country": "US", "province": "TX", "city": "MCKINNEY", "county": "", "post_code": "75071"}
		self.assertEqual(self.shipping.lookup_sf_postcode("US", "75071-1234")[0]["post_code"], "75071-1234")
		self.shipping.query_postcode.assert_not_called()
		self.shipping.us_postcode.return_value = None
		self.shipping.lookup_sf_postcode("US", "00000")
		self.shipping.lookup_sf_postcode("CA", "K1A0B1")
		self.assertEqual(self.shipping.query_postcode.call_count, 2)


def test_only_the_open_platform_gets_the_parcel_size():
	root = Path(__file__).resolve().parents[1] / "erpnext_shipping/sf_international"
	assert 'key != "parcelDimensions"' in (root / "client.py").read_text()
	assert 'out[f"parcelTotal{side.title()}"]' in (root / "openapi.py").read_text()
