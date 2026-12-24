// One native toolbar button: the same mapping as Create > Shipment, with SF International already chosen.
frappe.ui.form.on("Delivery Note", {
	refresh(frm) {
		const doc = frm.doc;
		const shipping = doc.__onload?.shipping_state;
		if (doc.docstatus !== 1 || doc.is_return || doc.status === "Closed" || !shipping
			|| shipping.shipment || shipping.restricted || !frappe.model.can_create("Shipment")) return;
		frm.add_custom_button(__("Create SF Shipment"), () => frm.events.sf_create_shipment(frm));
	},

	sf_create_shipment(frm) {
		if (frm.is_dirty()) {
			frappe.throw(__("You have unsaved changes in this form. Please save before you continue."));
		}
		return frappe.call({
			type: "POST",
			method: "frappe.model.mapper.make_mapped_doc",
			args: {
				method: "erpnext.stock.doctype.delivery_note.delivery_note.make_shipment",
				source_name: frm.doc.name,
			},
			freeze: true,
			callback(r) {
				if (r.exc || !r.message) return;
				// Opens unsaved. Only saving the Shipment books the SF order.
				r.message.service_provider = "顺丰国际";
				frappe.model.sync(r.message);
				frappe.set_route("Form", r.message.doctype, r.message.name);
			},
		});
	},
});
