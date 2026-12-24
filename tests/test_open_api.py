"""The official open platform client; no site and no live SF requests."""

import base64
import importlib.util
import json
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

FOLDER = Path(__file__).resolve().parents[1] / "erpnext_shipping" / "sf_international"
WEB = {
	"pieceorderBaseInfo": {
		"userOrderid": "SFW-1", "totalWeight": "0.6", "expressType": "72", "isBat": 0, "declaredValueCurrency": "USD",
		"totalDeclaredValue": 20, "purchaseCurrency": "USD", "purchaseTotal": "20.00",
	},
	"pieceorderAddressInfo": {
		"dContact": "Jo Smith", "dCountry": "US", "dProvince": "TX", "dCity": "Tyler", "dPostCode": "75701", "dTel": "9035550100",
		"dAddress": "1 Main St", "jCompany": "Marlin", "jContact": "Li", "jProvince": "Hubei", "jCity": "Wuhan", "jPostCode": "430000",
		"jTel": "13800000000", "jMobile": "13800000000", "jAddress": "2 Road", "jDeparture": "CN",
	},
	"pieceorderHscodeInfos": [
		{"ename": "Billiard chalk", "cname": "巧克粉", "parcelQuantity": "3", "declaredValue": "20", "totalPrice": "20.00", "hsCode": "9504200090", "weight": 0.6}
	],
	"isDocall": 0,
}


@pytest.fixture
def sf(monkeypatch):
	kept = {}
	frappe = types.ModuleType("frappe")
	frappe._ = lambda value: value

	def throw(message, *args, **kwargs):
		raise ValueError(message)

	frappe.throw = throw
	frappe.log_error = Mock()
	frappe.db = Mock()
	frappe.db.get_value.return_value = None
	frappe.cache = lambda: SimpleNamespace(
		get_value=lambda name, expires=False: kept.get(name), set_value=lambda name, value, expires_in_sec=None: kept.update({name: value})
	)
	settings = SimpleNamespace(use_open_api=1, use_test_environment=0, app_key="a" * 32, username="shop", customer_code="C", userid_mod_10="1")
	frappe.get_single = lambda name: settings
	password = types.ModuleType("frappe.utils.password")
	key = base64.b64encode(bytes(range(32))).decode().rstrip("=")
	password.get_decrypted_password = lambda d, n, field, **k: key if field == "encoding_aes_key" else "secret"
	package = types.ModuleType("sfpkg")
	package.__path__ = [str(FOLDER)]
	for name, module in {"frappe": frappe, "frappe.utils": types.ModuleType("frappe.utils"), "frappe.utils.password": password, "sfpkg": package}.items():
		monkeypatch.setitem(sys.modules, name, module)

	def load(name):
		spec = importlib.util.spec_from_file_location(f"sfpkg.{name}", FOLDER / f"{name}.py")
		module = importlib.util.module_from_spec(spec)
		monkeypatch.setitem(sys.modules, f"sfpkg.{name}", module)
		setattr(package, name, module)
		spec.loader.exec_module(module)
		return module

	api = load("openapi")
	client = load("client")
	seen = SimpleNamespace(calls=[], logins=0, web=[], answers=[])

	def get(url, **kwargs):
		if url.endswith("/token"):
			seen.logins += 1
			return SimpleNamespace(json=lambda: {"apiResultCode": 0, "apiResultData": {"accessToken": f"t{seen.logins}", "expireIn": 7200}})
		return SimpleNamespace(content=b"%PDF-1.4", status_code=200)

	def post(url, **kwargs):
		if not url.endswith("/dispatch"):
			seen.web.append(url)
			return SimpleNamespace(status_code=200, text="{}", json=lambda: {"code": 200, "data": {"trackingNo": "SF-WEB", "items": []}})
		keys = api.credentials(settings)
		head = kwargs["headers"]
		assert head["signature"] == api.signature(head["token"], head["timestamp"], head["nonce"], kwargs["data"])
		seen.calls.append((url, head["msgType"], json.loads(api.decrypt(kwargs["data"], keys))))
		answer = seen.answers.pop(0)
		if isinstance(answer, Exception):
			raise answer
		if "apiResultCode" not in answer:
			answer = {"apiResultCode": 0, "apiResultData": api.encrypt(json.dumps(answer), keys)}
		return SimpleNamespace(status_code=200, json=lambda: answer)

	monkeypatch.setattr(api.requests, "get", get)
	monkeypatch.setattr(api.requests, "post", post)
	return SimpleNamespace(api=api, client=client, settings=settings, seen=seen, frappe=frappe)


def test_reads_what_sf_sample_code_encrypts(sf):
	# From SF's own Python sample (document 106).
	keys = {"app_key": "76a5c52b9027505f4fcc4c358fb58211", "aes_key": "dcLutUPXvxDjzVDgLV0SsAI5UAxmEloNHEZVtgxnvuA"}
	text = '{"sfWaybillNo":"SF1","cName":"巧克粉"}'
	assert sf.api.decrypt(sf.api.encrypt(text, keys), keys) == text


def test_booking_goes_official_and_keeps_the_shape(sf):
	sf.seen.answers = [{"success": True, "data": {"sfWaybillNo": "SF6043", "customerOrderNo": "SFW-1"}}]
	payload = sf.client.create_order(WEB)
	assert payload["data"]["trackingNo"] == "SF6043" and payload["sf_channel"] == "openapi"
	url, kind, body = sf.seen.calls[0]
	assert url.startswith("https://api-ifsp.sf.global/") and kind == "IECS_CREATE_ORDER"
	assert body["interProductCode"] == "INT0263" and body["customerOrderNo"] == "SFW-1" and body["apiUsername"] == "shop"
	line = body["parcelInfoList"][0]
	assert line["amount"] * line["quantity"] <= body["declaredValue"] == 20 and line["weight"] == 0.2
	assert "email" not in body["receiverInfo"]
	assert not sf.seen.web


@pytest.mark.parametrize("answer", [{"success": False, "code": "9704", "msg": "not open"}, TimeoutError("slow"), {"apiResultCode": 504, "apiErrorMsg": "busy"}])
def test_failed_booking_is_never_sent_twice(sf, answer):
	sf.seen.answers = [answer]
	with pytest.raises(Exception):
		sf.client.create_order(WEB)
	assert len(sf.seen.calls) == 1 and not sf.seen.web


def test_stale_token_is_renewed_once(sf):
	stale = {"apiResultCode": 500, "apiErrorMsg": "Access denied, token invalid"}
	sf.seen.answers = [stale, {"success": True, "data": {"sfWaybillNo": "SF1"}}]
	assert sf.client.create_order(WEB)["data"]["trackingNo"] == "SF1" and sf.seen.logins == 2
	sf.seen.answers = [stale, stale]
	with pytest.raises(Exception):
		sf.client.create_order(WEB)


def test_product_without_official_code_and_switch_off_use_the_token(sf):
	web = {**WEB, "pieceorderBaseInfo": {**WEB["pieceorderBaseInfo"], "expressType": "198"}}
	assert sf.client.create_order(web)["data"]["trackingNo"] == "SF-WEB"
	sf.settings.use_open_api = 0
	assert sf.client.create_order(WEB)["data"]["trackingNo"] == "SF-WEB" and not sf.seen.calls


def test_sandbox_never_touches_real_orders(sf):
	sf.settings.use_test_environment, sf.settings.use_open_api = 1, 0
	sf.seen.answers = [{"success": True, "data": {"sfWaybillNo": "SF-TEST"}}]
	sf.client.create_order(WEB)
	url, _, body = sf.seen.calls[0]
	assert url.startswith("http://api-ifsp-sit.sf.global/") and body["apiUsername"] == "popsandBox"
	web = {**WEB, "pieceorderBaseInfo": {**WEB["pieceorderBaseInfo"], "expressType": "198"}}
	for ask in (lambda: sf.client.create_order(web), lambda: sf.client.query_order("SF1"), lambda: sf.client.cancel_order("SF1")):
		with pytest.raises(ValueError, match="test environment"):
			ask()
	assert not sf.seen.web


def test_label_official_then_token(sf):
	sf.seen.answers = [{"success": True, "data": {"url": "https://x/label.pdf"}}, {"success": False, "msg": "no"}]
	assert sf.client.label_pdf("SF1").startswith(b"%PDF")
	assert sf.client.label_pdf("SF1") is None


def test_cancel_only_uses_official_for_labels_booked_there(sf):
	sf.client.cancel_order("SF1")
	assert sf.seen.web and not sf.seen.calls
	sf.frappe.db.get_value.return_value = SimpleNamespace(name="SFW-1", carrier_create_payload='{"sf_channel": "openapi"}')
	sf.seen.answers = [{"success": True, "code": "200"}]
	sf.client.cancel_order("SF1")
	assert sf.seen.calls[0][1:] == ("IECS_CANCEL_ORDER", {"sfWaybillNo": "SF1", "customerOrderNo": "SFW-1", "cancelReason": "取消"})


def test_freight_adds_up_and_falls_back_when_sf_leaves_it_empty(sf):
	sf.seen.answers = [
		{"success": True, "data": [{"sfWaybillNo": "SF1", "freight": 52.2, "tariff": 3, "clearance": None, "clearanceService": 0}]},
		{"success": True, "data": [{"sfWaybillNo": "SF1", "freight": None}]},
	]
	item = sf.client.query_case_orders("SF1")["data"]["items"][0]
	assert float(item["payAmount"]) == 55.2 and item["currency"] == "CNY" and not sf.seen.web
	sf.client.query_case_orders("SF1")
	assert sf.seen.web
