import frappe
from frappe import _
from frappe.model.document import Document

from erpnext_shipping.sf_international.sf_label_rules import LabelInputError, validate_sf_address


class SFInternationalSettings(Document):
	def validate(self):
		self.validate_sender()
		if not self.enabled:
			return
		token = ""
		try:
			from frappe.utils.password import get_decrypted_password

			token = (
				get_decrypted_password(
					self.doctype, self.name, "iuop_token", raise_exception=False
				)
				or get_decrypted_password(
					self.doctype, self.name, "pms_token", raise_exception=False
				)
				or ""
			).strip()
		except Exception:
			token = ""
		if not token and not (self.iuop_token or "").strip() and not (self.pms_token or "").strip():
			frappe.throw(_("Please fill {0}").format("IUOP Token"))
		if self.customer_code:
			self.customer_code = self.customer_code.strip()
		if self.username:
			self.username = self.username.strip()
		if self.userid_mod_10:
			self.userid_mod_10 = str(self.userid_mod_10).strip()
		if not self.products:
			frappe.throw(_("Please add at least one IUOP product (numeric code such as 10)."))
		for row in self.products:
			code = str(row.product_code or "").strip()
			if code.upper().startswith("INT"):
				frappe.throw(
					_("Product {0} uses an Open API INT code. Use IUOP numeric codes such as 10 / 29 / 72.").format(
						code
					)
				)

	def validate_sender(self):
		"""The preset sender replaces the pickup address as a whole, so a half filled one is refused here, not at booking."""
		place = ("sender_contact", "sender_phone", "sender_province", "sender_city", "sender_county", "sender_post_code", "sender_address")
		for field in place:
			self.set(field, str(self.get(field) or "").strip())
		if not any(self.get(field) for field in place):
			return
		optional = ("sender_county", "sender_post_code")
		missing = [_(self.meta.get_label(field)) for field in place if field not in optional and not self.get(field)]
		if missing:
			frappe.throw(_("Please fill {0}").format("、".join(missing)))
		try:
			validate_sf_address(self.sender_address, _("Sender Address"))
		except LabelInputError as exc:
			frappe.throw(str(exc))

	def on_update(self):
		frappe.cache().delete_value("sf_international_access_token")
		frappe.cache().delete_value("sf_international_access_token:sit")
		frappe.cache().delete_value("sf_international_access_token:prod")
