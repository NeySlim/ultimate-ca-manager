"""Values of the CA/Browser Forum mode columns of a CA (#483, migration 191)."""

# The first version whose every issuance path honours the mode: an older node would ignore it
MIN_NODE_VERSION = '3.7'
# certificatePolicies reserved OID a certificate without template carries (BR 7.1.2.7.9)
VALIDATION_TYPES = ('dv', 'ov', 'iv', 'ev')
DEFAULT_VALIDATION_TYPE = 'dv'
