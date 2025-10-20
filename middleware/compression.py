# Project PIONEER - Compression Middleware
# Reference: docs/IMPLEMENTATION_GUIDE.md Section 15, Area 3 (lines 1815-1919)

import gzip
import io
import uuid
from django.http import JsonResponse
from django.conf import settings


class CompressionMiddleware:
    """
    Compression middleware with zip bomb protection
    
    Rules:
    1. Payloads > 1 MB MUST use Content-Encoding: gzip (return 415 if not)
    2. Decompress gzip payloads before Django processing
    3. Protect against zip bombs (max 50 MB uncompressed)
    4. Compress responses if Accept-Encoding: gzip and size > 1 MB
    
    Reference: IMPLEMENTATION_GUIDE.md Section 15, Area 3
    """
    
    COMPRESSION_THRESHOLD = getattr(settings, 'COMPRESSION_THRESHOLD', 1 * 1024 * 1024)  # 1 MB
    MAX_UNCOMPRESSED = getattr(settings, 'MAX_UNCOMPRESSED', 50 * 1024 * 1024)  # 50 MB
    
    def __init__(self, get_response):
        self.get_response = get_response
    
    def __call__(self, request):
        # Extract headers
        content_length = int(request.headers.get('Content-Length', 0))
        content_encoding = request.headers.get('Content-Encoding', '').lower()
        
        # RULE 1: Payloads > 1 MB MUST use gzip
        if content_length > self.COMPRESSION_THRESHOLD and content_encoding != 'gzip':
            return JsonResponse({
                'error': {
                    'code': 'COMPRESSION_REQUIRED',
                    'message': f'Payloads > 1 MB must use Content-Encoding: gzip',
                    'details': [{
                        'path': 'headers.Content-Encoding',
                        'reason': f'Payload size: {content_length / 1024 / 1024:.2f} MB (threshold: 1 MB)'
                    }]
                },
                'request_id': str(uuid.uuid4())
            }, status=415)  # 415 Unsupported Media Type
        
        # RULE 2: If gzip header present, decompress
        if content_encoding == 'gzip':
            try:
                # Decompress body
                decompressed = gzip.decompress(request.body)
                
                # RULE 3: Check uncompressed size (zip bomb protection)
                if len(decompressed) > self.MAX_UNCOMPRESSED:
                    return JsonResponse({
                        'error': {
                            'code': 'PAYLOAD_TOO_LARGE',
                            'message': f'Uncompressed payload exceeds 50 MB',
                            'details': [{
                                'path': 'body',
                                'reason': f'Uncompressed: {len(decompressed) / 1024 / 1024:.2f} MB (max: 50 MB)'
                            }]
                        },
                        'request_id': str(uuid.uuid4())
                    }, status=413)  # 413 Payload Too Large
                
                # Replace request body with decompressed content
                request._body = decompressed
                request._stream = io.BytesIO(decompressed)
            
            except gzip.BadGzipFile:
                return JsonResponse({
                    'error': {
                        'code': 'INVALID_COMPRESSION',
                        'message': 'Invalid gzip compression',
                        'details': [{'path': 'body', 'reason': 'Bad gzip file'}]
                    },
                    'request_id': str(uuid.uuid4())
                }, status=415)  # 415 Unsupported Media Type
            
            except Exception as e:
                return JsonResponse({
                    'error': {
                        'code': 'DECOMPRESSION_ERROR',
                        'message': f'Failed to decompress payload: {str(e)}',
                        'details': [{'path': 'body', 'reason': str(e)}]
                    },
                    'request_id': str(uuid.uuid4())
                }, status=400)  # 400 Bad Request
        
        # Process request
        response = self.get_response(request)
        
        # RULE 4: Compress response if client accepts and size > threshold
        accept_encoding = request.headers.get('Accept-Encoding', '').lower()
        
        if (
            'gzip' in accept_encoding and
            hasattr(response, 'content') and
            len(response.content) > self.COMPRESSION_THRESHOLD
        ):
            try:
                # Compress response
                compressed_content = gzip.compress(response.content)
                response.content = compressed_content
                response['Content-Encoding'] = 'gzip'
                response['Vary'] = 'Accept-Encoding'
                response['Content-Length'] = str(len(compressed_content))
            
            except Exception as e:
                # If compression fails, return uncompressed
                # (Better to succeed without compression than fail)
                import logging
                logger = logging.getLogger(__name__)
                logger.warning(f"Failed to compress response: {e}")
        
        return response
