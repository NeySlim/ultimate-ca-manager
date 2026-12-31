"""
Key Matcher - Match private keys to certificates and CSRs

Features:
- Match key to certificate by public key comparison
- Match key to CSR by public key comparison
- Detect orphan keys (no matching cert)
- Detect certificates missing keys
"""

from collections import defaultdict, deque
from typing import List, Dict, Optional, Tuple
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.backends import default_backend

from .parser import ParsedObject, ObjectType


class KeyMatcher:
    """
    Matches private keys to their corresponding certificates or CSRs.
    """
    
    def match_all(self, objects: List[ParsedObject]) -> Dict[str, any]:
        """
        Match all keys to certificates and CSRs.
        
        Args:
            objects: List of ParsedObject
            
        Returns:
            Dict with matching info:
            {
                "matched_pairs": [(key_idx, cert_idx), ...],
                "orphan_keys": [key_idx, ...],
                "certs_without_key": [cert_idx, ...],
                "csr_key_pairs": [(csr_idx, key_idx), ...]
            }
        """
        keys = [(i, o) for i, o in enumerate(objects) if o.type == ObjectType.PRIVATE_KEY]
        certs = [(i, o) for i, o in enumerate(objects) if o.type == ObjectType.CERTIFICATE]
        
        matched_pairs: List[Tuple[int, int]] = []  # (key_idx, cert_idx)
        csr_key_pairs: List[Tuple[int, int]] = []  # (csr_idx, key_idx)
        matched_key_indices = set()
        matched_cert_indices = set()
        
        # Each object is loaded once: a file may hold thousands of keys and of certificates
        spkis = {i: self._public_key(o) for i, o in enumerate(objects)}
        waiting = {ObjectType.CERTIFICATE: defaultdict(deque), ObjectType.CSR: defaultdict(deque)}
        for i, obj in enumerate(objects):
            if obj.type in waiting and spkis[i]:
                waiting[obj.type][spkis[i]].append(i)
        
        # Match keys to certificates
        for key_idx, key_obj in keys:
            same_key = waiting[ObjectType.CERTIFICATE].get(spkis[key_idx])
            if same_key:
                cert_idx = same_key.popleft()
                matched_pairs.append((key_idx, cert_idx))
                matched_key_indices.add(key_idx)
                matched_cert_indices.add(cert_idx)
                
                # Update objects with match info
                key_obj.matched_cert_index = cert_idx
                objects[cert_idx].matched_key_index = key_idx
        
        # Match remaining keys to CSRs
        for key_idx, key_obj in keys:
            if key_idx in matched_key_indices:
                continue
            same_key = waiting[ObjectType.CSR].get(spkis[key_idx])
            if same_key:
                csr_idx = same_key.popleft()
                csr_key_pairs.append((csr_idx, key_idx))
                matched_key_indices.add(key_idx)
                
                key_obj.matched_cert_index = csr_idx  # Using same field for CSR
                objects[csr_idx].matched_key_index = key_idx
        
        # Find orphans
        orphan_keys = [i for i, _ in keys if i not in matched_key_indices]
        certs_without_key = [i for i, _ in certs if i not in matched_cert_indices]
        
        return {
            "matched_pairs": matched_pairs,
            "orphan_keys": orphan_keys,
            "certs_without_key": certs_without_key,
            "csr_key_pairs": csr_key_pairs
        }
    
    @staticmethod
    def _public_key(obj: ParsedObject) -> Optional[bytes]:
        """DER public key of a key, certificate or CSR; None when it cannot be read: it matches nothing."""
        try:
            pem = obj.raw_pem.encode()
            if obj.type == ObjectType.PRIVATE_KEY:
                held = serialization.load_pem_private_key(pem, password=None, backend=default_backend())
            elif obj.type == ObjectType.CERTIFICATE:
                held = x509.load_pem_x509_certificate(pem, default_backend())
            else:
                held = x509.load_pem_x509_csr(pem, default_backend())
            return held.public_key().public_bytes(
                encoding=serialization.Encoding.DER,
                format=serialization.PublicFormat.SubjectPublicKeyInfo
            )
        except Exception:
            return None
    
    def find_key_in_db(self, cert_obj: ParsedObject) -> bool:
        """
        Check if a matching private key exists in the database.
        
        Returns True if a key is found.
        """
        from models import Certificate
        
        try:
            cert = x509.load_pem_x509_certificate(
                cert_obj.raw_pem.encode(),
                default_backend()
            )
            
            # Search by serial number
            db_cert = Certificate.query.filter_by(
                serial_number=str(cert.serial_number)
            ).first()
            
            if db_cert and db_cert.prv:
                return True
                
        except Exception:
            pass
            
        return False
