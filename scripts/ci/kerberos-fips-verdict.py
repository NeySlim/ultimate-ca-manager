"""FIPS mode's verdict on the Kerberos library, read on stdin by UCM's interpreter from backend/
(python3 - < kerberos-fips-verdict.py): prints 'fips_mode: <bool>' and 'problem: <refusal or None>'."""
import importlib.util

import fips_mode

# The module alone: its package imports the models and their configuration
spec = importlib.util.spec_from_file_location('ucm_msca_kerberos', 'services/msca/kerberos.py')
kerberos = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kerberos)
print(f'fips_mode: {fips_mode.enabled()}')
print(f'problem: {kerberos.fips_crypto_problem()}')
