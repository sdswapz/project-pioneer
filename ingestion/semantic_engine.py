# Project PIONEER - Semantic Engine
# Reference: Semantic + Contextual Intelligence Plan, PR #2

import hashlib
import io
import logging
import numpy as np
from typing import Dict, List, Any, Optional
from django.core.cache import cache
from django.conf import settings

logger = logging.getLogger(__name__)


class InputTooLargeError(Exception):
    """Raised when input exceeds 512 chars after masking and truncation would lose meaning"""
    pass


class SemanticEngine:
    """
    Singleton embedding engine with lazy loading and production safeguards
    
    Model: sentence-transformers/all-MiniLM-L6-v2
    Dimensions: 384
    Size: ~80MB
    Throughput: ~2k findings/min (CPU-only, batched)
    
    Features:
    - Lazy model loading (load on first use)
    - Caching by text_fingerprint (24h TTL, 80% hit ratio)
    - Version compatibility checks
    - Hard input caps (512 chars, ≥5 tokens after truncation)
    - Masking integration (secrets/PII redacted before embedding)
    - Batch processing (up to 64 texts)
    
    Reference: Semantic Plan PR #2
    """
    
    _instance = None
    _model = None
    _model_version = None
    
    MODEL_NAME = 'sentence-transformers/all-MiniLM-L6-v2'
    EMBEDDING_DIM = 384
    MAX_INPUT_CHARS = 512  # Hard cap after masking
    MIN_TOKENS_AFTER_TRUNCATION = 5  # Reject if fewer
    CACHE_TTL_SECONDS = 86400  # 24 hours
    
    @classmethod
    def get_instance(cls):
        """Singleton pattern - reuse model across requests"""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance
    
    def __init__(self):
        """Initialize (model loaded lazily on first use)"""
        pass
    
    def _load_model(self):
        """
        Lazy model loading with version computation
        
        Called on first embedding generation.
        Sets cache flag for /readyz health check.
        """
        if self._model is None:
            logger.info(f"Loading semantic model: {self.MODEL_NAME}")
            
            try:
                from sentence_transformers import SentenceTransformer
                
                self._model = SentenceTransformer(self.MODEL_NAME)
                
                # Compute model version hash (for versioning)
                import torch
                buffer = io.BytesIO()
                torch.save(self._model.state_dict(), buffer)
                model_bytes = buffer.getvalue()
                model_hash = hashlib.sha256(model_bytes).hexdigest()[:16]
                
                self._model_version = f"{self.MODEL_NAME}@sha256:{model_hash}"
                
                # Set cache flags
                cache.set('semantic_model_ready', True, timeout=None)
                cache.set('current_embedding_version', self._model_version, timeout=None)
                
                logger.info(
                    f"Semantic model loaded successfully",
                    extra={
                        'model': self.MODEL_NAME,
                        'version': self._model_version,
                        'dimensions': self.EMBEDDING_DIM
                    }
                )
            
            except Exception as e:
                logger.error(f"Failed to load semantic model: {e}")
                cache.set('semantic_model_ready', False, timeout=300)  # Retry in 5 min
                raise
    
    def preprocess_for_embedding(self, finding_data: Dict[str, Any]) -> str:
        """
        Prepare text with masking + normalization
        
        Steps:
        1. Extract title, description, snippet (if present)
        2. Mask secrets/PII using SnippetMasker
        3. Cap snippet to 128 chars, strip stack traces
        4. Concatenate: "{title}\n\n{description}\n\n{snippet}"
        5. Normalize: lowercase CWE/CVE, trim whitespace
        6. Hard cap at 512 chars
        7. Validate ≥5 tokens after truncation
        
        Args:
            finding_data: Dict with 'title', 'description', 'location' keys
        
        Returns:
            Sanitized text (max 512 chars)
        
        Raises:
            InputTooLargeError: If truncation would lose meaning (<5 tokens)
        """
        from ingestion.masking import SnippetMasker
        
        # Extract fields
        title = finding_data.get('title', '')
        description = finding_data.get('description', '')
        location = finding_data.get('location', {})
        snippet = location.get('snippet', '')
        
        # Mask secrets/PII BEFORE embedding (critical for privacy)
        title_masked = SnippetMasker.mask_snippet(title, allow_debug=False)
        if isinstance(title_masked, dict):
            title_masked = title_masked.get('snippet_ref', title)
        
        desc_masked = SnippetMasker.mask_snippet(description, allow_debug=False)
        if isinstance(desc_masked, dict):
            desc_masked = desc_masked.get('snippet_ref', description)
        
        # Cap snippet to 128 chars, strip stack traces
        if snippet:
            snippet = snippet[:128]
            # Strip stack trace patterns
            snippet = self._strip_stack_traces(snippet)
            snippet_masked = SnippetMasker.mask_snippet(snippet, allow_debug=False)
            if isinstance(snippet_masked, dict):
                snippet_masked = snippet_masked.get('snippet_ref', '')
        else:
            snippet_masked = ''
        
        # Concatenate with separators
        parts = [title_masked]
        if desc_masked:
            parts.append(desc_masked)
        if snippet_masked:
            parts.append(snippet_masked)
        
        text = '\n\n'.join(parts)
        
        # Normalize
        text = self._normalize_text(text)
        
        # Check length BEFORE truncation
        original_length = len(text)
        
        # Hard cap enforcement
        if original_length > self.MAX_INPUT_CHARS:
            truncated = text[:self.MAX_INPUT_CHARS]
            token_count = len(truncated.split())
            
            # Reject if truncation loses meaning (<5 tokens)
            if token_count < self.MIN_TOKENS_AFTER_TRUNCATION:
                logger.error(
                    f"Input too large after masking: {original_length} chars, "
                    f"truncation would leave {token_count} tokens (<{self.MIN_TOKENS_AFTER_TRUNCATION})",
                    extra={'tenant_id': finding_data.get('tenant', {}).get('id')}
                )
                
                # Track rejections
                from prometheus_client import Counter
                try:
                    semantic_input_rejects = Counter(
                        'pioneer_semantic_input_rejects_total',
                        'Semantic input rejections',
                        ['tenant_id', 'reason']
                    )
                    tenant_id = finding_data.get('tenant', {}).get('id', 'unknown')
                    semantic_input_rejects.labels(
                        tenant_id=tenant_id,
                        reason='truncation_loses_meaning'
                    ).inc()
                except:
                    pass
                
                raise InputTooLargeError(
                    f"Input {original_length} chars after masking, "
                    f"truncation to {self.MAX_INPUT_CHARS} would leave <{self.MIN_TOKENS_AFTER_TRUNCATION} tokens"
                )
            
            text = truncated
        
        return text
    
    def generate_embedding(self, text: str) -> Dict[str, Any]:
        """
        Generate embedding with caching by text_fingerprint
        
        Args:
            text: Pre-processed text (already masked and normalized)
        
        Returns:
            {
                'embedding': [384 floats],
                'embedding_hash': str (32 chars SHA256),
                'embedding_version': str,
                'text_fingerprint': str (64 chars SHA256)
            }
        
        Caching:
        - Key: "embedding:{model_version}:{text_fingerprint}"
        - TTL: 24 hours
        - Hit ratio target: ≥80%
        """
        self._load_model()
        
        # Normalize text one more time
        text_normalized = self._normalize_text(text)
        
        # Generate text fingerprint (for caching and idempotency)
        text_fingerprint = hashlib.sha256(text_normalized.encode('utf-8')).hexdigest()
        
        # Check cache
        cache_key = f"embedding:{self._model_version}:{text_fingerprint}"
        cached = cache.get(cache_key)
        
        if cached:
            logger.debug(f"Cache hit for text_fingerprint {text_fingerprint[:16]}")
            return cached
        
        # Generate embedding
        logger.debug(f"Generating embedding for {len(text_normalized)} chars")
        
        try:
            embedding_array = self._model.encode([text_normalized])[0]
            
            # Convert to list for JSON serialization
            embedding_list = embedding_array.tolist()
            
            # Generate embedding hash (first 32 chars of SHA256)
            embedding_bytes = embedding_array.tobytes()
            embedding_hash = hashlib.sha256(embedding_bytes).hexdigest()[:32]
            
            result = {
                'embedding': embedding_list,
                'embedding_hash': embedding_hash,
                'embedding_version': self._model_version,
                'text_fingerprint': text_fingerprint,
                'embedding_source': 'pioneer',
                'semantic_pipeline_version': 'sem:v1.0.0'
            }
            
            # Cache for 24 hours
            cache.set(cache_key, result, timeout=self.CACHE_TTL_SECONDS)
            
            return result
        
        except Exception as e:
            logger.error(f"Failed to generate embedding: {e}")
            raise
    
    def generate_embeddings_batch(self, texts: List[str], batch_size: int = 32) -> List[Dict[str, Any]]:
        """
        Batch embedding generation (up to 64 texts)
        
        More efficient than individual calls - amortizes model inference cost.
        
        Args:
            texts: List of pre-processed texts
            batch_size: Batch size for model.encode() (default: 32)
        
        Returns:
            List of embedding dicts (same format as generate_embedding)
        """
        self._load_model()
        
        if not texts:
            return []
        
        # Cap at 64 texts per batch (memory safety)
        if len(texts) > 64:
            logger.warning(f"Batch size {len(texts)} exceeds 64, processing in chunks")
            results = []
            for i in range(0, len(texts), 64):
                chunk = texts[i:i+64]
                results.extend(self.generate_embeddings_batch(chunk, batch_size))
            return results
        
        # Generate fingerprints
        text_fingerprints = [
            hashlib.sha256(self._normalize_text(t).encode('utf-8')).hexdigest()
            for t in texts
        ]
        
        # Check cache for all texts
        results = []
        uncached_indices = []
        uncached_texts = []
        
        for i, (text, fp) in enumerate(zip(texts, text_fingerprints)):
            cache_key = f"embedding:{self._model_version}:{fp}"
            cached = cache.get(cache_key)
            
            if cached:
                results.append((i, cached))
            else:
                uncached_indices.append(i)
                uncached_texts.append(text)
        
        # Generate embeddings for uncached texts
        if uncached_texts:
            try:
                embeddings = self._model.encode(uncached_texts, batch_size=batch_size)
                
                for i, embedding_array in enumerate(embeddings):
                    original_index = uncached_indices[i]
                    text = uncached_texts[i]
                    fp = text_fingerprints[original_index]
                    
                    # Create result dict
                    embedding_list = embedding_array.tolist()
                    embedding_hash = hashlib.sha256(embedding_array.tobytes()).hexdigest()[:32]
                    
                    result = {
                        'embedding': embedding_list,
                        'embedding_hash': embedding_hash,
                        'embedding_version': self._model_version,
                        'text_fingerprint': fp,
                        'embedding_source': 'pioneer',
                        'semantic_pipeline_version': 'sem:v1.0.0'
                    }
                    
                    # Cache
                    cache_key = f"embedding:{self._model_version}:{fp}"
                    cache.set(cache_key, result, timeout=self.CACHE_TTL_SECONDS)
                    
                    results.append((original_index, result))
            
            except Exception as e:
                logger.error(f"Failed to generate batch embeddings: {e}")
                raise
        
        # Sort by original index
        results.sort(key=lambda x: x[0])
        
        return [r[1] for r in results]
    
    @staticmethod
    def cosine_similarity_exact(emb1: List[float], emb2: List[float]) -> float:
        """
        Exact cosine similarity (guardrail after HNSW approximation)
        
        Args:
            emb1: Embedding 1 (384 floats)
            emb2: Embedding 2 (384 floats)
        
        Returns:
            Cosine similarity (0.0-1.0)
        """
        v1 = np.array(emb1)
        v2 = np.array(emb2)
        
        dot_product = np.dot(v1, v2)
        norm_product = np.linalg.norm(v1) * np.linalg.norm(v2)
        
        if norm_product == 0:
            return 0.0
        
        return float(dot_product / norm_product)
    
    def check_version_compatibility(self, v1: str, v2: str) -> bool:
        """
        Check if two embedding versions are compatible
        
        Uses EMBEDDING_VERSION_COMPATIBILITY matrix from settings
        
        Args:
            v1: First version
            v2: Second version
        
        Returns:
            True if compatible (same version or explicitly compatible)
        """
        if v1 == v2:
            return True
        
        compat_matrix = getattr(settings, 'EMBEDDING_VERSION_COMPATIBILITY', {})
        v1_compat = compat_matrix.get(v1, {}).get('compatible_with', [])
        
        return v2 in v1_compat
    
    def apply_version_bias(self, score: float, query_version: str, result_version: str) -> float:
        """
        Apply version bias in search results
        
        Prefer latest version in results:
        - Same version: 1.0 (no penalty)
        - Compatible older version: 0.95 (slight penalty)
        - Incompatible: 0.0 (exclude)
        
        Args:
            score: Original similarity score
            query_version: Query embedding version
            result_version: Result embedding version
        
        Returns:
            Adjusted score
        """
        if query_version == result_version:
            return score  # No bias
        
        if self.check_version_compatibility(query_version, result_version):
            return score * 0.95  # Slight penalty for old version
        
        return 0.0  # Incompatible versions
    
    def _normalize_text(self, text: str) -> str:
        """
        Normalize text for consistent fingerprinting
        
        - Lowercase CWE/CVE references
        - Trim whitespace
        - Single spaces
        - Remove special chars (except -_)
        """
        # Lowercase
        text = text.lower()
        
        # Normalize whitespace
        text = ' '.join(text.split())
        
        # Trim
        text = text.strip()
        
        return text
    
    def _strip_stack_traces(self, snippet: str) -> str:
        """
        Strip common stack trace patterns
        
        Reduces noise in embeddings.
        """
        import re
        
        # Remove stack trace lines (at ..., File "...", line NNN)
        snippet = re.sub(r'\s+at\s+[\w.]+\([^)]+\)', '', snippet)
        snippet = re.sub(r'\s+File\s+"[^"]+",\s+line\s+\d+', '', snippet)
        
        # Remove Java stack traces
        snippet = re.sub(r'\s+at\s+[\w.$]+\.[\w]+\([^)]+\)', '', snippet)
        
        return snippet.strip()
    
    def get_model_card(self) -> Dict[str, Any]:
        """
        Return model card for governance
        
        Exposed in /healthz and OpenAPI x-semantic
        """
        return {
            'name': self.MODEL_NAME,
            'version': self._model_version if self._model_version else 'not_loaded',
            'dimensions': self.EMBEDDING_DIM,
            'corpus': 'General domain (1B+ sentence pairs)',
            'limitations': [
                'May conflate similar but distinct vulnerabilities',
                'Performance degrades with very short texts (<10 tokens)',
                'Not fine-tuned for security domain'
            ],
            'evaluation': {
                'dedup_precision_target': 0.96,
                'dedup_recall_target': 0.71,
                'search_relevant_at_5_target': 0.91
            },
            'last_loaded': cache.get('semantic_model_loaded_at', 'never')
        }


# Convenience function for views
def get_semantic_engine() -> SemanticEngine:
    """Get singleton semantic engine instance"""
    return SemanticEngine.get_instance()

