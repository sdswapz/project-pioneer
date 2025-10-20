# Project PIONEER - Canonical Key Generator
# Reference: docs/IMPLEMENTATION_GUIDE.md Section 6 (lines 954-1052)

import hashlib
import json
from typing import Dict, Any


class CanonicalKeyGenerator:
    """
    Generate deterministic canonical keys per category
    
    Canonical keys are human-readable, category-specific identifiers used for deduplication.
    Each category has its own key format based on the most stable identifying fields.
    
    Categories:
    1. SAST: tenant|asset|file|line|rule_id
    2. Secrets: tenant|asset|file|rule_id|signature
    3. SCA: tenant|asset|cve|package@version
    4. DAST: tenant|asset|endpoint|method|rule_id
    5. Cloud/IaC: tenant|asset|rule_id
    """
    
    @staticmethod
    def generate(core_record: Dict[str, Any]) -> Dict[str, Any]:
        """
        Generate canonical key + projection hash
        
        Args:
            core_record: Dict containing the Core Record data
        
        Returns:
            Dict with:
                - canonical_key: str (human-readable key)
                - projection_hash: str (SHA256 of canonical projection)
                - canonical_projection: dict (for debugging drift)
        """
        category = core_record['finding']['category']
        tenant_id = core_record['tenant']['id']
        
        # Generate canonical projection (field-order independent)
        projection = CanonicalProjection.project(core_record)
        
        # Generate human-readable canonical key
        if category == 'sast':
            key = CanonicalKeyGenerator._sast_key(tenant_id, core_record, projection)
        
        elif category == 'secrets':
            key = CanonicalKeyGenerator._secrets_key(tenant_id, core_record, projection)
        
        elif category in ['sca', 'container']:
            key = CanonicalKeyGenerator._sca_key(tenant_id, core_record, projection)
        
        elif category in ['dast', 'api_security']:
            key = CanonicalKeyGenerator._dast_key(tenant_id, core_record, projection)
        
        elif category in ['cloud', 'iac']:
            key = CanonicalKeyGenerator._cloud_key(tenant_id, core_record, projection)
        
        else:
            # Generic fallback
            key = CanonicalKeyGenerator._generic_key(tenant_id, core_record, projection)
        
        return {
            'canonical_key': key,
            'projection_hash': projection['projection_hash'],
            'canonical_projection': projection['projection']
        }
    
    @staticmethod
    def _sast_key(tenant_id: str, record: Dict, projection: Dict) -> str:
        """SAST: tenant|asset|file|line|rule_id"""
        asset_urn = record['asset']['urn']
        file_path = projection['projection'].get('file', '')
        line = projection['projection'].get('line', 0)
        rule_id = projection['projection'].get('rule_id', '')
        
        return f"sast://{tenant_id}|{asset_urn}|{file_path}:{line}|{rule_id}"
    
    @staticmethod
    def _secrets_key(tenant_id: str, record: Dict, projection: Dict) -> str:
        """Secrets: tenant|asset|file|rule_id|signature"""
        asset_urn = record['asset']['urn']
        file_path = projection['projection'].get('file', '')
        rule_id = projection['projection'].get('rule_id', '')
        secret_sig = projection['projection'].get('secret_signature', '')
        
        return f"secret://{tenant_id}|{asset_urn}|{file_path}|{rule_id}|{secret_sig}"
    
    @staticmethod
    def _sca_key(tenant_id: str, record: Dict, projection: Dict) -> str:
        """SCA: tenant|asset|cve|package@version"""
        asset_urn = record['asset']['urn']
        cve = projection['projection'].get('cve', '')
        package = projection['projection'].get('package', '')
        version = projection['projection'].get('version', '')
        
        return f"sca://{tenant_id}|{asset_urn}|{cve}|{package}@{version}"
    
    @staticmethod
    def _dast_key(tenant_id: str, record: Dict, projection: Dict) -> str:
        """DAST: tenant|asset|endpoint|method|rule_id"""
        asset_urn = record['asset']['urn']
        endpoint = projection['projection'].get('endpoint', '')
        method = projection['projection'].get('method', '')
        rule_id = projection['projection'].get('rule_id', '')
        
        return f"dast://{tenant_id}|{asset_urn}|{endpoint}|{method}|{rule_id}"
    
    @staticmethod
    def _cloud_key(tenant_id: str, record: Dict, projection: Dict) -> str:
        """Cloud/IaC: tenant|asset|rule_id"""
        asset_urn = record['asset']['urn']
        rule_id = projection['projection'].get('rule_id', '')
        
        return f"cloud://{tenant_id}|{asset_urn}|{rule_id}"
    
    @staticmethod
    def _generic_key(tenant_id: str, record: Dict, projection: Dict) -> str:
        """Generic: tenant|asset|external_id"""
        asset_urn = record['asset']['urn']
        external_id = record['external'].get('id', '')
        
        return f"generic://{tenant_id}|{asset_urn}|{external_id}"


class CanonicalProjection:
    """
    Generate canonical JSON projection for field-order independence
    
    Rules:
    1. Sorted keys (alphabetically)
    2. Trimmed whitespace
    3. Lowercase (rule_ids, titles)
    4. Omit null/empty values
    5. Sort arrays
    6. Integers (no floats for counts)
    
    This ensures the same finding generates the same projection hash regardless of
    field order or minor formatting differences.
    """
    
    @staticmethod
    def project(record: Dict[str, Any]) -> Dict[str, Any]:
        """
        Project Core Record to canonical form
        
        Args:
            record: Core Record dict
        
        Returns:
            Dict with 'projection' and 'projection_hash'
        """
        category = record['finding']['category']
        
        if category == 'sast':
            return CanonicalProjection._sast_projection(record)
        elif category == 'secrets':
            return CanonicalProjection._secrets_projection(record)
        elif category in ['sca', 'container']:
            return CanonicalProjection._sca_projection(record)
        elif category in ['dast', 'api_security']:
            return CanonicalProjection._dast_projection(record)
        elif category in ['cloud', 'iac']:
            return CanonicalProjection._cloud_projection(record)
        else:
            return CanonicalProjection._generic_projection(record)
    
    @staticmethod
    def _sast_projection(record: Dict) -> Dict:
        """SAST projection: file, line, rule_id, title"""
        finding = record['finding']
        location = finding.get('location', {})
        identifiers = finding.get('identifiers', {})
        
        # Normalize title (lowercase, sorted words)
        title = finding['title'].strip().lower()
        title_normalized = ' '.join(sorted(set(title.split())))
        
        # Normalize file path (forward slashes, strip)
        file_path = location.get('file', '').strip().replace('\\', '/')
        
        projection = {
            'asset_urn': record['asset']['urn'].strip(),
            'file': file_path,
            'line': int(location.get('line', 0)),
            'rule_id': identifiers.get('rule_id', '').strip().lower(),
            'tenant_id': record['tenant']['id'],
            'title_normalized': title_normalized
        }
        
        # Remove empty values
        projection = {k: v for k, v in projection.items() if v not in ('', 0, None)}
        
        # Generate deterministic JSON
        canonical_json = json.dumps(projection, sort_keys=True, separators=(',', ':'))
        projection_hash = hashlib.sha256(canonical_json.encode()).hexdigest()
        
        return {
            'projection': projection,
            'projection_hash': projection_hash
        }
    
    @staticmethod
    def _secrets_projection(record: Dict) -> Dict:
        """Secrets projection: file, rule_id, secret_signature"""
        finding = record['finding']
        location = finding.get('location', {})
        identifiers = finding.get('identifiers', {})
        
        # Generate secret signature (hash of secret type + partial value)
        # In production, this would hash the actual secret pattern
        secret_signature = hashlib.sha256(
            f"{finding['title']}{location.get('line', 0)}".encode()
        ).hexdigest()[:16]
        
        projection = {
            'asset_urn': record['asset']['urn'].strip(),
            'file': location.get('file', '').strip().replace('\\', '/'),
            'rule_id': identifiers.get('rule_id', '').strip().lower(),
            'secret_signature': secret_signature,
            'tenant_id': record['tenant']['id']
        }
        
        projection = {k: v for k, v in projection.items() if v}
        
        canonical_json = json.dumps(projection, sort_keys=True, separators=(',', ':'))
        projection_hash = hashlib.sha256(canonical_json.encode()).hexdigest()
        
        return {'projection': projection, 'projection_hash': projection_hash}
    
    @staticmethod
    def _sca_projection(record: Dict) -> Dict:
        """SCA projection: cve, package, version"""
        finding = record['finding']
        identifiers = finding.get('identifiers', {})
        
        # Extract CVE (first one if multiple)
        cves = identifiers.get('cve', [])
        cve = cves[0] if cves else ''
        
        # Extract package from asset metadata or title
        asset_metadata = record['asset'].get('metadata', {})
        package = asset_metadata.get('package', '')
        version = asset_metadata.get('version', '')
        
        projection = {
            'asset_urn': record['asset']['urn'].strip(),
            'cve': cve.strip().upper(),
            'package': package.strip().lower(),
            'tenant_id': record['tenant']['id'],
            'version': version.strip()
        }
        
        projection = {k: v for k, v in projection.items() if v}
        
        canonical_json = json.dumps(projection, sort_keys=True, separators=(',', ':'))
        projection_hash = hashlib.sha256(canonical_json.encode()).hexdigest()
        
        return {'projection': projection, 'projection_hash': projection_hash}
    
    @staticmethod
    def _dast_projection(record: Dict) -> Dict:
        """DAST projection: endpoint, method, rule_id"""
        finding = record['finding']
        location = finding.get('location', {})
        identifiers = finding.get('identifiers', {})
        
        # Extract endpoint from location or asset metadata
        endpoint = location.get('endpoint', '')
        method = location.get('method', 'GET').upper()
        
        projection = {
            'asset_urn': record['asset']['urn'].strip(),
            'endpoint': endpoint.strip(),
            'method': method,
            'rule_id': identifiers.get('rule_id', '').strip().lower(),
            'tenant_id': record['tenant']['id']
        }
        
        projection = {k: v for k, v in projection.items() if v}
        
        canonical_json = json.dumps(projection, sort_keys=True, separators=(',', ':'))
        projection_hash = hashlib.sha256(canonical_json.encode()).hexdigest()
        
        return {'projection': projection, 'projection_hash': projection_hash}
    
    @staticmethod
    def _cloud_projection(record: Dict) -> Dict:
        """Cloud/IaC projection: rule_id, resource_urn"""
        finding = record['finding']
        identifiers = finding.get('identifiers', {})
        
        projection = {
            'asset_urn': record['asset']['urn'].strip(),
            'rule_id': identifiers.get('rule_id', '').strip().lower(),
            'tenant_id': record['tenant']['id']
        }
        
        projection = {k: v for k, v in projection.items() if v}
        
        canonical_json = json.dumps(projection, sort_keys=True, separators=(',', ':'))
        projection_hash = hashlib.sha256(canonical_json.encode()).hexdigest()
        
        return {'projection': projection, 'projection_hash': projection_hash}
    
    @staticmethod
    def _generic_projection(record: Dict) -> Dict:
        """Generic projection: external_id, title"""
        finding = record['finding']
        external_id = record['external'].get('id', '')
        
        title = finding['title'].strip().lower()
        title_normalized = ' '.join(sorted(set(title.split())))
        
        projection = {
            'asset_urn': record['asset']['urn'].strip(),
            'external_id': external_id,
            'tenant_id': record['tenant']['id'],
            'title_normalized': title_normalized
        }
        
        projection = {k: v for k, v in projection.items() if v}
        
        canonical_json = json.dumps(projection, sort_keys=True, separators=(',', ':'))
        projection_hash = hashlib.sha256(canonical_json.encode()).hexdigest()
        
        return {'projection': projection, 'projection_hash': projection_hash}

