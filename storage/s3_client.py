# Project PIONEER - S3 Evidence Storage
# Reference: docs/IMPLEMENTATION_GUIDE.md Section 16, Enhancement 5 (lines 2861-2991)

import boto3
import logging
from typing import Optional
from uuid import UUID
from django.conf import settings

logger = logging.getLogger(__name__)


class EvidenceStorage:
    """
    S3-based evidence storage with KMS encryption
    
    Features:
    - Server-side encryption with KMS CMK
    - Multi-region support (optional)
    - Snippet masking integration
    - Evidence URI + SHA256 storage
    
    Storage Layout:
        s3://pioneer/<tenant>/<year>/<month>/<day>/<batch_id>/<artifact|record>/<uuid>.json.gz
    
    Example:
        storage = EvidenceStorage()
        
        # Store snippet
        uri = storage.store_snippet(
            snippet="const password = 'secret123';",
            snippet_ref="snippet://abc123...",
            tenant_id=tenant_id
        )
        
        # Retrieve snippet
        snippet = storage.retrieve_snippet(
            snippet_ref="snippet://abc123...",
            tenant_id=tenant_id
        )
    """
    
    def __init__(self):
        self.bucket = self._parse_bucket_name(settings.EVIDENCE_BUCKET)
        self.kms_key = getattr(settings, 'SNIPPET_KMS_KEY', None)
        self.region = getattr(settings, 'AWS_DEFAULT_REGION', 'us-east-1')
        
        # Initialize S3 client
        self.s3_client = boto3.client('s3', region_name=self.region)
    
    def store_snippet(
        self,
        snippet: str,
        snippet_ref: str,
        tenant_id: UUID
    ) -> str:
        """
        Store code snippet in S3 with KMS encryption
        
        Args:
            snippet: Code snippet text (already masked by ingestion.masking)
            snippet_ref: Snippet reference (e.g., "snippet://abc123...")
            tenant_id: Tenant UUID
        
        Returns:
            S3 URI (e.g., "s3://bucket/tenant/snippets/ref.txt.enc")
        
        Raises:
            botocore.exceptions.ClientError: On S3 errors
        """
        from datetime import datetime
        
        # Generate S3 key
        now = datetime.utcnow()
        key = (
            f"{tenant_id}/snippets/"
            f"{now.year}/{now.month:02d}/{now.day:02d}/"
            f"{snippet_ref.replace('snippet://', '')}.txt.enc"
        )
        
        try:
            # Upload to S3 with KMS encryption
            put_args = {
                'Bucket': self.bucket,
                'Key': key,
                'Body': snippet.encode('utf-8'),
                'ContentType': 'text/plain',
                'Metadata': {
                    'tenant-id': str(tenant_id),
                    'snippet-ref': snippet_ref,
                }
            }
            
            # Add KMS encryption if key is configured
            if self.kms_key:
                put_args['ServerSideEncryption'] = 'aws:kms'
                put_args['SSEKMSKeyId'] = self.kms_key
            
            self.s3_client.put_object(**put_args)
            
            uri = f"s3://{self.bucket}/{key}"
            
            logger.info(
                f"Stored snippet to S3",
                extra={
                    'tenant_id': str(tenant_id),
                    'snippet_ref': snippet_ref,
                    'uri': uri,
                    'size': len(snippet)
                }
            )
            
            return uri
        
        except Exception as e:
            logger.error(
                f"Failed to store snippet: {e}",
                extra={'tenant_id': str(tenant_id), 'snippet_ref': snippet_ref}
            )
            raise
    
    def retrieve_snippet(
        self,
        snippet_ref: str,
        tenant_id: UUID,
        preferred_region: Optional[str] = None
    ) -> str:
        """
        Retrieve snippet from S3
        
        Args:
            snippet_ref: Snippet reference (e.g., "snippet://abc123...")
            tenant_id: Tenant UUID
            preferred_region: Optional preferred region for multi-region setups
        
        Returns:
            Snippet text (still masked)
        
        Raises:
            botocore.exceptions.ClientError: On S3 errors (404, 403, etc.)
        """
        # TODO: Implement multi-region fallback in P1
        # For now, retrieve from primary region only
        
        try:
            # Find snippet key (search by prefix)
            prefix = f"{tenant_id}/snippets/"
            snippet_id = snippet_ref.replace('snippet://', '')
            
            # List objects to find the exact key
            response = self.s3_client.list_objects_v2(
                Bucket=self.bucket,
                Prefix=prefix,
                MaxKeys=100
            )
            
            # Find matching key
            key = None
            if 'Contents' in response:
                for obj in response['Contents']:
                    if snippet_id in obj['Key']:
                        key = obj['Key']
                        break
            
            if not key:
                raise FileNotFoundError(f"Snippet not found: {snippet_ref}")
            
            # Retrieve object
            obj = self.s3_client.get_object(
                Bucket=self.bucket,
                Key=key
            )
            
            snippet = obj['Body'].read().decode('utf-8')
            
            logger.info(
                f"Retrieved snippet from S3",
                extra={
                    'tenant_id': str(tenant_id),
                    'snippet_ref': snippet_ref,
                    'size': len(snippet)
                }
            )
            
            return snippet
        
        except Exception as e:
            logger.error(
                f"Failed to retrieve snippet: {e}",
                extra={'tenant_id': str(tenant_id), 'snippet_ref': snippet_ref}
            )
            raise
    
    def store_artifact(
        self,
        artifact_data: bytes,
        artifact_type: str,
        tenant_id: UUID,
        batch_id: UUID
    ) -> Dict[str, str]:
        """
        Store artifact (SARIF, SBOM, etc.) in S3
        
        Args:
            artifact_data: Artifact bytes (gzip compressed)
            artifact_type: Type (e.g., "sarif", "cyclonedx")
            tenant_id: Tenant UUID
            batch_id: Batch UUID
        
        Returns:
            Dict with 'uri' and 'sha256'
        """
        import hashlib
        from datetime import datetime
        
        # Calculate SHA256
        sha256 = hashlib.sha256(artifact_data).hexdigest()
        
        # Generate S3 key
        now = datetime.utcnow()
        key = (
            f"{tenant_id}/artifacts/"
            f"{now.year}/{now.month:02d}/{now.day:02d}/"
            f"{batch_id}/{artifact_type}_{sha256[:16]}.json.gz"
        )
        
        try:
            # Upload to S3
            put_args = {
                'Bucket': self.bucket,
                'Key': key,
                'Body': artifact_data,
                'ContentType': f'application/{artifact_type}+json',
                'ContentEncoding': 'gzip',
                'Metadata': {
                    'tenant-id': str(tenant_id),
                    'batch-id': str(batch_id),
                    'artifact-type': artifact_type,
                    'sha256': sha256
                }
            }
            
            if self.kms_key:
                put_args['ServerSideEncryption'] = 'aws:kms'
                put_args['SSEKMSKeyId'] = self.kms_key
            
            self.s3_client.put_object(**put_args)
            
            uri = f"s3://{self.bucket}/{key}"
            
            logger.info(
                f"Stored artifact to S3",
                extra={
                    'tenant_id': str(tenant_id),
                    'artifact_type': artifact_type,
                    'uri': uri,
                    'size': len(artifact_data),
                    'sha256': sha256
                }
            )
            
            return {
                'uri': uri,
                'sha256': sha256
            }
        
        except Exception as e:
            logger.error(
                f"Failed to store artifact: {e}",
                extra={'tenant_id': str(tenant_id), 'artifact_type': artifact_type}
            )
            raise
    
    @staticmethod
    def _parse_bucket_name(bucket_uri: str) -> str:
        """
        Parse bucket name from S3 URI
        
        Args:
            bucket_uri: URI like "s3://bucket-name" or just "bucket-name"
        
        Returns:
            Bucket name
        """
        if bucket_uri.startswith('s3://'):
            return bucket_uri[5:].split('/')[0]
        return bucket_uri


class MultiRegionEvidenceStorage(EvidenceStorage):
    """
    Multi-region evidence storage with replication (P1 Enhancement)
    
    Primary Region: us-east-1
    Replica Regions: us-west-2, eu-west-1
    
    Strategy:
    - Write to primary region
    - S3 Cross-Region Replication (CRR) to replicas
    - KMS CMK per region (replica keys)
    - Read from nearest region (latency-based)
    """
    
    REGIONS = {
        'primary': {
            'region': 'us-east-1',
            'bucket': 'pioneer-evidence-us-east-1',
            'kms_key': 'arn:aws:kms:us-east-1:...:key/...'
        },
        'replicas': [
            {
                'region': 'us-west-2',
                'bucket': 'pioneer-evidence-us-west-2',
                'kms_key': 'arn:aws:kms:us-west-2:...:key/...'
            },
            {
                'region': 'eu-west-1',
                'bucket': 'pioneer-evidence-eu-west-1',
                'kms_key': 'arn:aws:kms:eu-west-1:...:key/...'
            }
        ]
    }
    
    def __init__(self, preferred_region: Optional[str] = None):
        """
        Initialize multi-region storage
        
        Args:
            preferred_region: Preferred region for reads (default: primary)
        """
        super().__init__()
        self.preferred_region = preferred_region or self.REGIONS['primary']['region']
    
    def retrieve_snippet(
        self,
        snippet_ref: str,
        tenant_id: UUID,
        preferred_region: Optional[str] = None
    ) -> str:
        """
        Retrieve from nearest available region
        
        Tries preferred region first, falls back to primary.
        """
        region = preferred_region or self.preferred_region
        
        # Try preferred region first
        if region != self.REGIONS['primary']['region']:
            try:
                return self._retrieve_from_region(snippet_ref, tenant_id, region)
            except Exception as e:
                logger.warning(
                    f"Failed to retrieve from {region}, falling back to primary: {e}"
                )
        
        # Fallback to primary
        return super().retrieve_snippet(snippet_ref, tenant_id)
    
    def _retrieve_from_region(
        self,
        snippet_ref: str,
        tenant_id: UUID,
        region: str
    ) -> str:
        """Retrieve snippet from specific region"""
        # Find region config
        region_config = None
        if self.REGIONS['primary']['region'] == region:
            region_config = self.REGIONS['primary']
        else:
            for replica in self.REGIONS['replicas']:
                if replica['region'] == region:
                    region_config = replica
                    break
        
        if not region_config:
            raise ValueError(f"Unknown region: {region}")
        
        # Create region-specific client
        s3_client = boto3.client('s3', region_name=region)
        
        # Retrieve from region-specific bucket
        # (Implementation similar to parent class retrieve_snippet)
        # TODO: Complete implementation for multi-region
        
        return super().retrieve_snippet(snippet_ref, tenant_id)

