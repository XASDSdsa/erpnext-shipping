# SF International provider

`erpnext_shipping.sf_international` owns SF API calls, address lookup, labels,
tracking, cancellation/interception, replacement history and freight accounting.
ERPNext owns the native Shipment/Delivery Note lifecycle and manual carriers.
LetMeShip and SendCloud continue to use their existing Shipping modules.

The native Shipment chooses a carrier. Shipping registers the SF adapter and
form extension once. A first Shipment save validates locally, inserts its parent
record and then queues SF booking with `enqueue_after_commit`; no network POST
runs before the parent transaction commits. An attempted request is never treated
as a confirmed booking/cancellation/settlement. Historical waybills and freight
journals remain linked to their original carrier numbers.

Flow tools live in `flow.integrations.erpnext`. They use the provider's
`reviewed_booking` contract to validate the approved ledger, current actor,
Delivery Note, recipient, package dimensions and exact carrier request immediately
before booking. The provider has no Flow imports and does not modify Agents.

## Official open platform and Token

`openapi.py` is SF's official API; `client.py` picks the door. With **Use Official API** on:

| Function | Goes through |
| --- | --- |
| Booking | official (`IECS_CREATE_ORDER`); product 198 is not in SF's list and stays on the Token |
| Label PDF | official (`IECS_PRINT_ORDER`), Token if that fails |
| Cancellation request | official (`IECS_CANCEL_ORDER`) for labels booked there, Token otherwise |
| Freight bill | official (`IECS_QUERY_WEIGHT_FREIGHT`); SF leaves amounts empty for monthly accounts, then Token |
| Cancellation status, order lookup, route, regions and postcodes | Token (no permission) |

A booking is sent through one door only and never repeated through the other. **Use Test Environment** uses SF's sandbox
and its published test keys; anything that needs the Token stops instead of touching real orders.

## Sender

**Sender Defaults** in SF International Settings is the sender of every SF order. It is used whole when its address is filled, and
the Shipment then needs no pickup address. With an empty address there, the pickup or warehouse Address is used as before.
Other carriers always need a pickup address.

## From the Delivery Note

Use ERPNext's own **Create > Shipment** and choose 顺丰国际 as the service provider. An empty Description of Content and
the net weight in Kg are filled from the Delivery Note. Packaging is not included, and the weight is left empty when a stock item
has no weight.

## Ordering

The form follows SF's own 单票下单 page and is built from Frappe's controls. Native sections that repeat it are hidden
while the order is prepared, unless something in them is still missing.

1. **Save** keeps a draft. It never contacts SF to order.
2. **Place SF Order** saves, shows what will be sent, and books only after confirmation.
3. **Submit** works once the waybill is there; then print the label.

When SF refuses an order, its reason is shown and the draft can be corrected and ordered again. When the outcome is
unknown, the Shipment stays locked until the waybill history is checked, so nothing is booked twice.

A US postcode fills in state and city, and the freight estimate follows the form. Both use the merchant backend's Token.

## Schema and migration

The three DocTypes keep their original names and `SF International` module:
SF International Settings, SF International Product, and SF Waybill. Shipping
becomes their sole app owner. Existing settings/password keys and history are
preserved. PayPal and generic business tools are not part of this provider.

`custom_fields.json` captures the verified 42-field SF contract, including hidden
historical fields. Freight status retains old values `未结算`/`已结算` and accepts
`待核实`/`账单已取得`, which the current freight synchronizer actually writes.
Schema changes do not rewrite freight facts or create accounting documents.

Fresh installation creates provider metadata and seeds an empty product list.
Migration of an existing deployment uses the separate reviewed ownership
migration; it must not run old SF business repairs or blind app uninstall.

The shipping settings sidebar links to SF International Settings. Future
carriers should register their own module, adapter and fields through the same
native hooks, without importing or modifying this SF implementation.

## Shipment page

`install.ensure_logistics_section` puts one Logistics section first on Shipment (a `field_order` property setter, so Customize Form can change or reset it): carrier, status, then the SF form. Run `install.sync_metadata` once after updating.

- One next step is offered at a time: Place SF Order, then Submit, then Print Label and Ship.
- Typed values are kept in `sf_form_json` on the unsaved document. State on `frm` is cleared per document (`sf_reset_for_doc`), because Frappe reuses one form object for every Shipment.
- An unknown weight stays empty and an order without one is refused.
- When SF gives no answer, `waybill.release_unanswered_booking` reopens the draft after the user has checked SF's site.
