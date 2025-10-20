from __future__ import annotations

import gzip
import json
from unittest import mock

from django.http import HttpResponse
from django.test import RequestFactory, TestCase

from middleware.compression import CompressionError, CompressionMiddleware


def _dummy_view(request):
    return HttpResponse(status=200)


class CompressionMiddlewareTests(TestCase):
    def setUp(self) -> None:
        self.factory = RequestFactory()
        self.middleware = CompressionMiddleware(_dummy_view)
        self.middleware.threshold = 0

    def test_large_uncompressed_payload_rejected(self):
        payload = json.dumps({"records": [{"data": "x" * (1024 * 1024 + 10)}]}).encode("utf-8")
        request = self.factory.post(
            "/ingest/webhook/hermes/",
            data=payload,
            content_type="application/json",
        )
        request.META["CONTENT_LENGTH"] = str(len(payload))

        response = self.middleware(request)
        self.assertEqual(response.status_code, 413)

    def test_gzip_payload_decompressed(self):
        body = json.dumps({"records": [{"data": "ok"}]}).encode("utf-8")
        compressed = gzip.compress(body)
        request = self.factory.post(
            "/ingest/webhook/hermes/",
            data=compressed,
            content_type="application/json",
            HTTP_CONTENT_ENCODING="gzip",
        )
        request.META["CONTENT_LENGTH"] = str(len(compressed))

        response = self.middleware(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(request.body, body)
