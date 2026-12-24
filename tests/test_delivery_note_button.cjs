const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

const source = fs.readFileSync(`${__dirname}/../erpnext_shipping/public/js/sf_international_delivery_note.js`, "utf8");

function harness(doc = {}, { can_create = true, dirty = false } = {}) {
	const h = { buttons: {}, calls: [], synced: [], routes: [] };
	vm.runInNewContext(source, {
		__: (value) => value,
		frappe: {
			ui: { form: { on(_doctype, events) { h.events = events; } } },
			model: { can_create: () => can_create, sync: (value) => h.synced.push(value) },
			call: (options) => h.calls.push(options),
			set_route: (...route) => h.routes.push(route),
			throw(message) { throw new Error(message); },
		},
	});
	h.frm = {
		doc: { name: "DN-1", docstatus: 1, status: "To Bill", __onload: { shipping_state: {} }, ...doc },
		events: h.events, is_dirty: () => dirty,
		add_custom_button(label, action, group) { h.buttons[label] = { action, group }; },
	};
	h.events.refresh(h.frm);
	return h;
}

test("the button opens the native mapping with SF chosen and saves nothing", () => {
	const h = harness();
	const button = h.buttons["Create SF Shipment"];
	assert.equal(button.group, undefined);
	button.action();
	assert.equal(h.calls.length, 1);
	assert.equal(h.calls[0].method, "frappe.model.mapper.make_mapped_doc");
	assert.equal(h.calls[0].args.source_name, "DN-1");
	h.calls[0].callback({ message: { doctype: "Shipment", name: "new-1" } });
	assert.equal(h.synced[0].service_provider, "顺丰国际");
	assert.deepEqual(h.routes, [["Form", "Shipment", "new-1"]]);
	assert.equal(h.calls.length, 1);
});

test("a failed mapping opens nothing and unsaved edits are refused", () => {
	const h = harness();
	h.buttons["Create SF Shipment"].action();
	h.calls[0].callback({ exc: "x" });
	assert.equal(h.routes.length, 0);
	assert.throws(() => harness({}, { dirty: true }).buttons["Create SF Shipment"].action(), /unsaved/);
});

test("no button before submission, on returns, closed notes, existing Shipments or without permission", () => {
	for (const args of [
		[{ docstatus: 0 }], [{ docstatus: 2 }], [{ is_return: 1 }], [{ status: "Closed" }], [{ __onload: undefined }],
		[{ __onload: { shipping_state: { shipment: "SHIP-1" } } }],
		[{ __onload: { shipping_state: { restricted: true } } }],
		[{}, { can_create: false }],
	]) assert.deepEqual(harness(...args).buttons, {});
});
