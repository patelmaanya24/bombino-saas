"""
Hidden edge-case and regression tests for bombino-saas API.
Compatible with both `python -m unittest` and `pytest`, requiring no live DB.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

API_DIR = Path(__file__).resolve().parents[1]
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

import database  # noqa: E402
import main  # noqa: E402


class TestHealthAndErrorContracts(unittest.TestCase):
    def tearDown(self) -> None:
        main.app.dependency_overrides.clear()

    def test_health_ok_when_db_responds(self) -> None:
        mock_db = AsyncMock()
        mock_db.execute = AsyncMock(return_value=None)
        main.app.dependency_overrides[database.get_db] = lambda: mock_db

        client = TestClient(main.app)
        resp = client.get("/api/v1/health")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["db"], "ok")

    def test_health_returns_503_when_db_unreachable(self) -> None:
        mock_db = AsyncMock()
        mock_db.execute = AsyncMock(side_effect=RuntimeError("connection refused"))
        main.app.dependency_overrides[database.get_db] = lambda: mock_db

        client = TestClient(main.app)
        resp = client.get("/api/v1/health")
        self.assertEqual(resp.status_code, 503)
        body = resp.json()
        self.assertEqual(body["status"], "error")
        self.assertEqual(body["db"], "unreachable")

    def test_unhandled_exception_returns_rfc7807(self) -> None:
        mock_db = AsyncMock()
        mock_db.execute = AsyncMock(side_effect=RuntimeError("boom"))
        main.app.dependency_overrides[database.get_db] = lambda: mock_db

        client = TestClient(main.app, raise_server_exceptions=False)
        resp = client.get("/api/v1/sync-token")
        self.assertEqual(resp.status_code, 500)
        body = resp.json()
        self.assertEqual(body["status"], 500)
        self.assertEqual(body["title"], "Internal Server Error")
        self.assertIn("boom", body["detail"])


class TestStateNormalizationEdgeCases(unittest.TestCase):
    def test_normalize_order_row_handles_nulls_and_empty_items(self) -> None:
        row = {
            "id": "ord-1",
            "type": "Roll",
            "company": "Bombino",
            "customer": "Acme",
            "address": None,
            "state": None,
            "gstin": None,
            "status": "PENDING",
            "items": [],
            "rollId": None,
            "feltId": None,
            "code": None,
            "y": None,
            "x": None,
            "corner": None,
            "units": None,
            "ratePerSqm": None,
            "totalPrice": None,
            "productId": None,
            "date": None,
            "reversed": 0,
            "extra_data": None,
        }
        normalized = main._normalize_order_row(row)
        self.assertEqual(normalized["address"], "")
        self.assertEqual(normalized["totalPrice"], 0.0)
        self.assertFalse(normalized["reversed"])
        self.assertIsNone(normalized["code"])

    def test_normalize_order_row_falls_back_to_first_item(self) -> None:
        row = {
            "id": "ord-2",
            "type": "Roll",
            "company": "Bombino",
            "customer": "Acme",
            "status": "PENDING",
            "items": [{"type": "Roll", "itemId": "r-1", "code": "R100", "y": 10.0, "x": 5.0}],
            "totalPrice": "125.5",
            "reversed": False,
            "extra_data": {"customNote": "urgent"},
        }
        normalized = main._normalize_order_row(row)
        self.assertEqual(normalized["rollId"], "r-1")
        self.assertEqual(normalized["code"], "R100")
        self.assertEqual(normalized["y"], 10.0)
        self.assertEqual(normalized["totalPrice"], 125.5)
        self.assertEqual(normalized["customNote"], "urgent")

    def test_normalize_client_row_omits_optional_none_fields(self) -> None:
        row = {
            "id": "cli-1",
            "name": "Client A",
            "address": None,
            "state": None,
            "gstin": None,
            "productRates": None,
            "ratePerSqm": None,
            "totalRate": None,
            "feltCode": None,
        }
        normalized = main._normalize_client_row(row)
        self.assertEqual(normalized["productRates"], [])
        self.assertNotIn("ratePerSqm", normalized)
        self.assertNotIn("totalRate", normalized)
        self.assertNotIn("feltCode", normalized)


class TestDatabaseAndSchemaContracts(unittest.TestCase):
    def test_pool_pre_ping_enabled(self) -> None:
        self.assertTrue(getattr(database.engine.pool, "_pre_ping", False))

    def test_openapi_schema_builds_cleanly(self) -> None:
        schema = main.app.openapi()
        self.assertIn("/api/v1/state", schema["paths"])
        self.assertIn("/api/v1/sync-token", schema["paths"])
        self.assertIn("/api/v1/products/", schema["paths"])
        self.assertIn("/api/v1/products/{product_id}", schema["paths"])
        self.assertIn("/api/v1/bills/{bill_id}", schema["paths"])
        self.assertIn("patch", schema["paths"]["/api/v1/bills/{bill_id}"])
        self.assertIn("patch", schema["paths"]["/api/v1/orders/{order_id}"])


class TestNewEndpointsAndValidation(unittest.TestCase):
    def tearDown(self) -> None:
        main.app.dependency_overrides.clear()

    def test_create_product_rejects_blank_name_and_bad_category(self) -> None:
        client = TestClient(main.app)
        resp1 = client.post("/api/v1/products/", json={"name": "", "hsn": "701969", "category": "Roll"})
        self.assertEqual(resp1.status_code, 422)
        resp2 = client.post("/api/v1/products/", json={"name": "Test", "hsn": "701969", "category": "Invalid"})
        self.assertEqual(resp2.status_code, 422)

    def test_update_bill_rejects_negative_total_price(self) -> None:
        client = TestClient(main.app)
        resp = client.patch("/api/v1/bills/bill-1", json={"totalPrice": -50})
        self.assertEqual(resp.status_code, 422)

    def test_update_order_updates_all_core_fields_and_rejects_negative_total(self) -> None:
        from unittest.mock import MagicMock
        from models import Order

        order = Order(
            id="ord-test",
            type="Roll",
            company="Bombino",
            customer="Old Co",
            address="Old Addr",
            state="Gujarat",
            gstin="24AAA",
            status="PENDING",
            items=[],
            total_price=100.0,
            date="01/01/2026",
            reversed=False,
            extra_data={},
        )
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = order
        mock_db = AsyncMock()
        mock_db.execute = AsyncMock(return_value=mock_result)
        main.app.dependency_overrides[database.get_db] = lambda: mock_db

        client = TestClient(main.app)
        bad = client.patch("/api/v1/orders/ord-test", json={"totalPrice": -10})
        self.assertEqual(bad.status_code, 400)

        resp = client.patch(
            "/api/v1/orders/ord-test",
            json={
                "customer": "New Co",
                "state": "Maharashtra",
                "gstin": "",
                "totalPrice": 2500.5,
                "date": "25/12/2026",
                "company": "TKB Impex",
                "code": "2400mm x 1200mm",
            },
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["customer"], "New Co")
        self.assertEqual(body["state"], "Maharashtra")
        self.assertEqual(body["gstin"], "")
        self.assertEqual(body["totalPrice"], 2500.5)
        self.assertEqual(body["date"], "25/12/2026")
        self.assertEqual(body["company"], "TKB Impex")
        self.assertEqual(body["code"], "2400mm x 1200mm")

        # Updating docFields.i_invoiceDate syncs order.date to match the bill date
        resp2 = client.patch(
            "/api/v1/orders/ord-test",
            json={"docFields": {"i_invoiceDate": "02-12-26"}},
        )
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.json()["date"], "02-12-26")

    def test_gstin_lookup_validation_and_state_fallback(self) -> None:
        client = TestClient(main.app)
        bad = client.get("/api/v1/gstin/INVALID123")
        self.assertEqual(bad.status_code, 400)

        import config
        orig_key = config.settings.GST_API_KEY
        try:
            config.settings.GST_API_KEY = ""
            ok = client.get("/api/v1/gstin/24AAWPP4999H1ZQ")
            self.assertEqual(ok.status_code, 200)
            body = ok.json()
            self.assertTrue(body["validFormat"])
            self.assertFalse(body["liveLookup"])
            self.assertEqual(body["stateCode"], "24")
            self.assertEqual(body["state"], "GUJARAT")
        finally:
            config.settings.GST_API_KEY = orig_key

        import routers.gstin as gstin_router
        norm = gstin_router._normalize_provider_response(
            "gstinapi",
            "24AAWPP4999H1ZQ",
            {
                "error": False,
                "data": {
                    "lgnm": "TEST ENTERPRISE",
                    "tradeNam": "TEST TRADE",
                    "sts": "Active",
                    "pradr": {"addr": {"bno": "12", "st": "Ring Rd", "dst": "Surat", "stcd": "Gujarat", "pncd": "395002"}},
                },
            },
            "GUJARAT",
            "24",
        )
        self.assertEqual(norm["name"], "TEST TRADE")
        self.assertEqual(norm["state"], "GUJARAT")
        self.assertIn("Surat", norm["address"])

        # gstinapi.in normalized snake_case response schema
        norm2 = gstin_router._normalize_provider_response(
            "gstinapi",
            "27AAACR5055K1Z7",
            {
                "success": True,
                "data": {
                    "legal_name": "RELIANCE INDUSTRIES LIMITED",
                    "trade_name": "RELIANCE",
                    "status": "Active",
                    "address": "Maker Chambers IV, Nariman Point, Mumbai",
                    "pincode": "400021",
                    "state": "Maharashtra",
                },
            },
            "MAHARASHTRA",
            "27",
        )
        self.assertEqual(norm2["name"], "RELIANCE")
        self.assertEqual(norm2["legalName"], "RELIANCE INDUSTRIES LIMITED")
        self.assertEqual(norm2["status"], "Active")
        self.assertEqual(norm2["address"], "Maker Chambers IV, Nariman Point, Mumbai, 400021")
        self.assertEqual(norm2["state"], "MAHARASHTRA")

    def test_update_notification_status_and_payload(self) -> None:
        from unittest.mock import MagicMock
        from models import Notification
        import routers.notifications as notif_router

        notif = Notification(
            id="N-test-1",
            for_role="Office",
            title="Order Request",
            body="1. Roll 002",
            read=False,
            timestamp="03:30 pm",
            status="OPEN",
            payload={"kind": "order_request", "items": [{"type": "Roll", "code": "002"}]},
        )
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = notif
        mock_db = AsyncMock()
        mock_db.execute = AsyncMock(return_value=mock_result)
        main.app.dependency_overrides[database.get_db] = lambda: mock_db

        orig_ready = notif_router._notif_cols_ready
        try:
            notif_router._notif_cols_ready = True
            client = TestClient(main.app)
            resp = client.patch("/api/v1/notifications/N-test-1", json={"status": "processed", "read": True})
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertEqual(body["status"], "PROCESSED")
            self.assertTrue(body["read"])
            self.assertEqual(body["payload"]["kind"], "order_request")
        finally:
            notif_router._notif_cols_ready = orig_ready

    def test_roll_and_felt_lot_date_serialization_and_update(self) -> None:
        from unittest.mock import MagicMock
        from models import Roll, Felt
        import routers.rolls as rolls_router
        import routers.felts as felts_router

        roll = Roll(
            id="r-test-1",
            code="001",
            company="Bombino",
            y=10.0,
            x=1.5,
            status="SEAL PACKED",
            cuts=[],
            product_id="P01",
            lot_code="LOT-1",
            lot_date="2026-12-25",
        )
        felt = Felt(
            id="f-test-1",
            code="4860x1930x10mm",
            felt_code="2",
            company="TKB Impex",
            units=2,
            product_id="P02",
            lot_code="260731",
            lot_date="2026-12-26",
        )

        self.assertEqual(rolls_router._serialize_roll(roll)["lotDate"], "2026-12-25")
        self.assertEqual(felts_router._serialize_felt(felt)["lotDate"], "2026-12-26")
        self.assertEqual(felts_router._serialize_felt(felt)["feltCode"], "2")

        orig_r_ready = rolls_router._rolls_lot_date_ready
        orig_f_ready = felts_router._felts_lot_date_ready
        orig_fc_ready = felts_router._felts_code_ready
        orig_rm_ready = felts_router._felts_reorder_meta_ready
        try:
            rolls_router._rolls_lot_date_ready = True
            felts_router._felts_lot_date_ready = True
            felts_router._felts_code_ready = True
            felts_router._felts_reorder_meta_ready = True
            client = TestClient(main.app)

            r_res = MagicMock()
            r_res.scalar_one_or_none.return_value = roll
            r_db = AsyncMock()
            r_db.execute = AsyncMock(return_value=r_res)
            main.app.dependency_overrides[database.get_db] = lambda: r_db
            resp_r = client.patch("/api/v1/rolls/r-test-1", json={"lotDate": " 2026-12-30 "})
            self.assertEqual(resp_r.status_code, 200)
            self.assertEqual(resp_r.json()["lotDate"], "2026-12-30")

            f_res = MagicMock()
            f_res.scalar_one_or_none.return_value = felt
            f_db = AsyncMock()
            f_db.execute = AsyncMock(return_value=f_res)
            main.app.dependency_overrides[database.get_db] = lambda: f_db
            resp_f = client.patch("/api/v1/felts/f-test-1", json={"lotDate": " 2026-12-31 ", "feltCode": " 5 "})
            self.assertEqual(resp_f.status_code, 200)
            self.assertEqual(resp_f.json()["lotDate"], "2026-12-31")
            self.assertEqual(resp_f.json()["feltCode"], "5")

            # Batch auto-expansion & unique sequential numbering per lot starting from 1
            empty_scalars = MagicMock()
            empty_scalars.scalars.return_value.all.return_value = []
            batch_db = AsyncMock()
            batch_db.add = MagicMock()
            batch_db.execute = AsyncMock(return_value=empty_scalars)
            main.app.dependency_overrides[database.get_db] = lambda: batch_db
            resp_b = client.post(
                "/api/v1/felts/batch",
                json=[
                    {"code": "100x50", "company": "Bombino", "units": 3, "lotCode": "LOT-A", "lotDate": "2026-12-30"},
                    {"code": "120x60", "company": "Bombino", "units": 1, "lotCode": "LOT-A", "lotDate": "2026-12-30"},
                    {"code": "200x80", "company": "TKB Impex", "units": 2, "lotCode": "LOT-B", "lotDate": "2026-12-30"},
                ],
            )
            self.assertEqual(resp_b.status_code, 201)
            created = resp_b.json()
            self.assertEqual([c["feltCode"] for c in created], ["1", "2", "3", "4", "1", "2"])
            self.assertEqual([c["units"] for c in created], [1, 1, 1, 1, 1, 1])
        finally:
            rolls_router._rolls_lot_date_ready = orig_r_ready
            felts_router._felts_lot_date_ready = orig_f_ready
            felts_router._felts_code_ready = orig_fc_ready
            felts_router._felts_reorder_meta_ready = orig_rm_ready

    def test_clients_saved_as_general_and_listed_flat(self) -> None:
        from unittest.mock import MagicMock
        from models import Client
        import routers.clients as clients_router

        orig_p = clients_router._clients_phone_ready
        orig_g = clients_router._clients_general_ready
        try:
            clients_router._clients_phone_ready = True
            clients_router._clients_general_ready = True
            captured = {}

            def _capture_add(obj):
                captured["client"] = obj

            mock_db = AsyncMock()
            mock_db.add = MagicMock(side_effect=_capture_add)
            mock_db.refresh = AsyncMock()
            main.app.dependency_overrides[database.get_db] = lambda: mock_db

            client = TestClient(main.app)
            resp = client.post(
                "/api/v1/clients/",
                json={"name": "Unified Co", "clientType": "felt", "phone": "9825012345"},
            )
            self.assertEqual(resp.status_code, 201)
            self.assertEqual(captured["client"].client_type, "general")
            self.assertEqual(resp.json()["name"], "Unified Co")

            list_res = MagicMock()
            list_res.scalars.return_value.all.return_value = [
                Client(id="c1", client_type="general", name="Alpha", product_rates=[]),
                Client(id="c2", client_type="general", name="Beta", product_rates=[]),
            ]
            mock_db.execute = AsyncMock(return_value=list_res)
            listed = client.get("/api/v1/clients/")
            self.assertEqual(listed.status_code, 200)
            self.assertIsInstance(listed.json(), list)
            self.assertEqual([c["name"] for c in listed.json()], ["Alpha", "Beta"])
        finally:
            clients_router._clients_phone_ready = orig_p
            clients_router._clients_general_ready = orig_g

    def test_bulk_sync_felt_lot_reorders_in_place_and_prefers_sold(self) -> None:
        from unittest.mock import MagicMock
        from models import Felt
        import routers.felts as felts_router

        orig_ld = felts_router._felts_lot_date_ready
        orig_fc = felts_router._felts_code_ready
        orig_rm = felts_router._felts_reorder_meta_ready
        try:
            felts_router._felts_lot_date_ready = True
            felts_router._felts_code_ready = True
            felts_router._felts_reorder_meta_ready = True

            f_stock = Felt(id="f-stock", code="3950MM (13') X 1730MM (68\") X 8MM", felt_code="1", company="TKB Impex", units=1, lot_code="260731", lot_date="")
            f_sold = Felt(id="f-sold", code="3950MM (13') X 1730MM (68\") X 8MM", felt_code="2", company="TKB Impex", units=0, lot_code="260731", lot_date="")
            f_other = Felt(id="f-other", code="4860 (16') × 1930 (76\") × 10mm", felt_code="9", company="TKB Impex", units=1, lot_code="260731", lot_date="")

            res_mock = MagicMock()
            res_mock.scalars.return_value.all.return_value = [f_stock, f_sold, f_other]
            orders_mock = MagicMock()
            orders_mock.all.return_value = []
            mock_db = AsyncMock()
            mock_db.execute = AsyncMock(side_effect=[res_mock, orders_mock])
            main.app.dependency_overrides[database.get_db] = lambda: mock_db

            client = TestClient(main.app)
            resp = client.post(
                "/api/v1/felts/bulk-sync",
                json={
                    "lotCode": "260731",
                    "lotDate": "2026-10-26",
                    "company": "TKB Impex",
                    "mode": "reorder",
                    "rows": [
                        {"feltCode": "1", "code": "4860 (16') × 1930 (76\") × 10mm", "units": 1},
                        {"feltCode": "18", "code": "3950 (13') × 1730 (68\") × 8mm", "units": 0, "clientName": "Jay Gopal", "saleDate": "03-12-26"},
                        {"feltCode": "20", "code": "3950 (13') × 1730 (68\") × 8mm", "units": 1},
                    ],
                },
            )
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertEqual(body["mode"], "reorder")
            self.assertEqual(body["updated"], 3)
            self.assertEqual(body["unmatched"], [])
            # IDs preserved and sold row placed on code 18 with DB-persisted reorderMeta
            by_id = {f["id"]: f["feltCode"] for f in body["felts"]}
            self.assertEqual(by_id["f-other"], "1")
            self.assertEqual(by_id["f-sold"], "18")
            self.assertEqual(by_id["f-stock"], "20")
            sold_row = next(f for f in body["felts"] if f["id"] == "f-sold")
            stock_row = next(f for f in body["felts"] if f["id"] == "f-stock")
            self.assertTrue(sold_row["reorderMeta"]["eligible"])
            self.assertEqual(sold_row["reorderMeta"]["clientName"], "Jay Gopal")
            self.assertEqual(stock_row["reorderMeta"], {})

            # Create mode only creates felt rows (does NOT create orders/bills)
            empty_res = MagicMock()
            empty_res.scalars.return_value.all.return_value = []
            create_db = AsyncMock()
            create_db.add = MagicMock()
            create_db.execute = AsyncMock(return_value=empty_res)
            main.app.dependency_overrides[database.get_db] = lambda: create_db

            resp_c = client.post(
                "/api/v1/felts/bulk-sync",
                json={
                    "lotCode": "260711",
                    "lotDate": "2026-09-21",
                    "company": "TKB Impex",
                    "productId": "P16",
                    "mode": "create",
                    "rows": [
                        {"feltCode": "1", "code": "4260 (14') × 1930 (76\") × 10mm", "units": 1},
                        {"feltCode": "8", "code": "4860 (16') × 1930 (76\") × 8mm", "units": 0},
                    ],
                },
            )
            self.assertEqual(resp_c.status_code, 200)
            cbody = resp_c.json()
            self.assertEqual(cbody["mode"], "create")
            self.assertEqual(cbody["created"], 2)
            self.assertNotIn("orders", cbody)
            self.assertNotIn("bills", cbody)
        finally:
            felts_router._felts_lot_date_ready = orig_ld
            felts_router._felts_code_ready = orig_fc
            felts_router._felts_reorder_meta_ready = orig_rm


if __name__ == "__main__":
    unittest.main()
