"""Lossless compatibility for one explicitly declared JSON response envelope."""
import copy

from .evaluation import digest

POLICY = 'single-response-wrapper-v1'


def normalize_response(payload, expected_keys):
    """Unwrap exactly one object, never parse strings or manufacture missing fields."""
    keys = frozenset(expected_keys)
    if (not isinstance(payload, dict) or set(payload) != {'response'}
            or not isinstance(payload['response'], dict) or set(payload['response']) != keys):
        return payload, None
    normalized = copy.deepcopy(payload['response'])
    return normalized, {'policy': POLICY, 'wrapper_key': 'response', 'expected_keys': sorted(keys),
                        'original_digest': digest(payload), 'normalized_digest': digest(normalized)}


def validate_normalization(original, normalized, record, expected_keys):
    replayed, proof = normalize_response(original, expected_keys)
    if proof is None or proof != record or replayed != normalized:
        raise ValueError('响应包装规范化记录或业务内容与原始回复不一致')
    return normalized
