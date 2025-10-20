from __future__ import annotations

from ingestion.masking import SnippetMasker


def test_snippet_without_permission_returns_reference():
    result = SnippetMasker.mask("AKIA1234567890ABCD", allow_debug=False)
    assert result.snippet_ref.startswith("snippet://")
    assert result.masked_snippet is None


def test_snippet_with_permission_masks_secrets():
    snippet = "password = 'hunter2'\napi_key = 'api-key-abcdef1234567890'"
    result = SnippetMasker.mask(
        snippet,
        allow_debug=True,
        user_roles=["security_engineer"],
        permission_scopes=["snippet:read"],
    )
    assert "[REDACTED:PASSWORD]" in result.masked_snippet
    assert "[REDACTED:GENERIC_API_KEY]" in result.masked_snippet
    assert not result.exposed
