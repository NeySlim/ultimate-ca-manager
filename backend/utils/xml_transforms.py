"""The XML transforms a signed or encrypted message may ask for, checked before xmlsec runs them, which it does
before it knows who signed.

An XPath transform is evaluated on every node of the document: a few kilobytes of it take minutes, and so do
hundreds of canonicalisations. SAML allows the enveloped signature and the exclusive canonicalisation (SAML Core
section 5.4.4); WS-Security clients use the same, or an inclusive one."""
import logging
from functools import wraps

logger = logging.getLogger(__name__)

DS_NS = 'http://www.w3.org/2000/09/xmldsig#'
XENC_NS = 'http://www.w3.org/2001/04/xmlenc#'
_C14N = ('http://www.w3.org/2001/10/xml-exc-c14n#', 'http://www.w3.org/TR/2001/REC-xml-c14n-20010315',
         'http://www.w3.org/2006/12/xml-c14n11')
ALLOWED = frozenset((DS_NS + 'enveloped-signature', *_C14N, _C14N[0] + 'WithComments',
                     *(method + '#WithComments' for method in _C14N[1:])))
# In one signature or encrypted element. WS-Security signs a few parts of a message, SAML one (SAML Core 5.4.2)
MAX_TRANSFORMS, MAX_SAML_TRANSFORMS = 16, 4
# Each is tried with the private key of the service provider until one opens
MAX_ENCRYPTED_KEYS = 16
# A canonicalisation sorts the attributes of an element in the square of their number
MAX_ATTRIBUTES = 256


def refuse_costly_transforms(element, most: int = MAX_TRANSFORMS) -> None:
    """ValueError when *element* holds a transform that is not ALLOWED, more than *most* of them or of references,
    too many encrypted keys, or when its document has an element of too many attributes."""
    transforms = list(element.iter(f'{{{DS_NS}}}Transform'))
    for transform in transforms:
        if transform.get('Algorithm') not in ALLOWED:
            raise ValueError(f"XML transform not allowed: {(transform.get('Algorithm') or '(none)')[:100]}")
    references = sum(1 for _ in element.iter(f'{{{DS_NS}}}Reference'))
    if max(len(transforms), references) > most:
        raise ValueError(f'Too many XML transforms or references: at most {most}')
    if sum(1 for _ in element.iter(f'{{{XENC_NS}}}EncryptedKey')) > MAX_ENCRYPTED_KEYS:
        raise ValueError(f'Too many encrypted keys: at most {MAX_ENCRYPTED_KEYS}')
    if any(len(node.attrib) > MAX_ATTRIBUTES for node in element.getroottree().iter('*')):
        raise ValueError(f'An XML element has more than {MAX_ATTRIBUTES} attributes')


def _guarded(library_call):
    @wraps(library_call)
    def checked(element, *args, **kwargs):
        if hasattr(element, 'iter'):
            try:
                refuse_costly_transforms(element, MAX_SAML_TRANSFORMS)
            except ValueError as e:
                logger.warning('SAML message refused: %s', e)  # the library only says the signature is invalid
                raise
        return library_call(element, *args, **kwargs)
    checked.guarded = True
    return staticmethod(checked)


def install() -> None:
    """python3-saml verifies each signature and decrypts each element through these two."""
    from onelogin.saml2.utils import OneLogin_Saml2_Utils as library
    for name in ('validate_node_sign', 'decrypt_element'):
        if not getattr(getattr(library, name), 'guarded', False):
            setattr(library, name, _guarded(getattr(library, name)))
