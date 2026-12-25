const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

const source = fs.readFileSync(`${__dirname}/../erpnext_shipping/public/js/sf_international_shipment.js`, "utf8");

function harness(doc = {}) {
	const h = { calls: [], confirms: [], messages: [], buttons: [], hidden: {}, saves: 0 };
	vm.runInNewContext(source, {
		erpnext: { shipment: { carriers: {}, register_carrier(name, carrier) { this.carriers[name] = carrier; } } },
		__: (value) => value, cint: (value) => Number(value) || 0, flt: (value) => Number(value) || 0,
		setTimeout() {}, clearTimeout() {},
		frappe: {
			ui: { form: { on(_doctype, events) { h.events = events; } } },
			utils: { escape_html: (value) => String(value ?? "") },
			call: (options) => h.calls.push(options),
			confirm: (message, yes) => h.confirms.push({ message, yes }),
			msgprint: (message) => h.messages.push(message),
		},
	});
	h.frm = {
		doc: { name: "SHIP-1", docstatus: 0, service_provider: "顺丰国际", ...doc },
		events: h.events, dirty_now: false,
		is_new: () => false, is_dirty: () => h.frm.dirty_now,
		page: { clear_primary_action() { h.primary_cleared = true; } },
		dashboard: { clear_headline() { h.headlines = []; }, set_headline(text) { (h.headlines ||= []).push(text); } },
		reload_doc() { h.reloads = (h.reloads || 0) + 1; },
		async save() { h.saves += 1; h.frm.dirty_now = !!h.save_fails; },
		fields_dict: { heading_pickup_from: {}, parcels_section: {}, shipment_details_section: {} },
		set_df_property(name, _prop, value) { h.hidden[name] = value; },
		remove_custom_button() {},
		add_custom_button(label) { h.buttons.push(label); return { addClass() {} }; },
	};
	return h;
}

test("every value the form reads has a control, and the sender is locked", () => {
	const h = harness();
	const fields = h.events.sf_detail_fields(h.frm, {
		stored: { product_name: "国际小包" }, sender: { contact: "S" }, receiver: { contact: "R", post_code: "75071" },
		products: [{ product_name: "国际小包" }], locked: false, sender_locked: true,
	});
	const keys = new Map(fields.filter((df) => df.sf_key).map((df) => [df.sf_key, df]));
	const read = source.slice(source.indexOf("sf_read_form(frm) {"));
	for (const [, key] of read.slice(0, read.indexOf("\n	},")).matchAll(/data-sf-([a-z]+)\]"/g)) assert.ok(keys.has(key), key);
	assert.equal(keys.get("d-contact").sf_value, "R");
	assert.equal(keys.get("d-postcode").sf_value, "75071");
	for (const [key, df] of keys) assert.equal(df.sf_locked, key.startsWith("j-"), key);
});

test("the order button is only on an unbooked SF draft, saved or not", () => {
	for (const [doc, expected] of [
		[{}, 1], [{ docstatus: 1 }, 0], [{ shipment_id: "SF1" }, 0], [{ service_provider: "DHL" }, 0],
		[{ sf_waybill_pending_record: "WB-1" }, 0], [{ sf_intercept_status: "x" }, 0],
	]) {
		const h = harness(doc);
		h.events.sf_add_order_button(h.frm);
		assert.equal(h.buttons.length, expected, JSON.stringify(doc));
	}
	const h = harness();
	h.frm.is_new = () => true;
	h.events.sf_add_order_button(h.frm);
	assert.equal(h.buttons.length, 1);
});

test("nothing of the last Shipment reaches the next one", () => {
	const h = harness({ shipment_id: "SF1" });
	h.events.sf_reset_for_doc(h.frm);
	Object.assign(h.frm, { _sf_existing_waybill: "SF1", _sf_entry_mode: "booked", _sf_data: {}, _sf_user_edited: true });
	h.events.sf_reset_for_doc(h.frm);
	assert.equal(h.frm._sf_existing_waybill, "SF1");
	h.frm.doc = { name: "new-1", docstatus: 0, service_provider: "顺丰国际" };
	h.frm.fields_dict = {};
	h.events.sf_host = () => ({ length: 0, find: () => ({ val() {} }) });
	h.events.sf_apply_existing_waybill(h.frm);
	assert.equal(h.frm.doc.shipment_id, undefined);
	for (const key of ["_sf_existing_waybill", "_sf_entry_mode", "_sf_data", "_sf_user_edited"]) assert.equal(h.frm[key], null);
});

test("typed values are kept on an unsaved document only", () => {
	const h = harness({ sf_form_json: '{"total_weight":"0.5"}' });
	assert.deepEqual({ ...h.events.sf_typed_form(h.frm) }, {});
	h.frm.dirty_now = true;
	assert.equal(h.events.sf_typed_form(h.frm).total_weight, "0.5");
	h.frm.doc.shipment_id = "SF1";
	assert.deepEqual({ ...h.events.sf_typed_form(h.frm) }, {});
});

test("one next step: order before submit, submit once the waybill is there", () => {
	let h = harness();
	h.events.sf_show_next_step(h.frm);
	assert.deepEqual([h.buttons.length, h.primary_cleared, h.headlines.length], [1, true, 1]);
	h = harness({ shipment_id: "SF1" });
	h.events.sf_show_next_step(h.frm);
	assert.deepEqual([h.buttons.length, h.primary_cleared, h.headlines.length], [0, undefined, 1]);
});

test("a submitted Shipment with a number cannot be turned into an SF one", () => {
	const h = harness({ docstatus: 1, shipment_id: "X1" });
	h.frm.fields_dict = {};
	h.events.service_provider(h.frm);
	assert.equal(h.reloads, 1);
	assert.equal(h.calls.length, 0);
});

test("ordering saves first, asks, and only then calls the server", async () => {
	const h = harness({ sf_form_json: JSON.stringify({ receiver: { contact: "Jane" }, product_name: "国际小包" }) });
	h.frm.dirty_now = true;
	await h.events.sf_place_order(h.frm);
	assert.equal(h.saves, 1);
	assert.equal(h.calls.length, 0);
	assert.match(h.confirms[0].message, /Jane/);
	h.confirms[0].yes();
	assert.equal(h.calls.length, 1);
	assert.match(h.calls[0].method, /place_sf_order$/);
	assert.equal(h.calls[0].args.shipment, "SHIP-1");
});

test("a failed save or an empty required field orders nothing", async () => {
	const h = harness();
	h.frm.dirty_now = h.save_fails = true;
	await h.events.sf_place_order(h.frm);
	assert.equal(h.confirms.length, 0);
	h.frm._sf_group = { fields_dict: {}, fields_list: [{ df: { reqd: 1, sf_key: "d-city", label: "城市" }, $input: { val: () => " " } }] };
	await h.events.sf_place_order(h.frm);
	assert.equal(h.saves, 1);
	assert.match(h.messages[0].message, /城市/);
});

test("native sections stay visible while something in them is missing", () => {
	const full = { delivery_address_name: "A", value_of_goods: 1, pickup_date: "d", pickup_from: "a", pickup_to: "b", description_of_content: "c" };
	const h = harness(full);
	h.events.sf_toggle_native_sections(h.frm, true);
	assert.deepEqual(h.hidden, { heading_pickup_from: 1, parcels_section: 1, shipment_details_section: 1 });
	h.frm.doc.description_of_content = h.frm.doc.delivery_address_name = "";
	h.events.sf_toggle_native_sections(h.frm, true);
	assert.deepEqual(h.hidden, { heading_pickup_from: 0, parcels_section: 1, shipment_details_section: 0 });
	h.events.sf_toggle_native_sections(h.frm, false);
	assert.deepEqual(Object.values(h.hidden), [0, 0, 0]);
});
