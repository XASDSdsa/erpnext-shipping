"""Postcode and region lookup from the bundled table. No carrier or network calls."""

import gzip
import re
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).with_name("data") / "postcodes.tsv.gz"


@lru_cache(maxsize=1)
def _table() -> dict:
	countries = {}
	with gzip.open(DATA, "rt", encoding="utf-8") as rows:
		for line in rows:
			country, code, province, city = line.rstrip("\n").split("\t")
			countries.setdefault(country, {}).setdefault(code, []).append((province, city))
	return countries


def _key(country: str, post_code: str) -> str:
	code = re.sub(r"[\s-]", "", str(post_code or "")).upper()
	# US ZIP+4 and full Canadian codes are listed by their leading part.
	return code[: {"US": 5, "CA": 3}.get(country, len(code))]


def query_postcode(country_code: str, post_code: str) -> list[dict]:
	"""Return province and city; the postcode the user typed is kept."""
	country = str(country_code or "").strip().upper()
	typed = str(post_code or "").strip()
	if country == "SG":
		matches = [("Singapore", "Singapore")] if re.fullmatch(r"\d{6}", typed) else []
	else:
		matches = _table().get(country, {}).get(_key(country, typed), [])
	return [
		{"country": country, "province": province, "city": city, "county": "", "post_code": typed}
		for province, city in matches
	]


def region_names(country_code: str, province: str = "") -> list[str]:
	"""Suggestions only: provinces of a country, or cities of a province."""
	country = str(country_code or "").strip().upper()
	wanted = str(province or "").strip().casefold()
	places = (place for rows in _table().get(country, {}).values() for place in rows)
	if not wanted:
		return sorted({name for name, _city in places})
	return sorted({city for name, city in places if name.casefold() == wanted})
