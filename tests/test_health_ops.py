from __future__ import annotations

from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from ingestion.health import readiness_report


class HealthEndpointsTests(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()

    def test_healthz_public(self):
        response = self.client.get(reverse("health-check"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "healthy")

    def test_readyz_reports_status(self):
        response = self.client.get(reverse("readiness-check"))
        self.assertIn(response.status_code, {200, 503})
        body = response.json()
        self.assertIn("checks", body)

    def test_readiness_report_handles_failures(self):
        report = readiness_report(include_network=False)
        assert "overall" in report
