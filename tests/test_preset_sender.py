"""The sender preset in SF settings; no site and no SF requests."""

import csv
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_install_compat import load_install
from test_shipping_regressions import Doc, ValidationError, load_shipping, make_doc

PRESET = dict(
	sender_company="Example Co", sender_contact="Li Lei", sender_phone="138 0000 0000", sender_email="",
	sender_province="Hubei", sender_city="Wuhan", sender_county="Wuchang", sender_post_code="430 000", sender_address="1 Test Road",
)


class PresetSender(unittest.TestCase):
	def setUp(self):
		self.shipping = load_shipping()
		self.shipping.frappe.db = Mock()
		self.shipping.frappe.db.get_value.return_value = None
		self.shipping.frappe.get_all = Mock(return_value=[])
		self.shipping.frappe.get_list = Mock(return_value=[])
		self.shipping._has_field = Mock(return_value=True)
		self.use(PRESET)
		self.doc = make_doc(shipment_id="", awb_number="", pickup_address_name=None, pickup_address=None, pickup_from_type="Company", service_provider="顺丰国际")

	def use(self, values):
		self.shipping._settings_or_none = Mock(return_value=Doc(**values))

	def test_preset_is_the_whole_sender_and_reaches_the_order(self):
		self.shipping._address_row = Mock(side_effect=AssertionError("no Address lookup"))
		for address in (None, "Some Address"):
			self.doc.pickup_address_name = address
			sender = self.shipping._sender_from_warehouse(doc=self.doc)
			self.assertEqual(sender["address_name"], address or "")
			self.assertEqual(
				[sender[key] for key in ("company", "contact", "phone", "country", "province", "city", "county", "post_code", "address")],
				["Example Co", "Li Lei", "13800000000", "CN", "Hubei", "Wuhan", "Wuchang", "430000", "1 Test Road"],
			)
		self.shipping.get_settings.return_value = Doc(**PRESET, products=[], declared_currency="CNY")
		self.shipping._resolve_product = Mock(return_value=("10", "国际小包"))
		receiver = {"contact": "Jo", "phone": "1", "country": "US", "province": "TX", "city": "Tyler", "address": "1 Main St"}
		self.doc.total_weight = 1
		body, _code, _name = self.shipping._create_order_body_from_form(self.doc, {"sender": sender, "receiver": receiver})
		info = body["pieceorderAddressInfo"]
		self.assertEqual(
			[info[key] for key in ("jCompany", "jContact", "jTel", "jMobile", "jProvince", "jCity", "jCounty", "jPostCode", "jAddress", "jDeparture")],
			["Example Co", "Li Lei", "13800000000", "13800000000", "Hubei", "Wuhan", "Wuchang", "430000", "1 Test Road", "CN"],
		)

	def test_company_only_settings_keep_using_the_address(self):
		self.use({"sender_company": "Example Co", "sender_email": ""})
		self.shipping._party_from_address = Mock(return_value={"contact": "Warehouse", "phone": "12345678", "address": "Warehouse Road"})
		self.doc.pickup_address_name = "Some Address"
		sender = self.shipping._sender_from_warehouse(doc=self.doc)
		self.assertEqual((sender["company"], sender["contact"], sender["address"]), ("Example Co", "Warehouse", "Warehouse Road"))

	def test_only_sf_orders_with_a_preset_may_skip_the_pickup_address(self):
		self.shipping.validate_phone(self.doc)
		self.shipping._require_pickup_address(self.doc)
		self.doc.service_provider = self.doc.carrier = "Other"
		with self.assertRaisesRegex(ValidationError, "Please fill"):
			self.shipping.validate_phone(self.doc)
		self.doc.pickup_address_name = "Some Address"
		self.shipping.validate_phone(self.doc)
		self.use({})
		self.doc.pickup_address_name = None
		with self.assertRaisesRegex(ValidationError, "Please fill"):
			self.shipping._require_pickup_address(self.doc)

	def test_pickup_text_is_escaped(self):
		self.use({**PRESET, "sender_address": "1 <b>Road"})
		self.assertIn("1 &lt;b&gt;Road", self.shipping._preset_sender_text())

	def test_every_translation_row_has_one_source_and_one_target(self):
		path = Path(__file__).resolve().parents[1] / "erpnext_shipping/translations/zh.csv"
		with path.open(encoding="utf-8", newline="") as file:
			self.assertEqual([row for row in csv.reader(file) if row and len(row) not in (2, 3)], [])
			file.seek(0)
			rows = {row[0]: row[1] for row in csv.reader(file) if row}
		hint = "Sender comes from SF settings. Without one there, it follows the pickup address."
		self.assertTrue(rows[hint].startswith("寄件人"))

	def test_native_field_stays_mandatory_for_other_carriers(self):
		module, _frappe, setter = load_install()
		with patch.dict(sys.modules, module._test_modules):
			module.ensure_optional_pickup_address()
		self.assertEqual([call.args[2:4] for call in setter.call_args_list], [
			("reqd", "0"), ("mandatory_depends_on", 'eval:doc.service_provider !== "顺丰国际"'),
		])


class SettingsSender(unittest.TestCase):
	def load(self, values):
		import importlib.util

		root = Path(__file__).resolve().parents[1]
		frappe = types.ModuleType("frappe")
		frappe._ = lambda value: value

		def throw(message, *args, **kwargs):
			raise ValidationError(message)

		frappe.throw = throw
		document = types.ModuleType("frappe.model.document")

		class Document(Doc):
			meta = types.SimpleNamespace(get_label=lambda field: field)

			def set(self, field, value):
				setattr(self, field, value)

		document.Document = Document
		spec = importlib.util.spec_from_file_location(
			"settings_under_test", root / "erpnext_shipping/sf_international/doctype/sf_international_settings/sf_international_settings.py"
		)
		module = importlib.util.module_from_spec(spec)
		with patch.dict(sys.modules, {"frappe": frappe, "frappe.model": types.ModuleType("frappe.model"), "frappe.model.document": document}):
			spec.loader.exec_module(module)
		return module.SFInternationalSettings(**values)

	def test_empty_full_and_half_filled(self):
		self.load({"sender_company": "Example Co"}).validate_sender()
		doc = self.load({**PRESET, "sender_contact": " Li Lei "})
		doc.validate_sender()
		self.assertEqual(doc.sender_contact, "Li Lei")
		self.load({**PRESET, "sender_county": "", "sender_post_code": ""}).validate_sender()
		for field in ("sender_contact", "sender_phone", "sender_province", "sender_city", "sender_address"):
			with self.subTest(field=field), self.assertRaisesRegex(ValidationError, field):
				self.load({**PRESET, field: " "}).validate_sender()
		with self.assertRaisesRegex(ValidationError, "60"):
			self.load({**PRESET, "sender_address": "x" * 61}).validate_sender()


if __name__ == "__main__":
	unittest.main()
