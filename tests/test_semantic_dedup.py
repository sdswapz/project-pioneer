# Project PIONEER - Semantic Deduplication Tests
# Reference: Semantic + Contextual Intelligence Plan, PR #6

import pytest
import uuid
from unittest.mock import Mock, patch, MagicMock

from ingestion.dedup_service import TwoTierDedupService, DedupDecision
from ingestion.semantic_engine import SemanticEngine


class TestTwoTierDedup:
    """Test two-tier deduplication service"""
    
    @pytest.fixture
    def mock_magellan(self):
        """Mock Magellan client"""
        client = Mock()
        client.query_by_canonical_key = Mock(return_value=None)
        client.semantic_search = Mock(return_value={'results': []})
        client.check_analyst_override = Mock(return_value={'has_override': False})
        return client
    
    @pytest.fixture
    def service(self, mock_magellan):
        """Create dedup service with mocked Magellan"""
        return TwoTierDedupService(magellan_client=mock_magellan)
    
    def test_tier1_exact_match(self, service, mock_magellan):
        """Test Tier 1: Exact key match returns duplicate"""
        # Mock deterministic match
        mock_magellan.query_by_canonical_key.return_value = {
            'finding': {
                'finding_id': str(uuid.uuid4()),
                'title': 'SQL Injection'
            }
        }
        
        decision = service.check_duplicate(
            finding_data={'title': 'SQL Injection', 'location': {}},
            canonical_key='tenant|repo|file|42|CWE-89',
            embedding=None,
            tenant_id=uuid.uuid4(),
            context={'env': 'prod'}
        )
        
        assert decision.is_duplicate is True
        assert decision.match_type == 'deterministic'
        assert decision.similarity_score == 1.0
        assert 'Deterministic match found' in ' '.join(decision.explain)
    
    def test_tier2_semantic_match_with_corroboration(self, service, mock_magellan):
        """Test Tier 2: Semantic match with file corroboration"""
        # Mock no deterministic match
        mock_magellan.query_by_canonical_key.return_value = None
        
        # Mock semantic match
        candidate_id = uuid.uuid4()
        mock_magellan.semantic_search.return_value = {
            'results': [{
                'finding_id': str(candidate_id),
                'hnsw_score': 0.92,
                'embedding': [0.1] * 384,  # Dummy embedding
                'env': 'prod',
                'location': {'file': 'auth.py'},
                'identifiers': {}
            }]
        }
        
        decision = service.check_duplicate(
            finding_data={
                'title': 'SQL Injection',
                'location': {'file': 'auth.py'},  # Same file
                'identifiers': {}
            },
            canonical_key='tenant|repo|file|42|CWE-89',
            embedding=[0.1] * 384,
            tenant_id=uuid.uuid4(),
            context={'env': 'prod'}
        )
        
        assert decision.is_duplicate is True
        assert decision.match_type == 'semantic'
        assert decision.similarity_score > 0.88
        assert 'Corroboration confirmed' in ' '.join(decision.explain)
    
    def test_tier2_reject_without_corroboration(self, service, mock_magellan):
        """Test Tier 2: Reject semantic match without corroboration"""
        # Mock semantic match
        mock_magellan.semantic_search.return_value = {
            'results': [{
                'finding_id': str(uuid.uuid4()),
                'hnsw_score': 0.92,
                'embedding': [0.1] * 384,
                'env': 'prod',
                'location': {'file': 'different.py'},  # Different file
                'identifiers': {}
            }]
        }
        
        decision = service.check_duplicate(
            finding_data={
                'title': 'SQL Injection',
                'location': {'file': 'auth.py'},  # Different file
                'identifiers': {}
            },
            canonical_key='tenant|repo|file|42|CWE-89',
            embedding=[0.1] * 384,
            tenant_id=uuid.uuid4(),
            context={'env': 'prod'}
        )
        
        assert decision.is_duplicate is False
        assert 'No corroboration' in ' '.join(decision.explain)
    
    def test_tier2_reject_cross_env(self, service, mock_magellan):
        """Test Tier 2: Reject cross-environment match (dev ≠ prod)"""
        # Mock semantic match in different env
        mock_magellan.semantic_search.return_value = {
            'results': [{
                'finding_id': str(uuid.uuid4()),
                'hnsw_score': 0.92,
                'embedding': [0.1] * 384,
                'env': 'dev',  # Different env
                'location': {'file': 'auth.py'},
                'identifiers': {}
            }]
        }
        
        decision = service.check_duplicate(
            finding_data={
                'title': 'SQL Injection',
                'location': {'file': 'auth.py'},
                'identifiers': {}
            },
            canonical_key='tenant|repo|file|42|CWE-89',
            embedding=[0.1] * 384,
            tenant_id=uuid.uuid4(),
            context={'env': 'prod'}  # Different env
        )
        
        assert decision.is_duplicate is False
        assert 'Environment mismatch' in ' '.join(decision.explain)
    
    def test_tier2_respect_analyst_override(self, service, mock_magellan):
        """Test Tier 2: Respect analyst split override"""
        # Mock semantic match
        candidate_id = uuid.uuid4()
        mock_magellan.semantic_search.return_value = {
            'results': [{
                'finding_id': str(candidate_id),
                'hnsw_score': 0.92,
                'embedding': [0.1] * 384,
                'env': 'prod',
                'location': {'file': 'auth.py'},
                'identifiers': {}
            }]
        }
        
        # Mock analyst override
        mock_magellan.check_analyst_override.return_value = {
            'has_override': True,
            'action': 'split',
            'analyst_email': 'analyst@example.com'
        }
        
        decision = service.check_duplicate(
            finding_data={
                'title': 'SQL Injection',
                'location': {'file': 'auth.py'},
                'identifiers': {}
            },
            canonical_key='tenant|repo|file|42|CWE-89',
            embedding=[0.1] * 384,
            tenant_id=uuid.uuid4(),
            context={'env': 'prod'}
        )
        
        assert decision.is_duplicate is False
        assert 'Analyst override' in ' '.join(decision.explain)
    
    def test_null_safety_in_corroboration(self, service):
        """Test null safety: None == None should NOT be corroboration"""
        has_corr = service._check_corroboration(
            finding_data={'location': {'file': None}, 'identifiers': {}},
            candidate={'location': {'file': None}, 'identifiers': {}}
        )
        
        assert has_corr is False  # None == None is NOT corroboration


class TestSemanticEngine:
    """Test semantic engine"""
    
    def test_preprocessing_masks_secrets(self):
        """Test that secrets are masked before embedding"""
        engine = SemanticEngine()
        
        finding_data = {
            'title': 'Hardcoded API Key',
            'description': 'API key: sk_live_abc123def456',
            'location': {},
            'tenant': {'id': str(uuid.uuid4())}
        }
        
        preprocessed = engine.preprocess_for_embedding(finding_data)
        
        # Secret should be masked
        assert 'sk_live_abc123def456' not in preprocessed
        assert '[REDACTED]' in preprocessed or 'API key' in preprocessed.lower()
    
    def test_hard_cap_enforcement(self):
        """Test that inputs >512 chars are capped"""
        from ingestion.semantic_engine import InputTooLargeError
        
        engine = SemanticEngine()
        
        # Create very long input
        finding_data = {
            'title': 'Short title',
            'description': 'A' * 600,  # 600 chars
            'location': {},
            'tenant': {'id': str(uuid.uuid4())}
        }
        
        with pytest.raises(InputTooLargeError):
            # This should raise because truncation would lose meaning
            engine.preprocess_for_embedding(finding_data)
    
    def test_cache_hit(self):
        """Test embedding cache hit"""
        engine = SemanticEngine()
        
        # First call (cache miss)
        text1 = "SQL injection vulnerability"
        result1 = engine.generate_embedding(text1)
        
        # Second call (cache hit)
        result2 = engine.generate_embedding(text1)
        
        # Should return same fingerprint
        assert result1['text_fingerprint'] == result2['text_fingerprint']
        assert result1['embedding_hash'] == result2['embedding_hash']


if __name__ == '__main__':
    pytest.main([__file__, '-v'])

