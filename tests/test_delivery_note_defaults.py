"""What a new SF Shipment takes from its Delivery Note; no site and no SF requests."""

import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_shipping_regressions import Doc, load_shipping


class DeliveryNoteDefaults(unittest.TestCase):
	def setUp(self):
		self.shipping = load_shipping()
		self.items = [Doc(item_code="CHALK", total_weight=86, weight_uom="Gram")]
		self.shipping.frappe.get_doc = Mock(side_effect=lambda *_: Doc(items=self.items))
		self.shipping.frappe.db = Mock()
		self.shipping.frappe.db.get_value.side_effect = lambda _dt, item, _field: item != "SHIPPING-FEE"
		name = "erpnext.stock.doctype.item.item"
		item = types.ModuleType(name)
		item.get_uom_conv_factor = lambda uom, _to: {"Gram": 0.001, "Kg": 1}.get(uom)
		patcher = patch.dict(sys.modules, {name: item})
		patcher.start()
		self.addCleanup(patcher.stop)

	def defaults(self, **kwargs):
		self.shipping._settings_or_none = Mock(return_value=Doc(products=[]))
		self.shipping._sender_from_warehouse = Mock(return_value={})
		self.shipping._apply_saved_sf_receiver = Mock(return_value=({}, False))
		self.shipping._party_from_address = Mock(return_value={})
		self.shipping._fill_receiver_gaps = Mock(return_value={})
		self.shipping._customs_presets = Mock(return_value={})
		self.shipping._product_choices = Mock(return_value=[])
		self.shipping._goods_summary = Mock(return_value="Chalk × 2")
		return self.shipping.get_sf_form_defaults(delivery_notes=["DN-1"], **kwargs)

	def test_contents_and_weight_come_from_the_delivery_note(self):
		result = self.defaults()
		self.assertEqual(result["description_of_content"], "Chalk × 2")
		self.assertEqual(result["form"]["total_weight"], 0.086)

	def test_a_weight_already_on_the_shipment_wins(self):
		self.assertEqual(self.defaults(total_weight=2)["form"]["total_weight"], 2)

	def test_non_stock_lines_are_ignored_but_unknown_goods_weight_is_not_guessed(self):
		self.items.append(Doc(item_code="SHIPPING-FEE"))
		self.assertEqual(self.shipping._net_weight_kg(["DN-1", "DN-1"]), 0.086)
		for extra in (Doc(item_code="TIP"), Doc(item_code="TIP", total_weight=5, weight_uom="Box")):
			self.items[1:] = [extra]
			self.assertEqual(self.shipping._net_weight_kg(["DN-1"]), 0)
			self.assertEqual(self.defaults()["form"]["total_weight"], 0.1)


if __name__ == "__main__":
	unittest.main()
