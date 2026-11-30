"""Standalone RCOA regressions: actual routes, synthetic data, no live services."""

from decimal import Decimal
from importlib import import_module
from io import BytesIO
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.db import get_db
from app.main import app
from app.schemas import UpdateGlSlMappingRequest
from app.services import get_current_user
from app.services.rcoa.errors import RCOA_PATHS


rcoa_route = import_module("app.routes.rcoa")
auth_service = import_module("app.services.auth")


class RcoaAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        app.dependency_overrides.clear()
        cls.client.__exit__(None, None, None)

    def setUp(self):
        app.dependency_overrides.clear()
        self.connection = MagicMock()

        async def database():
            yield self.connection

        async def current_user():
            return {"user": "test-user", "token_data": {"sub": "pkubl\\test-user"}}

        app.dependency_overrides[get_db] = database
        app.dependency_overrides[get_current_user] = current_user

    def test_api_contains_only_rcoa_and_shared_authentication(self):
        expected = set(RCOA_PATHS) | {"/", "/login", "/refresh", "/logout", "/me"}
        self.assertEqual(set(app.openapi()["paths"]), expected)

    def test_health_response_and_request_id(self):
        response = self.client.get("/", headers={"X-Request-ID": "rcoa-test"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"message": "RCOA API"})
        self.assertEqual(response.headers["X-Request-ID"], "rcoa-test")

    def test_api_docs_use_bundled_assets(self):
        response = self.client.get("/docs")
        self.assertEqual(response.status_code, 200)
        self.assertIn("static/swagger/swagger-ui-bundle.js", response.text)
        self.assertIn("static/swagger/oauth2-redirect.html", response.text)
        self.assertEqual(self.client.get("/static/swagger/oauth2-redirect.html").status_code, 200)

    def test_rcoa_requires_authentication(self):
        del app.dependency_overrides[get_current_user]
        response = self.client.get("/rcoa-metadata")
        self.assertIn(response.status_code, (401, 403))

    def test_metadata_contract_loads_all_seven_tables(self):
        response = self.client.get("/rcoa-metadata")
        self.assertEqual(response.status_code, 200)
        tables = response.json()["tables"]
        self.assertEqual(len(tables), 7)
        self.assertTrue(all(table["columns"] for table in tables.values()))
        self.assertIn("GL_DATE", {column["name"] for column in tables["DT_SDMT_UBL.GL_SL_MAPPING"]["columns"]})
        self.connection.cursor.assert_not_called()

    def test_combined_batch_dispatches_changes_and_commits(self):
        change = {"gl_edw_id": "1", "cury_edw_id": "PKR", "sl_code": "100", "start_date": "2026-10-31"}
        update = MagicMock(return_value={"data": [{"SL_CODE": "100"}]})
        with patch.dict(rcoa_route.BATCH_UPDATE_HANDLERS, {"gl-sl-mapping": (UpdateGlSlMappingRequest, update)}):
            response = self.client.post("/batch-update-rcoa-all", json={
                "changes": [{"mode": "gl-sl-mapping", "change": change}],
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["updated"], 1)
        update.assert_called_once_with(**change, conn=self.connection)
        self.connection.commit.assert_called_once()
        self.connection.rollback.assert_not_called()

    def test_combined_batch_rolls_back_and_preserves_service_error(self):
        change = {"gl_edw_id": "1", "cury_edw_id": "PKR", "sl_code": "100", "start_date": "2026-10-31"}
        update = MagicMock(side_effect=HTTPException(status_code=503, detail="Database Unavailable"))
        with patch.dict(rcoa_route.BATCH_UPDATE_HANDLERS, {"gl-sl-mapping": (UpdateGlSlMappingRequest, update)}):
            response = self.client.post("/batch-update-rcoa-all", json={
                "changes": [{"mode": "gl-sl-mapping", "change": change}],
            })
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"]["error_code"], "RCOA_DATABASE_UNAVAILABLE")
        self.connection.rollback.assert_called_once()
        self.connection.commit.assert_not_called()

    def test_invalid_batch_returns_readable_validation_error(self):
        response = self.client.post("/batch-update-rcoa-all", json={"changes": []})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"]["error_code"], "RCOA_VALIDATION_ERROR")
        self.assertTrue(response.headers["X-Request-ID"])
        self.connection.commit.assert_not_called()

    def test_report_download_produces_a_readable_workbook(self):
        cursor = self.connection.cursor.return_value
        cursor.description = [("SL_CODE",), ("AMOUNT",)]
        cursor.fetchall.return_value = [("100", Decimal("1.50"))]
        response = self.client.post("/generate-rcoa-report")
        self.assertEqual(response.status_code, 200)
        self.assertIn("RCOA_SBP_REPORT_LOGS.xlsx", response.headers["Content-Disposition"])
        workbook = load_workbook(BytesIO(response.content))
        rows = list(workbook.active.values)
        self.assertEqual(rows[0], ("SL_CODE", "AMOUNT"))
        self.assertEqual(rows[1][0], "100")
        self.assertEqual(Decimal(str(rows[1][1])), Decimal("1.50"))
        cursor.close.assert_called_once()

    def test_empty_report_returns_no_records_and_closes_cursor(self):
        cursor = self.connection.cursor.return_value
        cursor.fetchall.return_value = []
        response = self.client.post("/generate-rcoa-report")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"]["error_code"], "RCOA_NOT_FOUND")
        cursor.close.assert_called_once()

    def test_authentication_permissions_are_limited_to_rcoa(self):
        permissions = {"test-user": {"permissions": ["UNRELATED", "RCOA"]}}
        with patch.object(auth_service, "ensure_permissions_loaded"), patch.object(auth_service, "USER_PERMISSIONS", permissions):
            self.assertEqual(auth_service.get_user_permissions("test-user"), ["RCOA"])


if __name__ == "__main__":
    unittest.main()
