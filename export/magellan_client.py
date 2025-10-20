# Project PIONEER - Magellan Export Client
# Reference: docs/IMPLEMENTATION_GUIDE.md Section 8 (lines 1196-1224)

import requests
import logging
import uuid
from typing import Dict, List, Any
from django.conf import settings

logger = logging.getLogger(__name__)


class MagellanClient:
    """
    Client for Magellan ontology service
    
    Exports normalized findings to Magellan's /api/v1/ontology/import endpoint.
    Handles JWT token management, retries, and error handling.
    
    Integration Pattern:
        PIONEER → Magellan
        - PIONEER groups findings by tool/control/phase
        - Sends via POST /api/v1/ontology/import
        - Magellan creates graph nodes and relationships
    """
    
    def __init__(self):
        self.base_url = settings.MAGELLAN_API_URL
        self.timeout = 30  # seconds
        self._token = None
        self._token_expires_at = None
    
    def import_findings(
        self,
        tool: str,
        control: str,
        phase: str,
        findings: List[Dict[str, Any]],
        tenant_id: str
    ) -> Dict[str, Any]:
        """
        Export findings to Magellan
        
        Args:
            tool: Tool name (e.g., "codeql", "semgrep")
            control: Control type (e.g., "sast", "sca", "dast")
            phase: SDLC phase (plan, build, verify, operate, improve)
            findings: List of findings in Magellan format
            tenant_id: Tenant UUID string
        
        Returns:
            Dict with Magellan response
        
        Raises:
            requests.exceptions.RequestException: On HTTP errors
        
        Example:
            client = MagellanClient()
            result = client.import_findings(
                tool='semgrep',
                control='sast',
                phase='build',
                findings=[{
                    'external_id': 'semgrep-123',
                    'title': 'SQL Injection',
                    'taxonomy': {'cwe': ['CWE-89']},
                    'severity': 'high',
                    'status': 'open',
                    'asset_ref': {...},
                    'dedup_key': 'sast://...',
                    'observed_at': '2025-10-12T...'
                }],
                tenant_id=str(tenant_id)
            )
        """
        logger.info(
            f"Exporting {len(findings)} findings to Magellan",
            extra={
                'tool': tool,
                'control': control,
                'phase': phase,
                'count': len(findings),
                'tenant_id': tenant_id
            }
        )
        
        try:
            response = requests.post(
                f"{self.base_url}/api/v1/ontology/import",
                json={
                    'tool': tool,
                    'control': control,
                    'phase': phase,
                    'findings': findings
                },
                headers={
                    'Authorization': f'Bearer {self._get_token()}',
                    'X-Tenant-ID': tenant_id,
                    'X-Request-ID': str(uuid.uuid4()),
                    'X-Service': 'pioneer',
                    'Content-Type': 'application/json'
                },
                timeout=self.timeout
            )
            
            response.raise_for_status()
            
            result = response.json()
            
            logger.info(
                f"Successfully exported to Magellan",
                extra={
                    'tool': tool,
                    'count': len(findings),
                    'magellan_request_id': result.get('request_id')
                }
            )
            
            return result
        
        except requests.exceptions.Timeout as e:
            logger.error(
                f"Magellan export timeout after {self.timeout}s",
                extra={'tool': tool, 'count': len(findings)}
            )
            raise
        
        except requests.exceptions.HTTPError as e:
            logger.error(
                f"Magellan export failed: HTTP {e.response.status_code}",
                extra={
                    'tool': tool,
                    'count': len(findings),
                    'status_code': e.response.status_code,
                    'response': e.response.text[:500]
                }
            )
            raise
        
        except Exception as e:
            logger.error(
                f"Unexpected error exporting to Magellan: {e}",
                extra={'tool': tool, 'count': len(findings)}
            )
            raise
    
    def _get_token(self) -> str:
        """
        Get JWT token for Magellan API
        
        TODO: Implement proper token management:
        - Cache token until expiration
        - Refresh before expiry
        - Handle service-to-service auth
        
        For now, returns a placeholder.
        In production, this would:
        1. Check if cached token is still valid
        2. If expired, request new token from Aegis
        3. Cache token with expiration
        
        Returns:
            JWT token string
        """
        # TODO: Implement actual token retrieval
        # For now, return placeholder
        return "dev-token-placeholder"

    def _build_headers(self, tenant_id: str, extra: Dict[str, str] | None = None) -> Dict[str, str]:
        headers = {
            'Authorization': f'Bearer {self._get_token()}',
            'X-Tenant-ID': str(tenant_id),
            'X-Service': 'pioneer',
            'X-Request-ID': str(uuid.uuid4()),
        }
        if extra:
            headers.update(extra)
        return headers

    # ===========================
    # Compliance workflow helpers
    # ===========================

    def get_compliance_rules(
        self,
        tenant_id: str,
        framework: str,
        phase: str | None = None,
        control_ids: list[str] | None = None
    ) -> Dict[str, Any]:
        """Fetch compliance control requirements for a framework."""
        params = {'framework': framework}
        if phase:
            params['phase'] = phase
        if control_ids:
            params['control_ids'] = control_ids

        response = requests.get(
            f"{self.base_url}/api/v1/ontology/compliance/rules",
            params=params,
            headers=self._build_headers(tenant_id),
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()

    def get_compliance_context(
        self,
        tenant_id: str,
        finding_identifiers: list[str]
    ) -> Dict[str, Any]:
        """Resolve compliance context (frameworks + controls) for a finding."""
        payload = {'identifiers': finding_identifiers}

        response = requests.post(
            f"{self.base_url}/api/v1/ontology/compliance/context",
            json=payload,
            headers=self._build_headers(tenant_id, {'Content-Type': 'application/json'}),
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()

    def get_compliance_status(
        self,
        tenant_id: str,
        framework: str
    ) -> Dict[str, Any]:
        """Fetch aggregate compliance status for a framework."""
        response = requests.get(
            f"{self.base_url}/api/v1/ontology/compliance/status/{framework}",
            headers=self._build_headers(tenant_id),
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()
    
    def health_check(self) -> bool:
        """
        Check if Magellan is reachable
        
        Returns:
            True if Magellan health endpoint responds
        
        Example:
            client = MagellanClient()
            if client.health_check():
                print("Magellan is healthy")
        """
        try:
            response = requests.get(
                f"{self.base_url}/api/v1/health",
                timeout=5
            )
            return response.status_code == 200
        except Exception as e:
            logger.warning(f"Magellan health check failed: {e}")
            return False
    
    # ===========================
    # SEMANTIC INTELLIGENCE (PR #3)
    # ===========================
    
    def query_by_canonical_key(
        self,
        canonical_key: str,
        tenant_id: uuid.UUID
    ) -> Dict[str, Any]:
        """
        Query finding by canonical key (deterministic dedup)
        
        Args:
            canonical_key: Canonical key string
            tenant_id: Tenant UUID
        
        Returns:
            Dict with finding data if found, empty dict otherwise
        """
        try:
            response = requests.get(
                f"{self.base_url}/api/v1/ontology/findings/by-key",
                params={
                    'canonical_key': canonical_key
                },
                headers={
                    'Authorization': f'Bearer {self._get_token()}',
                    'X-Tenant-ID': str(tenant_id)
                },
                timeout=self.timeout
            )
            
            if response.status_code == 200:
                return response.json()
            elif response.status_code == 404:
                return {}
            else:
                logger.warning(f"Query by canonical key failed: {response.status_code}")
                return {}
        
        except Exception as e:
            logger.error(f"Failed to query by canonical key: {e}")
            return {}
    
    def semantic_search(
        self,
        query_embedding: List[float],
        tenant_id: uuid.UUID,
        min_score: float,
        limit: int
    ) -> Dict[str, Any]:
        """
        Semantic search via Magellan's vector index
        
        Args:
            query_embedding: 384D embedding vector
            tenant_id: Tenant UUID
            min_score: Minimum cosine similarity (0.0-1.0)
            limit: Max results
        
        Returns:
            Dict with 'results' list of candidate findings
        """
        try:
            response = requests.post(
                f"{self.base_url}/api/v1/ontology/search/semantic/vector",
                json={
                    'embedding': query_embedding,
                    'min_score': min_score,
                    'limit': limit
                },
                headers={
                    'Authorization': f'Bearer {self._get_token()}',
                    'X-Tenant-ID': str(tenant_id)
                },
                timeout=self.timeout
            )
            
            if response.status_code == 200:
                return response.json()
            else:
                logger.warning(f"Semantic search failed: {response.status_code}")
                return {'results': []}
        
        except Exception as e:
            logger.error(f"Failed to perform semantic search: {e}")
            return {'results': []}
    
    def check_analyst_override(
        self,
        finding1_id: uuid.UUID,
        finding2_id: uuid.UUID,
        tenant_id: uuid.UUID
    ) -> Dict[str, Any]:
        """
        Check if analyst has manually split/merged these findings
        
        Args:
            finding1_id: First finding UUID
            finding2_id: Second finding UUID
            tenant_id: Tenant UUID
        
        Returns:
            Dict with 'has_override' (bool), 'action', 'analyst_email'
        """
        try:
            response = requests.get(
                f"{self.base_url}/api/v1/ontology/analyst/check-override",
                params={
                    'finding1_id': str(finding1_id),
                    'finding2_id': str(finding2_id)
                },
                headers={
                    'Authorization': f'Bearer {self._get_token()}',
                    'X-Tenant-ID': str(tenant_id)
                },
                timeout=self.timeout
            )
            
            if response.status_code == 200:
                return response.json()
            else:
                return {'has_override': False}
        
        except Exception as e:
            logger.error(f"Failed to check analyst override: {e}")
            return {'has_override': False}
    
    def create_or_link_cluster(
        self,
        finding_id: uuid.UUID,
        canonical_finding_id: uuid.UUID,
        similarity_score: float,
        tenant_id: uuid.UUID,
        scope_key: str
    ) -> Dict[str, Any]:
        """
        Create or link to similarity cluster
        
        Args:
            finding_id: New finding UUID
            canonical_finding_id: Canonical finding UUID
            similarity_score: Cosine similarity
            tenant_id: Tenant UUID
            scope_key: Cluster scope (tenant + asset + env)
        
        Returns:
            Dict with 'cluster_id'
        """
        try:
            response = requests.post(
                f"{self.base_url}/api/v1/ontology/clusters",
                json={
                    'finding_id': str(finding_id),
                    'canonical_finding_id': str(canonical_finding_id),
                    'similarity_score': similarity_score,
                    'scope_key': scope_key
                },
                headers={
                    'Authorization': f'Bearer {self._get_token()}',
                    'X-Tenant-ID': str(tenant_id)
                },
                timeout=self.timeout
            )
            
            if response.status_code in [200, 201]:
                return response.json()
            else:
                logger.warning(f"Create/link cluster failed: {response.status_code}")
                # Return placeholder
                return {'cluster_id': str(uuid.uuid4())}
        
        except Exception as e:
            logger.error(f"Failed to create/link cluster: {e}")
            return {'cluster_id': str(uuid.uuid4())}
    
    # ===========================
    # CONTEXT ENRICHMENT (PR #4)
    # ===========================
    
    def get_asset_context(
        self,
        asset_urn: str,
        tenant_id: uuid.UUID
    ) -> Dict[str, Any]:
        """
        Get asset context for enrichment
        
        Args:
            asset_urn: Asset URN
            tenant_id: Tenant UUID
        
        Returns:
            Dict with criticality, metadata, compliance_frameworks, control_coverage_score
        """
        try:
            response = requests.get(
                f"{self.base_url}/api/v1/ontology/assets/context",
                params={
                    'asset_urn': asset_urn
                },
                headers={
                    'Authorization': f'Bearer {self._get_token()}',
                    'X-Tenant-ID': str(tenant_id)
                },
                timeout=self.timeout
            )
            
            if response.status_code == 200:
                return response.json()
            else:
                return {}
        
        except Exception as e:
            logger.error(f"Failed to get asset context: {e}")
            return {}
    
    def get_finding_history(
        self,
        finding_identifier: Dict[str, Any],
        asset_urn: str,
        tenant_id: uuid.UUID
    ) -> Dict[str, Any]:
        """
        Get finding history for temporal context
        
        Args:
            finding_identifier: Dict with CWE/CVE/rule_id
            asset_urn: Asset URN
            tenant_id: Tenant UUID
        
        Returns:
            Dict with first_seen_at, times_fixed, last_fixed_at
        """
        try:
            response = requests.post(
                f"{self.base_url}/api/v1/ontology/findings/history",
                json={
                    'identifiers': finding_identifier,
                    'asset_urn': asset_urn
                },
                headers={
                    'Authorization': f'Bearer {self._get_token()}',
                    'X-Tenant-ID': str(tenant_id)
                },
                timeout=self.timeout
            )
            
            if response.status_code == 200:
                return response.json()
            else:
                return {}
        
        except Exception as e:
            logger.error(f"Failed to get finding history: {e}")
            return {}
    
    def query_related_findings(
        self,
        asset_urn: str,
        tenant_id: uuid.UUID,
        days_lookback: int,
        status: str = 'open'
    ) -> Dict[str, Any]:
        """
        Query related findings for attack chain detection
        
        Args:
            asset_urn: Asset URN
            tenant_id: Tenant UUID
            days_lookback: How many days to look back
            status: Finding status filter
        
        Returns:
            Dict with 'findings' list
        """
        try:
            response = requests.get(
                f"{self.base_url}/api/v1/ontology/findings/related",
                params={
                    'asset_urn': asset_urn,
                    'days_lookback': days_lookback,
                    'status': status
                },
                headers={
                    'Authorization': f'Bearer {self._get_token()}',
                    'X-Tenant-ID': str(tenant_id)
                },
                timeout=self.timeout
            )
            
            if response.status_code == 200:
                return response.json()
            else:
                return {'findings': []}
        
        except Exception as e:
            logger.error(f"Failed to query related findings: {e}")
            return {'findings': []}
