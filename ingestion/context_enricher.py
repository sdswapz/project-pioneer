# Project PIONEER - Context Enrichment Service
# Reference: Semantic + Contextual Intelligence Plan, PR #4

import logging
from typing import Dict, List, Any, Optional
from uuid import UUID
from django.conf import settings
from django.utils import timezone
from datetime import timedelta

logger = logging.getLogger(__name__)


class ContextEnricher:
    """
    Context enrichment service for intelligent risk scoring
    
    Enriches findings with:
    =====================
    
    1. Temporal Context
       - First seen → last seen trending
       - Time-to-detection (exploit published → finding created)
       - Recurrence patterns (fixed → reopened)
    
    2. Environmental Context
       - Environment: dev/staging/prod
       - Deployment zone: public/private/dmz
       - Network exposure: internet-facing, internal, isolated
    
    3. Business Context
       - Asset criticality (1-5 from Magellan)
       - Business unit (from CMDB)
       - Data classification (public, internal, confidential, restricted)
       - Revenue impact (critical-path services)
    
    4. Code Context
       - Language ecosystem (npm, pip, maven)
       - Dependency depth (direct vs transitive)
       - Code ownership (active vs orphaned)
       - Repository velocity (commits/month)
    
    5. Attack Surface Context
       - Endpoint exposure (public API, admin, internal)
       - Authentication required (none, basic, mfa)
       - Data sensitivity (PII, PCI, PHI, secrets)
       - External integrations (count, trust level)
    
    Influence on Risk:
    ==================
    - prod + critical asset + public API → +2 severity
    - dev + low criticality → -1 severity
    - Recurrent issue (fixed 3x) → +1 severity
    - Orphaned code + high severity → flag for immediate review
    
    Data Sources:
    =============
    1. Magellan ontology (asset graph, control coverage)
    2. Hermes connector metadata (tool, version, scan frequency)
    3. CMDB (business unit, ownership, SLAs)
    4. Git metadata (commits, contributors, last modified)
    5. User-provided tags (asset metadata)
    """
    
    def __init__(self, magellan_client=None):
        """
        Initialize context enricher
        
        Args:
            magellan_client: Optional MagellanClient instance (for testing)
        """
        if magellan_client:
            self.magellan = magellan_client
        else:
            from export.magellan_client import MagellanClient
            self.magellan = MagellanClient()
    
    def enrich_finding(
        self,
        finding_data: Dict[str, Any],
        asset_urn: str,
        tenant_id: UUID,
        existing_context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Enrich finding with full contextual dimensions
        
        Args:
            finding_data: Finding dict (title, severity, identifiers, location)
            asset_urn: Asset URN
            tenant_id: Tenant UUID
            existing_context: Partial context from ingestion (env, criticality)
        
        Returns:
            Complete context dict with all dimensions
        
        Example:
            enricher = ContextEnricher()
            context = enricher.enrich_finding(
                finding_data={'title': 'SQL Injection', 'severity': 'high', ...},
                asset_urn='repo://github.com/acme/payments-api',
                tenant_id=tenant_id,
                existing_context={'env': 'prod', 'criticality': 3}
            )
            
            # Returns:
            {
                # Temporal
                'first_seen_at': '2025-01-01T00:00:00Z',
                'recurrence_count': 3,
                'time_to_detection_days': 7,
                
                # Environmental
                'env': 'prod',
                'deployment_zone': 'public',
                'network_exposure': 'internet-facing',
                
                # Business
                'criticality': 5,  # Enriched from Magellan
                'business_unit': 'Payments',
                'data_classification': 'restricted',
                'revenue_impact': 'critical-path',
                
                # Code
                'language_ecosystem': 'python',
                'dependency_depth': 'direct',
                'code_ownership': 'active',
                'repo_velocity': 'high',
                
                # Attack Surface
                'endpoint_exposure': 'public_api',
                'authentication_required': 'mfa',
                'data_sensitivity': ['PII', 'PCI'],
                'external_integrations_count': 12,
                
                # Compliance
                'compliance_frameworks': ['SOC2', 'PCI-DSS'],
                'control_coverage_score': 0.78,
                
                # Risk Adjustment
                'contextual_risk_adjustment': +2,  # Severity adjustment
                'adjustment_reasons': [
                    'prod environment (+1)',
                    'critical asset (+1)',
                    'public API (+0.5)',
                    'PCI data (+0.5)'
                ]
            }
        """
        enriched_context = existing_context.copy()
        
        # Track enrichment timestamp
        enriched_context['context_enriched_at'] = timezone.now().isoformat()
        
        # 1. Temporal Context
        temporal = self._enrich_temporal_context(
            finding_data=finding_data,
            asset_urn=asset_urn,
            tenant_id=tenant_id
        )
        enriched_context.update(temporal)
        
        # 2. Environmental Context (enhance existing)
        environmental = self._enrich_environmental_context(
            asset_urn=asset_urn,
            tenant_id=tenant_id,
            current_env=existing_context.get('env', 'unknown')
        )
        enriched_context.update(environmental)
        
        # 3. Business Context
        business = self._enrich_business_context(
            asset_urn=asset_urn,
            tenant_id=tenant_id,
            current_criticality=existing_context.get('criticality', 3)
        )
        enriched_context.update(business)
        
        # 4. Code Context
        code = self._enrich_code_context(
            finding_data=finding_data,
            asset_urn=asset_urn,
            tenant_id=tenant_id
        )
        enriched_context.update(code)
        
        # 5. Attack Surface Context
        attack_surface = self._enrich_attack_surface_context(
            finding_data=finding_data,
            asset_urn=asset_urn,
            tenant_id=tenant_id
        )
        enriched_context.update(attack_surface)
        
        # 6. Compliance Context
        compliance = self._enrich_compliance_context(
            asset_urn=asset_urn,
            tenant_id=tenant_id
        )
        enriched_context.update(compliance)
        
        # 7. Calculate Risk Adjustment
        risk_adjustment = self._calculate_contextual_risk_adjustment(enriched_context)
        enriched_context.update(risk_adjustment)
        
        # Track metrics
        from ingestion.metrics import context_enrichment_sources, contextual_risk_adjustments
        
        context_enrichment_sources.labels(source='magellan').inc()
        
        if risk_adjustment['contextual_risk_adjustment'] > 0:
            contextual_risk_adjustments.labels(direction='up').inc()
        elif risk_adjustment['contextual_risk_adjustment'] < 0:
            contextual_risk_adjustments.labels(direction='down').inc()
        
        return enriched_context
    
    def _enrich_temporal_context(
        self,
        finding_data: Dict[str, Any],
        asset_urn: str,
        tenant_id: UUID
    ) -> Dict[str, Any]:
        """
        Enrich with temporal patterns
        
        Returns:
            Dict with first_seen, recurrence_count, time_to_detection
        """
        context = {}
        
        # Query Magellan for finding history
        try:
            history = self.magellan.get_finding_history(
                finding_identifier=finding_data.get('identifiers', {}),
                asset_urn=asset_urn,
                tenant_id=tenant_id
            )
            
            if history:
                context['first_seen_at'] = history.get('first_seen_at')
                context['recurrence_count'] = history.get('times_fixed', 0)
                context['last_fixed_at'] = history.get('last_fixed_at')
                
                # Calculate time-to-detection (if CVE)
                if 'cve' in finding_data.get('identifiers', {}):
                    cve_published = history.get('cve_published_date')
                    finding_created = finding_data.get('created_at')
                    
                    if cve_published and finding_created:
                        from datetime import datetime
                        delta = datetime.fromisoformat(finding_created) - datetime.fromisoformat(cve_published)
                        context['time_to_detection_days'] = delta.days
            
            else:
                # First occurrence
                context['first_seen_at'] = timezone.now().isoformat()
                context['recurrence_count'] = 0
        
        except Exception as e:
            logger.error(f"Failed to enrich temporal context: {e}")
            context['first_seen_at'] = timezone.now().isoformat()
            context['recurrence_count'] = 0
        
        return context
    
    def _enrich_environmental_context(
        self,
        asset_urn: str,
        tenant_id: UUID,
        current_env: str
    ) -> Dict[str, Any]:
        """
        Enrich with deployment & network context
        
        Returns:
            Dict with env, deployment_zone, network_exposure
        """
        context = {'env': current_env}
        
        try:
            asset_data = self.magellan.get_asset_context(
                asset_urn=asset_urn,
                tenant_id=tenant_id
            )
            
            if asset_data:
                metadata = asset_data.get('metadata', {})
                
                # Deployment zone
                context['deployment_zone'] = metadata.get('deployment_zone', 'private')
                
                # Network exposure
                if metadata.get('internet_facing', False):
                    context['network_exposure'] = 'internet-facing'
                elif metadata.get('dmz', False):
                    context['network_exposure'] = 'dmz'
                else:
                    context['network_exposure'] = 'internal'
            
            else:
                # Defaults
                context['deployment_zone'] = 'private'
                context['network_exposure'] = 'internal'
        
        except Exception as e:
            logger.error(f"Failed to enrich environmental context: {e}")
            context['deployment_zone'] = 'private'
            context['network_exposure'] = 'internal'
        
        return context
    
    def _enrich_business_context(
        self,
        asset_urn: str,
        tenant_id: UUID,
        current_criticality: int
    ) -> Dict[str, Any]:
        """
        Enrich with business criticality & ownership
        
        Returns:
            Dict with criticality, business_unit, data_classification
        """
        context = {'criticality': current_criticality}
        
        try:
            asset_data = self.magellan.get_asset_context(
                asset_urn=asset_urn,
                tenant_id=tenant_id
            )
            
            if asset_data:
                # Override criticality from Magellan (source of truth)
                context['criticality'] = asset_data.get('criticality', current_criticality)
                
                metadata = asset_data.get('metadata', {})
                context['business_unit'] = metadata.get('business_unit', '')
                context['data_classification'] = metadata.get('data_classification', 'internal')
                
                # Revenue impact (critical-path services)
                if metadata.get('critical_path', False):
                    context['revenue_impact'] = 'critical-path'
                elif metadata.get('customer_facing', False):
                    context['revenue_impact'] = 'customer-facing'
                else:
                    context['revenue_impact'] = 'internal'
            
            else:
                context['business_unit'] = ''
                context['data_classification'] = 'internal'
                context['revenue_impact'] = 'internal'
        
        except Exception as e:
            logger.error(f"Failed to enrich business context: {e}")
            context['business_unit'] = ''
            context['data_classification'] = 'internal'
            context['revenue_impact'] = 'internal'
        
        return context
    
    def _enrich_code_context(
        self,
        finding_data: Dict[str, Any],
        asset_urn: str,
        tenant_id: UUID
    ) -> Dict[str, Any]:
        """
        Enrich with code ownership & velocity
        
        Returns:
            Dict with language_ecosystem, dependency_depth, ownership, velocity
        """
        context = {}
        
        try:
            # Extract language from asset URN or location
            location = finding_data.get('location', {})
            file_path = location.get('file', '')
            
            # Infer language from file extension
            if file_path.endswith(('.py', '.pyi')):
                context['language_ecosystem'] = 'python'
            elif file_path.endswith(('.js', '.ts', '.jsx', '.tsx')):
                context['language_ecosystem'] = 'javascript'
            elif file_path.endswith(('.java', '.kt', '.scala')):
                context['language_ecosystem'] = 'jvm'
            elif file_path.endswith(('.go',)):
                context['language_ecosystem'] = 'go'
            elif file_path.endswith(('.rb',)):
                context['language_ecosystem'] = 'ruby'
            else:
                context['language_ecosystem'] = 'unknown'
            
            # Dependency depth (from identifiers)
            identifiers = finding_data.get('identifiers', {})
            if 'package' in identifiers:
                # For SCA findings, check if direct or transitive
                context['dependency_depth'] = 'direct'  # TODO: Query dependency graph
            else:
                context['dependency_depth'] = 'not_applicable'
            
            # Code ownership (from Git metadata)
            # TODO: Query Git API for recent commits, contributors
            context['code_ownership'] = 'active'  # Placeholder
            context['repo_velocity'] = 'medium'  # Placeholder
        
        except Exception as e:
            logger.error(f"Failed to enrich code context: {e}")
            context['language_ecosystem'] = 'unknown'
            context['dependency_depth'] = 'not_applicable'
            context['code_ownership'] = 'unknown'
            context['repo_velocity'] = 'unknown'
        
        return context
    
    def _enrich_attack_surface_context(
        self,
        finding_data: Dict[str, Any],
        asset_urn: str,
        tenant_id: UUID
    ) -> Dict[str, Any]:
        """
        Enrich with attack surface exposure
        
        Returns:
            Dict with endpoint_exposure, auth_required, data_sensitivity
        """
        context = {}
        
        try:
            location = finding_data.get('location', {})
            endpoint = location.get('endpoint', '')
            
            # Endpoint exposure (for API findings)
            if endpoint:
                if '/admin' in endpoint or '/internal' in endpoint:
                    context['endpoint_exposure'] = 'admin'
                elif '/api/v' in endpoint or '/graphql' in endpoint:
                    context['endpoint_exposure'] = 'public_api'
                else:
                    context['endpoint_exposure'] = 'internal'
                
                # Authentication requirement (from metadata)
                # TODO: Query API spec or security annotations
                context['authentication_required'] = 'required'  # Placeholder
            else:
                context['endpoint_exposure'] = 'not_applicable'
                context['authentication_required'] = 'not_applicable'
            
            # Data sensitivity (from asset metadata + finding location)
            asset_data = self.magellan.get_asset_context(
                asset_urn=asset_urn,
                tenant_id=tenant_id
            )
            
            if asset_data:
                metadata = asset_data.get('metadata', {})
                sensitivity = []
                
                if metadata.get('handles_pii', False):
                    sensitivity.append('PII')
                if metadata.get('handles_pci', False):
                    sensitivity.append('PCI')
                if metadata.get('handles_phi', False):
                    sensitivity.append('PHI')
                if metadata.get('handles_secrets', False):
                    sensitivity.append('SECRETS')
                
                context['data_sensitivity'] = sensitivity
                context['external_integrations_count'] = metadata.get('integrations_count', 0)
            else:
                context['data_sensitivity'] = []
                context['external_integrations_count'] = 0
        
        except Exception as e:
            logger.error(f"Failed to enrich attack surface context: {e}")
            context['endpoint_exposure'] = 'unknown'
            context['authentication_required'] = 'unknown'
            context['data_sensitivity'] = []
            context['external_integrations_count'] = 0
        
        return context
    
    def _enrich_compliance_context(
        self,
        asset_urn: str,
        tenant_id: UUID
    ) -> Dict[str, Any]:
        """
        Enrich with compliance & control coverage
        
        Returns:
            Dict with compliance_frameworks, control_coverage_score
        """
        context = {}
        
        try:
            asset_data = self.magellan.get_asset_context(
                asset_urn=asset_urn,
                tenant_id=tenant_id
            )
            
            if asset_data:
                context['compliance_frameworks'] = asset_data.get('compliance_frameworks', [])
                context['control_coverage_score'] = asset_data.get('control_coverage_score', 0.0)
            else:
                context['compliance_frameworks'] = []
                context['control_coverage_score'] = 0.0

            # Pull detailed compliance context for the current finding if identifiers available
            identifiers: List[str] = []
            asset_identifiers = asset_data.get('asset_identifiers', []) if asset_data else []
            identifiers.extend([str(item) for item in asset_identifiers])

            # Capture dedup/finding identifiers from context if available
            finding_keys = [
                context.get('dedup_key'),
                context.get('finding_id'),
                context.get('external_id'),
            ]
            identifiers.extend([str(key) for key in finding_keys if key])

            # Remove duplicates and empty values
            identifiers = sorted({identifier for identifier in identifiers if identifier})

            if identifiers:
                compliance_details = self.magellan.get_compliance_context(
                    tenant_id=str(tenant_id),
                    finding_identifiers=identifiers
                )
                context['violated_controls'] = compliance_details.get('controls', [])
                context['compliance_frameworks'] = compliance_details.get('frameworks', context.get('compliance_frameworks', []))
                context['compliance_risk_score'] = compliance_details.get('risk_score', 0.0)
            else:
                context.setdefault('violated_controls', [])
                context.setdefault('compliance_risk_score', 0.0)
        
        except Exception as e:
            logger.error(f"Failed to enrich compliance context: {e}")
            context['compliance_frameworks'] = []
            context['control_coverage_score'] = 0.0
            context['violated_controls'] = []
            context['compliance_risk_score'] = 0.0
        
        return context
        
        except Exception as e:
            logger.error(f"Failed to enrich compliance context: {e}")
            context['compliance_frameworks'] = []
            context['control_coverage_score'] = 0.0
        
        return context
    
    def _calculate_contextual_risk_adjustment(
        self,
        context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Calculate risk score adjustment based on context
        
        Formula:
        ========
        adjustment = env_factor + criticality_factor + exposure_factor + recurrence_factor
        
        Factors:
        --------
        env_factor:
          - prod: +1
          - staging: +0.5
          - dev: -1
        
        criticality_factor:
          - 5 (critical): +1
          - 4 (high): +0.5
          - 3 (medium): 0
          - 2 (low): -0.5
          - 1 (info): -1
        
        exposure_factor:
          - internet-facing + public_api: +1
          - internet-facing: +0.5
          - dmz: +0.25
          - internal: 0
        
        recurrence_factor:
          - fixed 3+ times: +1
          - fixed 1-2 times: +0.5
          - never fixed: 0
        
        data_sensitivity_factor:
          - PCI/PHI: +0.5
          - PII: +0.25
          - Secrets: +0.5
        
        Returns:
            Dict with contextual_risk_adjustment and adjustment_reasons
        """
        adjustment = 0.0
        reasons = []
        
        # Environment factor
        env = context.get('env', 'unknown')
        if env == 'prod':
            adjustment += 1.0
            reasons.append('prod environment (+1.0)')
        elif env == 'staging':
            adjustment += 0.5
            reasons.append('staging environment (+0.5)')
        elif env == 'dev':
            adjustment -= 1.0
            reasons.append('dev environment (-1.0)')
        
        # Criticality factor
        criticality = context.get('criticality', 3)
        if criticality == 5:
            adjustment += 1.0
            reasons.append('critical asset (+1.0)')
        elif criticality == 4:
            adjustment += 0.5
            reasons.append('high-criticality asset (+0.5)')
        elif criticality == 2:
            adjustment -= 0.5
            reasons.append('low-criticality asset (-0.5)')
        elif criticality == 1:
            adjustment -= 1.0
            reasons.append('info-only asset (-1.0)')
        
        # Exposure factor
        network_exposure = context.get('network_exposure', 'internal')
        endpoint_exposure = context.get('endpoint_exposure', 'not_applicable')
        
        if network_exposure == 'internet-facing' and endpoint_exposure == 'public_api':
            adjustment += 1.0
            reasons.append('internet-facing public API (+1.0)')
        elif network_exposure == 'internet-facing':
            adjustment += 0.5
            reasons.append('internet-facing (+0.5)')
        elif network_exposure == 'dmz':
            adjustment += 0.25
            reasons.append('DMZ deployment (+0.25)')
        
        # Recurrence factor
        recurrence_count = context.get('recurrence_count', 0)
        if recurrence_count >= 3:
            adjustment += 1.0
            reasons.append(f'recurrent issue (fixed {recurrence_count}x) (+1.0)')
        elif recurrence_count >= 1:
            adjustment += 0.5
            reasons.append(f'recurrent issue (fixed {recurrence_count}x) (+0.5)')
        
        # Data sensitivity factor
        data_sensitivity = context.get('data_sensitivity', [])
        if 'PCI' in data_sensitivity or 'PHI' in data_sensitivity:
            adjustment += 0.5
            reasons.append('regulated data (PCI/PHI) (+0.5)')
        elif 'PII' in data_sensitivity:
            adjustment += 0.25
            reasons.append('PII data (+0.25)')
        if 'SECRETS' in data_sensitivity:
            adjustment += 0.5
            reasons.append('secrets exposure (+0.5)')
        
        # Revenue impact factor
        revenue_impact = context.get('revenue_impact', 'internal')
        if revenue_impact == 'critical-path':
            adjustment += 0.5
            reasons.append('critical-path service (+0.5)')
        
        # Cap adjustment at ±2
        adjustment = max(-2.0, min(2.0, adjustment))
        
        return {
            'contextual_risk_adjustment': round(adjustment, 2),
            'adjustment_reasons': reasons
        }


def get_context_enricher() -> ContextEnricher:
    """Get singleton context enricher instance"""
    if not hasattr(get_context_enricher, '_instance'):
        get_context_enricher._instance = ContextEnricher()
    return get_context_enricher._instance
