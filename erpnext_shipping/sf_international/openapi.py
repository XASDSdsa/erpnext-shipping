"""SF International open platform (official API): https://openapi-portal.sf.global/document

Only the calls this account has permission for: booking, label, cancellation and weight/freight of e-commerce (IECS) orders.
Everything else stays with the merchant backend in client.py.

``Use Official API`` turns it on. ``Use Test Environment`` sends every call to SF's sandbox with the test credentials SF publishes for it (document 171), so
nothing booked there is a real order and the live keys are not used.
"""

import base64
import hashlib
import json
import os
import struct
import time
import uuid
from decimal import ROUND_DOWN, Decimal

import frappe
import requests
from frappe import _
from frappe.utils.password import get_decrypted_password

PROD = "https://api-ifsp.sf.global/openapi/api"
SANDBOX = "http://api-ifsp-sit.sf.global/openapi/api"
# Published by SF for everyone: https://openapi-portal.sf.global/document?firstMenu=GUIDE&secondMenu=171
SANDBOX_KEYS = {
	"app_key": "cdd169d87a4698d314754a79f180308a",
	"app_secret": "69fb3e868a45d0bdd5b0de0ea1db6ece",
	"aes_key": "oI1YdU1cb1YC70HVjZRa3wXBLUsrIUYr5lDh0gFrMbe",
	"username": "popsandBox",
}

# Merchant backend product code -> open platform code (document 61). 198 国际电商专递-丰选 is not in SF's list.
PRODUCTS = {
	"10": "INT0054",
	"29": "INT0255",
	"72": "INT0263",
	"74": "INT0257",
	"96": "INT0554",
	"19": "INT0627",
	"87": "INT0655",
	"600": "INT0678",
	"366": "INT0822",
}


class NotAccepted(Exception):
	"""SF answered and refused; nothing was created or changed."""


def is_sandbox(settings) -> bool:
	return str(getattr(settings, "use_test_environment", 0) or 0) == "1"


def credentials(settings) -> dict | None:
	"""The keys to sign with, or None when the open platform is off or not set up."""
	if is_sandbox(settings):
		return {**SANDBOX_KEYS, "url": SANDBOX}
	if str(getattr(settings, "use_open_api", 0) or 0) != "1":
		return None

	def secret(field):
		value = get_decrypted_password(
			"SF International Settings", "SF International Settings", field, raise_exception=False
		)
		return str(value or "").strip()

	keys = {
		"app_key": str(getattr(settings, "app_key", "") or "").strip(),
		"app_secret": secret("app_secret"),
		"aes_key": secret("encoding_aes_key"),
		"username": str(getattr(settings, "username", "") or "").strip(),
	}
	return {**keys, "url": PROD} if all(keys.values()) else None


def supports(settings, product_code) -> bool:
	return str(product_code) in PRODUCTS and credentials(settings) is not None


# --- envelope: AES-256-CBC over [16 random][length][json][appKey], PKCS7 to 32, SHA-256 signature (document 106) ---


def _cipher(aes_key: str):
	from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

	key = base64.b64decode(aes_key + "=")
	return Cipher(algorithms.AES(key), modes.CBC(key[:16]))


def encrypt(text: str, keys: dict) -> str:
	raw = text.encode()
	data = os.urandom(8).hex().encode() + struct.pack(">I", len(raw)) + raw + keys["app_key"].encode()
	pad = 32 - len(data) % 32
	encryptor = _cipher(keys["aes_key"]).encryptor()
	return base64.b64encode(encryptor.update(data + bytes([pad]) * pad) + encryptor.finalize()).decode()


def decrypt(text: str, keys: dict) -> str:
	decryptor = _cipher(keys["aes_key"]).decryptor()
	data = decryptor.update(base64.b64decode(text)) + decryptor.finalize()
	size = struct.unpack(">I", data[16:20])[0]
	return data[20 : 20 + size].decode()


def signature(token: str, timestamp: str, nonce: str, encrypted: str) -> str:
	return hashlib.sha256("".join(sorted([token, timestamp, nonce, encrypted])).encode()).hexdigest()


# --- calls ---


def _token(keys: dict, *, renew: bool = False) -> str:
	"""Valid for 2 hours, and a new one ends the old one, so it is shared by all workers."""
	cache, name = frappe.cache(), "sf_openapi_token:" + hashlib.sha256(keys["app_key"].encode()).hexdigest()[:16]
	kept = None if renew else cache.get_value(name, expires=True)
	if kept:
		return kept
	try:
		response = requests.get(
			f"{keys['url']}/token",
			params={"appKey": keys["app_key"], "appSecret": keys["app_secret"]},
			headers={"lang": "zh-CN"},
			timeout=20,
		)
		answer = response.json()
	except Exception as exc:
		# The secret is in the address: never let the original message out.
		raise NotAccepted(_("SF open platform login failed ({0}).").format(type(exc).__name__)) from None
	data = answer.get("apiResultData") or {}
	if answer.get("apiResultCode") != 0 or not data.get("accessToken"):
		raise NotAccepted(
			_("SF open platform login refused [{0}]: {1}").format(answer.get("apiResultCode"), answer.get("apiErrorMsg") or "")
		)
	life = max(60, int(data.get("expireIn") or 7200) - 300)
	cache.set_value(name, data["accessToken"], expires_in_sec=life)
	return data["accessToken"]


def call(msg_type: str, body: dict, settings, *, timeout: int = 60) -> dict:
	"""One business call. NotAccepted: SF said no. Any other exception: the outcome is unknown."""
	keys = credentials(settings)
	if not keys:
		raise NotAccepted(_("SF open platform keys are not configured."))
	encrypted = encrypt(json.dumps(body, ensure_ascii=False, separators=(",", ":")), keys)
	for renew in (False, True):
		token, stamp, nonce = _token(keys, renew=renew), str(int(time.time() * 1000)), uuid.uuid4().hex
		response = requests.post(
			f"{keys['url']}/dispatch",
			data=encrypted,
			headers={
				"Content-Type": "application/json",
				"msgType": msg_type,
				"appKey": keys["app_key"],
				"token": token,
				"timestamp": stamp,
				"nonce": nonce,
				"signature": signature(token, stamp, nonce, encrypted),
				"lang": "zh-CN",
			},
			timeout=timeout,
		)
		if response.status_code != 200:
			frappe.throw(_("SF International request failed (HTTP {0}).").format(response.status_code))
		answer = response.json()
		code, message = answer.get("apiResultCode"), str(answer.get("apiErrorMsg") or "")
		if code == 0:
			data = answer.get("apiResultData")
			result = json.loads(decrypt(data, keys)) if isinstance(data, str) else data
			if not isinstance(result, dict):
				frappe.throw(_("SF International returned an invalid response."))
			if not result.get("success"):
				raise NotAccepted(
					_("SF International business error [{0}]: {1}").format(result.get("code") or "", result.get("msg") or "")
				)
			return result
		if "token" in message.lower() and not renew:
			continue  # another system took a new token with the same keys; nothing was executed
		if code in (500, 504, 701):
			frappe.throw(_("SF International business error [{0}]: {1}").format(code, message))
		raise NotAccepted(_("SF International business error [{0}]: {1}").format(code, message))


def _money(value) -> Decimal:
	return Decimal(str(value or 0))


def order_body(web: dict, username: str) -> dict:
	"""The merchant backend's createOrder body, as IECS_CREATE_ORDER wants it (document 97)."""
	base, address = web["pieceorderBaseInfo"], web["pieceorderAddressInfo"]
	parcels, declared = [], Decimal(0)
	for row in web["pieceorderHscodeInfos"]:
		quantity = _money(row["parcelQuantity"]) or Decimal(1)
		# Rounded down: the declared total may not be below the sum of the lines.
		amount = (_money(row["totalPrice"]) / quantity).quantize(Decimal("0.0001"), ROUND_DOWN)
		declared += amount * quantity
		parcels.append(
			{
				"name": row["ename"],
				"cName": row["cname"],
				"unit": "piece",
				"amount": float(amount),
				"currency": base["declaredValueCurrency"],
				"quantity": float(quantity),
				"weight": max(0.001, float(round(_money(row["weight"]) / quantity, 3))),
				"hsCode": row["hsCode"],
				"originCountry": address["jDeparture"],
			}
		)
	declared = max(declared, _money(base["totalDeclaredValue"]))
	out = {
		"apiUsername": username,
		"customerOrderNo": base["userOrderid"],
		"platformOrderId": base["userOrderid"],
		"platformCode": "ERPNext",
		"erpCode": "0000",
		"erpName": "0000",
		"interProductCode": PRODUCTS[str(base["expressType"])],
		"parcelQuantity": 1,
		"parcelTotalWeight": float(base["totalWeight"]),
		"declaredValue": float(declared.quantize(Decimal("0.01"))),
		"declaredCurrency": base["declaredValueCurrency"],
		"purchaseTotal": float(base["purchaseTotal"]),
		"purchaseCurrency": base["purchaseCurrency"],
		"isBat": base["isBat"],
		"createOrderType": "1",
		"pickupType": str(web.get("isDocall") or 0),
		"senderInfo": {
			"company": address.get("jCompany"),
			"contact": address.get("jContact"),
			"country": address.get("jDeparture"),
			"postCode": address.get("jPostCode"),
			"regionFirst": address.get("jProvince"),
			"regionSecond": address.get("jCity"),
			"regionThird": address.get("jCounty"),
			"address": address.get("jAddress"),
			"telNo": address.get("jTel"),
			"phoneNo": address.get("jMobile"),
			"email": address.get("jEmail"),
		},
		"receiverInfo": {
			"company": address.get("dCompany") or address.get("dContact"),
			"contact": address.get("dContact"),
			"country": address.get("dCountry"),
			"postCode": address.get("dPostCode"),
			"regionFirst": address.get("dProvince"),
			"regionSecond": address.get("dCity"),
			"regionThird": address.get("dCounty"),
			"address": address.get("dAddress"),
			"telNo": address.get("dTel"),
			"phoneNo": address.get("dTel"),
			"email": address.get("dEmail"),
			"destDoorplate": address.get("destDoorplate"),
		},
		"customsInfo": {},
		"parcelInfoList": parcels,
	}
	for side, value in (web.get("parcelDimensions") or {}).items():
		out[f"parcelTotal{side.title()}"] = value
	for party in ("senderInfo", "receiverInfo"):
		out[party] = {key: value for key, value in out[party].items() if value not in (None, "")}
	return out


def create_order(web: dict, settings) -> dict:
	"""Books, and answers in the shape of the merchant backend."""
	result = call("IECS_CREATE_ORDER", order_body(web, credentials(settings)["username"]), settings)
	data = result.get("data") or {}
	return {"code": "200", "data": {**data, "trackingNo": data.get("sfWaybillNo")}, "sf_channel": "openapi"}


def cancel_order(waybill: str, order_no: str, settings) -> dict:
	body = {"sfWaybillNo": waybill, "customerOrderNo": order_no, "cancelReason": "取消"}
	return call("IECS_CANCEL_ORDER", body, settings, timeout=25)


def label_pdf(waybill: str, settings) -> bytes:
	body = {"printWaybillNoDtoList": [{"sfWaybillNo": waybill}], "apiUsername": credentials(settings)["username"]}
	data = call("IECS_PRINT_ORDER", body, settings).get("data") or {}
	url = str(data.get("url") or "")
	if not url.startswith(("https://", "http://")):
		raise NotAccepted(_("SF International label is not a PDF."))
	content = requests.get(url, timeout=60).content or b""
	if not content.startswith(b"%PDF"):
		raise NotAccepted(_("SF International label is not a PDF."))
	return content


def freight(waybill: str, settings) -> dict | None:
	"""The bill in the shape of queryCaseOrders, or None. SF gives amounts to prepaid accounts only (document 110)."""
	result = call("IECS_QUERY_WEIGHT_FREIGHT", {"weightAndFreightList": [{"sfWaybillNo": waybill}]}, settings, timeout=45)
	for row in result.get("data") or []:
		if not isinstance(row, dict) or row.get("sfWaybillNo") != waybill or not _money(row.get("freight")):
			continue
		total = sum(_money(row.get(part)) for part in ("freight", "tariff", "clearance", "clearanceService"))
		item = {**row, "waybillNo": waybill, "payAmount": str(total), "currency": "CNY"}
		return {"code": "200", "data": {"items": [item], "totalNum": 1}, "sf_channel": "openapi"}
	return None
