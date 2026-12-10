"""Whether a CA can be configured as a signer (review of #343).

The protocol endpoints refuse a CA that cannot sign at request time; the
settings that name a CA apply the same rule when the CA is chosen, so an
enrolment does not fail later for a reason the operator was never told.
"""
from utils import key_algorithms


def signing_ca_problem(ca):
    """Why *ca* cannot sign, or None."""
    if ca is None:
        return 'CA not found'
    if ca.is_pending or not ca.crt:
        return 'CA is awaiting its certificate'
    if ca.is_revoked or ca.listed_revoked:
        return 'CA is revoked'
    if ca.on_hold:
        return "CA is on hold in its issuer's CRL"
    block = ca.chain_block()
    if block == 'hold':
        return 'A CA above this one is on hold'
    if block is not None:
        return 'A CA above this one is revoked'
    if ca.offline:
        return 'CA is offline'
    if not ca.has_private_key:
        return 'CA has no private key'
    return None


def hold_refusal(ca):
    """The refusal of a CA that, or whose ancestor, is on hold in its issuer's CRL (#494)."""
    return (f"CA '{getattr(ca, 'descr', ca)}' or a CA above it is on hold "
            "and can no longer sign until the hold is lifted")


def chain_refusal(ca, revoked_message, hold_message=None):
    """Why *ca* cannot sign by its chain, or None: a hold says so (*hold_message*, else the generic
    one), anything else is *revoked_message*. A revocation above wins over a hold (CA.chain_block)."""
    if not ca.revoked_in_chain:
        return None
    return (hold_message or hold_refusal(ca)) if ca.chain_block() == 'hold' else revoked_message


def issuer_refusal(issuer, holder):
    """Why a certificate *issuer* signed no longer authenticates by its chain, or None: '<holder>
    issuer' on hold or revoked, a revocation above winning over a hold (#494)."""
    return chain_refusal(issuer, f'{holder} issuer has been revoked',
                         f'{holder} issuer or a CA above it is on hold')


def scep_ca_problem(ca):
    """Why *ca* cannot serve SCEP, or None: clients encrypt their request to the CA's RSA key."""
    problem = signing_ca_problem(ca)
    if problem:
        return f'Selected CA cannot sign: {problem}'
    if ca.uses_hsm:
        return ('Selected CA is HSM-backed: SCEP requires RSA envelope decryption, '
                'unavailable for HSM keys')
    if not str(ca.key_type).startswith('RSA'):
        return (f'Selected CA key is {ca.key_type}: SCEP clients encrypt their request '
                'to an RSA key')
    return None


def xcep_ca_problem(ca):
    """Why *ca* cannot be the XCEP/WSTEP CA, or None: Windows validates no EdDSA signature."""
    problem = signing_ca_problem(ca)
    if problem:
        return problem
    alg = key_algorithms.get(ca.key_type)
    if alg is not None and alg.family in ('ED25519', 'ED448'):
        return (f'Selected CA key is {ca.key_type}: Windows (CryptoAPI/CNG) does not '
                'validate certificates signed with EdDSA')
    return None
