from __future__ import annotations

import json
from pathlib import Path
from unittest import mock
from uuid import uuid4

from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient
from django.utils import timezone

from ingestion.idempotency import generate_body_hash
from ingestion.models import IdempotencyRecord, IngestionBatch
from ingestion.webhook_security import ValidationResult

FIXTURE_PATH = Path(__file__).resolve().parent.parent / "fixtures" / "test_batch.json"


class IngestionWebhookTests(TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self.client = APIClient()
        with open(FIXTURE_PATH, "r", encoding="utf-8") as fh:
            self.payload = json.load(fh)
        self.tenant_id = self.payload["records"][0]["tenant"]["id"]
        self.user = mock.Mock()
        self.user.tenant_id = self.tenant_id
        self.user.pk = uuid4()
        self.user.roles = ["security_engineer"]
        self.user.permissions = {"default": ["snippet:read"]}

    @mock.patch("ingestion.webhook_security.HermesWebhookSecurity.validate")
    @mock.patch("ingestion.authentication.AegisJWTAuthentication.authenticate")
    def test_ingestion_accepts_payload(self, mock_auth, mock_validate):
        mock_auth.return_value = (self.user, "token")
        mock_validate.return_value = ValidationResult(signature="a" * 64, timestamp=timezone.now())

        response = self.client.post(
            reverse("webhook-hermes"),
            data=self.payload,
            format="json",
            HTTP_AUTHORIZATION="Bearer test",
            HTTP_X_TENANT_ID=self.tenant_id,
            HTTP_IDEMPOTENCY_KEY="hermes-sync-1",
            HTTP_X_REQUEST_ID=str(uuid4()),
            HTTP_X_HERMES_SIGNATURE="sha256=" + ("0" * 64),
        )

        self.assertEqual(response.status_code, 202)
        self.assertTrue(IngestionBatch.objects.filter(tenant_id=self.tenant_id).exists())
        batch = IngestionBatch.objects.get(tenant_id=self.tenant_id)
        self.assertEqual(batch.received_items, 1)
        self.assertEqual(IdempotencyRecord.objects.count(), 1)

    @mock.patch("ingestion.webhook_security.HermesWebhookSecurity.validate")
    @mock.patch("ingestion.authentication.AegisJWTAuthentication.authenticate")
    def test_idempotency_conflict_returns_409(self, mock_auth, mock_validate):
        mock_auth.return_value = (self.user, "token")
        mock_validate.return_value = ValidationResult(signature="a" * 64, timestamp=timezone.now())

        IdempotencyRecord.objects.create(
            tenant_id=self.tenant_id,
            idempotency_key="conflict-key",
            body_hash=generate_body_hash({"records": self.payload["records"]}),
            request_id=uuid4(),
            response_status=202,
            response_body={"status": "accepted"},
        )

        altered_payload = json.loads(json.dumps(self.payload))
        altered_payload["records"][0]["finding"]["title"] = "different"

        response = self.client.post(
            reverse("webhook-hermes"),
            data=altered_payload,
            format="json",
            HTTP_AUTHORIZATION="Bearer test",
            HTTP_X_TENANT_ID=self.tenant_id,
            HTTP_IDEMPOTENCY_KEY="conflict-key",
            HTTP_X_REQUEST_ID=str(uuid4()),
            HTTP_X_HERMES_SIGNATURE="sha256=" + ("0" * 64),
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["error"]["code"], "IDEMPOTENCY_CONFLICT")

    @mock.patch("ingestion.webhook_security.HermesWebhookSecurity.validate")
    @mock.patch("ingestion.authentication.AegisJWTAuthentication.authenticate")
    def test_exact_replay_returns_cached_response(self, mock_auth, mock_validate):
        mock_auth.return_value = (self.user, "token")
        mock_validate.return_value = ValidationResult(signature="a" * 64, timestamp=timezone.now())

        headers = {
            "HTTP_AUTHORIZATION": "Bearer test",
            "HTTP_X_TENANT_ID": self.tenant_id,
            "HTTP_IDEMPOTENCY_KEY": "hermes-sync-123",
            "HTTP_X_REQUEST_ID": str(uuid4()),
            "HTTP_X_HERMES_SIGNATURE": "sha256=" + ("0" * 64),
        }

        first_response = self.client.post(reverse("webhook-hermes"), data=self.payload, format="json", **headers)
        self.assertEqual(first_response.status_code, 202)

        second_response = self.client.post(reverse("webhook-hermes"), data=self.payload, format="json", **headers)
        self.assertEqual(second_response.status_code, 202)
        second_payload = second_response.json()
        first_payload = first_response.json()
        self.assertEqual(second_payload["batch_id"], first_payload["batch_id"])
        self.assertEqual(second_payload["status"], first_payload["status"])
