# Project PIONEER - Attack Chain Detector
# Reference: Semantic + Contextual Intelligence Plan, PR #4

import logging
from typing import Dict, List, Any, Optional, Tuple
from uuid import UUID

logger = logging.getLogger(__name__)


class AttackChainDetector:
    """
    Detect attack chains across related findings
    
    Attack Chain Patterns:
    ======================
    
    1. **Exploit Chain** (CVSS exploit maturity)
       - Vuln with known exploit → Higher risk
       - Multiple vulns with exploit → Compound risk
       - Example: RCE + Auth Bypass = Critical chain
    
    2. **Data Flow Chain** (Information disclosure → Escalation)
       - Info leak + privilege escalation
       - SQL injection → data exfiltration
       - SSRF → cloud metadata access
    
    3. **Lateral Movement Chain**
       - Container escape + network access
       - Service account compromise + k8s API access
    
    4. **Supply Chain Attack** (SCA dependencies)
       - Compromised package + transitive deps
       - Multiple vulns in dependency tree
    
    5. **Configuration Drift** (IaC + Runtime)
       - IaC finding (planned) + Cloud finding (runtime)
       - Indicates drift or manual changes
    
    Detection Strategy:
    ===================
    1. Query Magellan for related findings (same asset + recent)
    2. Compute semantic similarity (correlation threshold: 0.70)
    3. Check attack chain patterns (rules + ML)
    4. Build attack graph with severity amplification
    5. Return chain metadata for risk engine
    
    Severity Amplification:
    =======================
    - Single high vuln: severity = high
    - Two related high vulns: severity = critical (chain detected)
    - Three+ related vulns: severity = critical + priority flag
    
    Example Chains:
    ===============
    Chain 1: RCE + Auth Bypass
      - Finding 1: SQL injection (high) in /admin/login
      - Finding 2: Auth bypass (medium) in /admin/*
      - Chain: Attacker can inject SQL + bypass auth = CRITICAL
      - Amplification: +1 severity level
    
    Chain 2: Info Leak + Privilege Escalation
      - Finding 1: Path traversal (medium) exposes /etc/passwd
      - Finding 2: Weak sudo config (low) allows privilege escalation
      - Chain: Attacker reads passwd + escalates = HIGH
      - Amplification: +1 severity level
    
    Chain 3: Container Escape + Network Access
      - Finding 1: Container escape (high) via misconfigured mount
      - Finding 2: Unrestricted egress (low) to internet
      - Chain: Escape container + exfiltrate data = CRITICAL
      - Amplification: +1 severity level
    """
    
    def __init__(self, magellan_client=None):
        """
        Initialize attack chain detector
        
        Args:
            magellan_client: Optional MagellanClient instance
        """
        if magellan_client:
            self.magellan = magellan_client
        else:
            from export.magellan_client import MagellanClient
            self.magellan = MagellanClient()
        
        # Attack chain patterns (rule-based)
        self.chain_patterns = self._load_chain_patterns()
    
    def detect_attack_chains(
        self,
        finding_data: Dict[str, Any],
        asset_urn: str,
        tenant_id: UUID,
        embedding: Optional[List[float]] = None
    ) -> Dict[str, Any]:
        """
        Detect attack chains for a finding
        
        Args:
            finding_data: Finding dict (title, severity, identifiers, location)
            asset_urn: Asset URN
            tenant_id: Tenant UUID
            embedding: Optional 384D embedding for semantic correlation
        
        Returns:
            Dict with:
                - is_part_of_chain: bool
                - chain_id: UUID (if part of chain)
                - chain_type: str (exploit, data_flow, lateral_movement, etc.)
                - related_findings: List[Dict] (related findings in chain)
                - severity_amplification: int (+0, +1, +2)
                - attack_path: List[str] (step-by-step attack narrative)
        
        Example:
            detector = AttackChainDetector()
            chain = detector.detect_attack_chains(
                finding_data={'title': 'SQL Injection', 'severity': 'high', ...},
                asset_urn='repo://github.com/acme/api',
                tenant_id=tenant_id,
                embedding=[...]
            )
            
            if chain['is_part_of_chain']:
                print(f"Chain detected: {chain['chain_type']}")
                print(f"Severity amplification: +{chain['severity_amplification']}")
                print(f"Attack path: {chain['attack_path']}")
        """
        result = {
            'is_part_of_chain': False,
            'chain_id': None,
            'chain_type': None,
            'related_findings': [],
            'severity_amplification': 0,
            'attack_path': []
        }
        
        try:
            # 1. Query related findings (same asset, recent, open)
            related_findings = self._query_related_findings(
                asset_urn=asset_urn,
                tenant_id=tenant_id,
                days_lookback=90
            )
            
            if not related_findings:
                return result
            
            # 2. Filter by semantic correlation (if embedding available)
            if embedding:
                related_findings = self._filter_by_semantic_correlation(
                    query_finding=finding_data,
                    query_embedding=embedding,
                    candidates=related_findings,
                    min_score=0.70  # Correlation threshold (lower than dedup)
                )
            
            if not related_findings:
                return result
            
            # 3. Detect chain patterns
            chains = self._detect_chain_patterns(
                finding_data=finding_data,
                related_findings=related_findings
            )
            
            if not chains:
                return result
            
            # 4. Select strongest chain
            strongest_chain = max(chains, key=lambda c: c['severity_amplification'])
            
            # 5. Build attack path narrative
            attack_path = self._build_attack_path(
                finding_data=finding_data,
                chain=strongest_chain
            )
            
            result = {
                'is_part_of_chain': True,
                'chain_id': strongest_chain['chain_id'],
                'chain_type': strongest_chain['chain_type'],
                'related_findings': strongest_chain['related_findings'],
                'severity_amplification': strongest_chain['severity_amplification'],
                'attack_path': attack_path
            }
        
        except Exception as e:
            logger.error(f"Failed to detect attack chains: {e}")
        
        return result
    
    def _query_related_findings(
        self,
        asset_urn: str,
        tenant_id: UUID,
        days_lookback: int
    ) -> List[Dict[str, Any]]:
        """
        Query related findings from Magellan
        
        Returns:
            List of finding dicts (open findings on same asset, recent)
        """
        try:
            response = self.magellan.query_related_findings(
                asset_urn=asset_urn,
                tenant_id=tenant_id,
                days_lookback=days_lookback,
                status='open'
            )
            
            return response.get('findings', [])
        
        except Exception as e:
            logger.error(f"Failed to query related findings: {e}")
            return []
    
    def _filter_by_semantic_correlation(
        self,
        query_finding: Dict[str, Any],
        query_embedding: List[float],
        candidates: List[Dict[str, Any]],
        min_score: float
    ) -> List[Dict[str, Any]]:
        """
        Filter candidates by semantic similarity
        
        Uses correlation threshold (0.70) - lower than dedup (0.88)
        to catch related but not identical findings
        
        Returns:
            Filtered list of candidates
        """
        from ingestion.semantic_engine import SemanticEngine
        
        filtered = []
        
        for candidate in candidates:
            if 'embedding' not in candidate:
                continue
            
            # Compute exact cosine
            similarity = SemanticEngine.cosine_similarity_exact(
                query_embedding,
                candidate['embedding']
            )
            
            if similarity >= min_score:
                candidate['correlation_score'] = similarity
                filtered.append(candidate)
        
        # Sort by correlation score (highest first)
        filtered.sort(key=lambda f: f['correlation_score'], reverse=True)
        
        return filtered
    
    def _detect_chain_patterns(
        self,
        finding_data: Dict[str, Any],
        related_findings: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        Detect attack chain patterns using rules
        
        Returns:
            List of detected chains with metadata
        """
        chains = []
        
        # Extract finding metadata
        title = finding_data.get('title', '').lower()
        identifiers = finding_data.get('identifiers', {})
        severity = finding_data.get('severity', '').lower()
        location = finding_data.get('location', {})
        
        # Pattern 1: Exploit Chain (known exploits)
        exploit_chain = self._detect_exploit_chain(
            finding_data=finding_data,
            related_findings=related_findings
        )
        if exploit_chain:
            chains.append(exploit_chain)
        
        # Pattern 2: Data Flow Chain
        data_flow_chain = self._detect_data_flow_chain(
            finding_data=finding_data,
            related_findings=related_findings
        )
        if data_flow_chain:
            chains.append(data_flow_chain)
        
        # Pattern 3: Lateral Movement
        lateral_movement_chain = self._detect_lateral_movement_chain(
            finding_data=finding_data,
            related_findings=related_findings
        )
        if lateral_movement_chain:
            chains.append(lateral_movement_chain)
        
        # Pattern 4: Supply Chain
        supply_chain = self._detect_supply_chain(
            finding_data=finding_data,
            related_findings=related_findings
        )
        if supply_chain:
            chains.append(supply_chain)
        
        # Pattern 5: Configuration Drift
        config_drift = self._detect_config_drift(
            finding_data=finding_data,
            related_findings=related_findings
        )
        if config_drift:
            chains.append(config_drift)
        
        return chains
    
    def _detect_exploit_chain(
        self,
        finding_data: Dict[str, Any],
        related_findings: List[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """Detect exploit chain (RCE + Auth Bypass, etc.)"""
        
        title = finding_data.get('title', '').lower()
        
        # Check if current finding is high-impact
        high_impact_keywords = ['rce', 'remote code execution', 'sql injection', 'command injection']
        if not any(kw in title for kw in high_impact_keywords):
            return None
        
        # Look for auth bypass or privilege escalation in related findings
        for related in related_findings:
            related_title = related.get('title', '').lower()
            
            if any(kw in related_title for kw in ['auth bypass', 'authentication bypass', 'privilege escalation']):
                import uuid
                return {
                    'chain_id': uuid.uuid4(),
                    'chain_type': 'exploit_chain',
                    'related_findings': [related],
                    'severity_amplification': 2,  # Critical chain
                    'confidence': 0.90
                }
        
        return None
    
    def _detect_data_flow_chain(
        self,
        finding_data: Dict[str, Any],
        related_findings: List[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """Detect data flow chain (Info leak → Escalation)"""
        
        title = finding_data.get('title', '').lower()
        
        # Info leak keywords
        info_leak = any(kw in title for kw in ['path traversal', 'directory listing', 'information disclosure', 'ssrf'])
        
        if not info_leak:
            return None
        
        # Look for escalation in related findings
        for related in related_findings:
            related_title = related.get('title', '').lower()
            
            if any(kw in related_title for kw in ['privilege escalation', 'code execution', 'file write']):
                import uuid
                return {
                    'chain_id': uuid.uuid4(),
                    'chain_type': 'data_flow_chain',
                    'related_findings': [related],
                    'severity_amplification': 1,
                    'confidence': 0.80
                }
        
        return None
    
    def _detect_lateral_movement_chain(
        self,
        finding_data: Dict[str, Any],
        related_findings: List[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """Detect lateral movement (Container escape + Network access)"""
        
        title = finding_data.get('title', '').lower()
        
        # Container/workload escape
        escape = any(kw in title for kw in ['container escape', 'privileged container', 'host mount'])
        
        if not escape:
            return None
        
        # Look for network access in related findings
        for related in related_findings:
            related_title = related.get('title', '').lower()
            
            if any(kw in related_title for kw in ['egress', 'network policy', 'unrestricted access']):
                import uuid
                return {
                    'chain_id': uuid.uuid4(),
                    'chain_type': 'lateral_movement',
                    'related_findings': [related],
                    'severity_amplification': 2,
                    'confidence': 0.85
                }
        
        return None
    
    def _detect_supply_chain(
        self,
        finding_data: Dict[str, Any],
        related_findings: List[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """Detect supply chain attack (compromised package + deps)"""
        
        identifiers = finding_data.get('identifiers', {})
        
        # Must be SCA finding
        if 'package' not in identifiers:
            return None
        
        # Look for multiple vulns in same package or related deps
        package_vulns = []
        for related in related_findings:
            related_identifiers = related.get('identifiers', {})
            
            if 'package' in related_identifiers:
                package_vulns.append(related)
        
        if len(package_vulns) >= 2:
            import uuid
            return {
                'chain_id': uuid.uuid4(),
                'chain_type': 'supply_chain',
                'related_findings': package_vulns[:3],  # Top 3
                'severity_amplification': 1,
                'confidence': 0.75
            }
        
        return None
    
    def _detect_config_drift(
        self,
        finding_data: Dict[str, Any],
        related_findings: List[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """Detect configuration drift (IaC vs Runtime)"""
        
        # Check if current finding is IaC
        category = finding_data.get('category', '').lower()
        if category != 'iac':
            return None
        
        # Look for cloud/runtime findings on same resource
        for related in related_findings:
            related_category = related.get('category', '').lower()
            
            if related_category in ['cloud', 'runtime']:
                import uuid
                return {
                    'chain_id': uuid.uuid4(),
                    'chain_type': 'config_drift',
                    'related_findings': [related],
                    'severity_amplification': 1,
                    'confidence': 0.70
                }
        
        return None
    
    def _build_attack_path(
        self,
        finding_data: Dict[str, Any],
        chain: Dict[str, Any]
    ) -> List[str]:
        """
        Build step-by-step attack path narrative
        
        Returns:
            List of attack steps (human-readable)
        """
        chain_type = chain['chain_type']
        related_findings = chain['related_findings']
        
        if chain_type == 'exploit_chain':
            return [
                f"Step 1: Exploit {finding_data.get('title')} to gain initial access",
                f"Step 2: Use {related_findings[0].get('title')} to escalate privileges",
                "Step 3: Achieve full system compromise"
            ]
        
        elif chain_type == 'data_flow_chain':
            return [
                f"Step 1: Exploit {finding_data.get('title')} to leak sensitive information",
                f"Step 2: Use leaked data to exploit {related_findings[0].get('title')}",
                "Step 3: Escalate to code execution or data exfiltration"
            ]
        
        elif chain_type == 'lateral_movement':
            return [
                f"Step 1: Exploit {finding_data.get('title')} to escape containment",
                f"Step 2: Use {related_findings[0].get('title')} for lateral movement",
                "Step 3: Compromise additional systems or data"
            ]
        
        elif chain_type == 'supply_chain':
            return [
                f"Step 1: Compromise dependency {finding_data.get('identifiers', {}).get('package')}",
                f"Step 2: Exploit {len(related_findings)} related vulnerabilities in dependency tree",
                "Step 3: Achieve supply chain attack impact"
            ]
        
        elif chain_type == 'config_drift':
            return [
                f"Step 1: Configuration drift detected between IaC and runtime",
                f"Step 2: Manual change introduced {related_findings[0].get('title')}",
                "Step 3: Review and remediate configuration inconsistency"
            ]
        
        else:
            return [
                f"Step 1: Exploit {finding_data.get('title')}",
                f"Step 2: Chain with {len(related_findings)} related findings",
                "Step 3: Compound attack impact"
            ]
    
    def _load_chain_patterns(self) -> Dict[str, Any]:
        """
        Load attack chain patterns (rules + ML)
        
        Returns:
            Dict of chain pattern definitions
        """
        return {
            'exploit_chain': {
                'keywords': ['rce', 'sql injection', 'command injection'],
                'related_keywords': ['auth bypass', 'privilege escalation'],
                'severity_boost': 2
            },
            'data_flow_chain': {
                'keywords': ['path traversal', 'information disclosure', 'ssrf'],
                'related_keywords': ['privilege escalation', 'code execution'],
                'severity_boost': 1
            },
            'lateral_movement': {
                'keywords': ['container escape', 'privileged container'],
                'related_keywords': ['egress', 'network policy'],
                'severity_boost': 2
            },
            'supply_chain': {
                'min_related_count': 2,
                'category': 'sca',
                'severity_boost': 1
            },
            'config_drift': {
                'category': 'iac',
                'related_category': ['cloud', 'runtime'],
                'severity_boost': 1
            }
        }


def get_attack_chain_detector() -> AttackChainDetector:
    """Get singleton attack chain detector instance"""
    if not hasattr(get_attack_chain_detector, '_instance'):
        get_attack_chain_detector._instance = AttackChainDetector()
    return get_attack_chain_detector._instance

