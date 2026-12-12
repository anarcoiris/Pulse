"""
test_provider_fetcher.py
========================
Unit tests for multi-provider component fetchers (JLCPCB, PCBWay, Mouser) and ProviderFetchManager.
All tests run offline (Mouser HTTP mocked) and enforce the data honesty contract.
"""
import io
import json
from unittest.mock import patch

from core.component_db import ComponentDB
from core.provider_fetcher import ProviderFetchManager
from core.providers.base_provider import ProviderComponentResult
from core.providers.jlcpcb_fetcher import JLCPCBProviderFetcher
from core.providers.mouser_fetcher import MouserProviderFetcher
from core.providers.pcbway_fetcher import PCBWayProviderFetcher


def test_jlcpcb_fetcher():
    fetcher = JLCPCBProviderFetcher()
    results = fetcher.search("CH340G", limit=3)
    assert len(results) > 0
    top = results[0]
    assert top.provider == "jlcpcb"
    assert top.part_number != ""
    assert top.mpn != ""
    # Offline local resolution must not fabricate price/stock
    if top.data_source == "unverified":
        assert top.stock_count is None
        assert top.unit_price is None
        assert top.in_stock is False


def test_jlcpcb_get_by_part_number():
    fetcher = JLCPCBProviderFetcher()
    res = fetcher.get_by_part_number("C14267")
    assert res is not None
    assert res.provider == "jlcpcb"
    assert "C14267" in res.part_number or res.mpn == "CH340G"


def test_pcbway_fetcher_quote_backed_and_honest():
    fetcher = PCBWayProviderFetcher()
    # Unquoted component -> unverified, NO fake 0.28 / 850 values
    unquoted = fetcher.search("CH340G", limit=3)
    assert len(unquoted) > 0
    top = unquoted[0]
    assert top.provider == "pcbway"
    assert top.data_source == "unverified"
    assert top.unit_price is None
    assert top.unit_price_usd == 0.0
    assert top.stock_count is None
    assert top.in_stock is False
    assert not top.part_number.startswith("PCBWAY-")

    # Quoted component from T-2Y11W644080A -> real quote price
    quoted = fetcher.search("ESP32-S3-WROOM-1U-N8R8", limit=1)
    assert len(quoted) == 1
    q = quoted[0]
    assert q.data_source == "quote"
    assert q.part_number == "C2913200"
    assert q.unit_price == 4.527
    assert q.unit_price_usd == 4.527
    assert q.stock_count is None  # PCBWay quotes do not report stock
    assert q.extra_meta.get("quote_id") == "T-2Y11W644080A"


def test_mouser_fetcher_parsing_and_na_filter():
    sample = {
        "Errors": [],
        "SearchResults": {
            "NumberOfResult": 2,
            "Parts": [
                {
                    "MouserPartNumber": "N/A",
                    "ManufacturerPartNumber": "ESP32-WROOM-32-N4",
                    "Manufacturer": "Espressif Systems",
                    "Description": "Obsolete listing",
                    "AvailabilityInStock": "0",
                    "PriceBreaks": [],
                },
                {
                    "MouserPartNumber": "356-ESP32WRM32E132PH",
                    "ManufacturerPartNumber": "ESP32-WROOM-32E-N4",
                    "Manufacturer": "Espressif Systems",
                    "Description": "WiFi BLE Module",
                    "AvailabilityInStock": "14958",
                    "LeadTime": "120 Días",
                    "DataSheetUrl": "https://www.mouser.com/datasheet/esp32.pdf",
                    "ROHSStatus": "RoHS Compliant",
                    "PriceBreaks": [{"Quantity": 1, "RawPrice": 4.97, "Currency": "EUR"}],
                    "ProductAttributes": [{"AttributeName": "Cantidad estándar de paquetes", "AttributeValue": "650"}],
                },
            ],
        },
    }

    class _FakeResp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): pass

    fetcher = MouserProviderFetcher(api_key="test-key")
    with patch("urllib.request.urlopen", return_value=_FakeResp(json.dumps(sample).encode("utf-8"))):
        res = fetcher.search("ESP32-WROOM-32", limit=3)
    assert len(res) == 1
    assert res[0].part_number == "356-ESP32WRM32E132PH"
    assert res[0].stock_count == 14958
    assert res[0].unit_price == 4.97
    assert res[0].currency == "EUR"
    assert res[0].unit_price_usd == 0.0  # EUR is not blindly copied into unit_price_usd
    assert res[0].data_source == "live"
    assert res[0].in_stock is True


def test_provider_fetch_manager(tmp_path):
    manager = ProviderFetchManager(enable_mouser=False)
    all_res = manager.search_all_providers("ESP32-S3", limit=3)
    assert "jlcpcb" in all_res
    assert "pcbway" in all_res
    assert len(all_res["jlcpcb"]) > 0
    assert len(all_res["pcbway"]) > 0


def test_component_comparison():
    manager = ProviderFetchManager(enable_mouser=False)
    comp = manager.get_component_comparison("CH340G")
    assert "jlcpcb" in comp
    assert "pcbway" in comp
    assert "recommendation" in comp
    assert comp["jlcpcb"]["part_number"] != "N/A"
    assert comp["pcbway"]["data_source"] == "unverified"


def test_component_db_search_with_providers():
    db = ComponentDB()
    with patch.object(ProviderFetchManager, "get_component_comparison", return_value={"query": "AMS1117-3.3"}):
        res = db.search_with_providers("AMS1117-3.3", top_k=3)
    assert "local_candidates" in res
    assert "provider_comparison" in res
    assert len(res["local_candidates"]) > 0


def test_unverified_contract_strips_fake_numbers():
    r = ProviderComponentResult(
        provider="pcbway", part_number="C123", mpn="FOO", manufacturer="Bar",
        description="", package="", stock_count=850, unit_price=0.28,
        unit_price_usd=0.28, in_stock=True, data_source="unverified",
    )
    assert r.stock_count is None
    assert r.unit_price is None
    assert r.unit_price_usd == 0.0
    assert r.in_stock is False
