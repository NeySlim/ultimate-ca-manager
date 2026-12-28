"""
Key Matcher - Match private keys to certificates and CSRs

Each object carries the public key the parser read (``ParsedObject.spki``): keys are matched by
looking that up, no private key is loaded again.
"""

from collections import defaultdict, deque
from typing import Any, Dict, List

from .parser import ParsedObject, ObjectType


class KeyMatcher:
    """
    Matches private keys to their corresponding certificates or CSRs.
    """

    def match_all(self, objects: List[ParsedObject]) -> Dict[str, Any]:
        """
        Match all keys to certificates and CSRs, in the order of *objects*: a key takes the first
        certificate of its public key still without one, else the first such CSR.

        Returns:
            {
                "matched_pairs": [(key_idx, cert_idx), ...],
                "orphan_keys": [key_idx, ...],
                "certs_without_key": [cert_idx, ...],
                "csr_key_pairs": [(csr_idx, key_idx), ...]
            }
        """
        waiting = {ObjectType.CERTIFICATE: defaultdict(deque), ObjectType.CSR: defaultdict(deque)}
        for idx, obj in enumerate(objects):
            if obj.type in waiting and obj.spki:
                waiting[obj.type][obj.spki].append(idx)

        matched_pairs, csr_key_pairs, orphan_keys = [], [], []
        keys = [(i, o) for i, o in enumerate(objects) if o.type == ObjectType.PRIVATE_KEY]
        unmatched = []
        for key_idx, key_obj in keys:
            cert_idx = self._take(waiting[ObjectType.CERTIFICATE], key_obj)
            if cert_idx is None:
                unmatched.append((key_idx, key_obj))
                continue
            matched_pairs.append((key_idx, cert_idx))
            key_obj.matched_cert_index = cert_idx
            objects[cert_idx].matched_key_index = key_idx
        for key_idx, key_obj in unmatched:
            csr_idx = self._take(waiting[ObjectType.CSR], key_obj)
            if csr_idx is None:
                orphan_keys.append(key_idx)
                continue
            csr_key_pairs.append((csr_idx, key_idx))
            key_obj.matched_cert_index = csr_idx  # Using same field for CSR
            objects[csr_idx].matched_key_index = key_idx

        taken = {cert_idx for _, cert_idx in matched_pairs}
        return {
            "matched_pairs": matched_pairs,
            "orphan_keys": orphan_keys,
            "certs_without_key": [i for i, o in enumerate(objects)
                                  if o.type == ObjectType.CERTIFICATE and i not in taken],
            "csr_key_pairs": csr_key_pairs
        }

    @staticmethod
    def _take(waiting, key_obj: ParsedObject):
        same_key = waiting.get(key_obj.spki) if key_obj.spki else None
        return same_key.popleft() if same_key else None

    @staticmethod
    def keys_by_object(objects: List[ParsedObject], matching: Dict) -> Dict[int, ParsedObject]:
        """The key object of each matched certificate or CSR of *objects*, by the ``id()`` of the latter."""
        found = {id(objects[c]): objects[k] for k, c in matching.get("matched_pairs", [])}
        found.update((id(objects[r]), objects[k]) for r, k in matching.get("csr_key_pairs", []))
        return found
