"""The largest certificate or CSR an import takes: what is stored is read again by every page that lists it."""

MAX_CERTIFICATE_BYTES = 128 * 1024  # thousands of names fit
TOO_LARGE = f'it takes more than {MAX_CERTIFICATE_BYTES // 1024} KB'


class CertificateTooLarge(ValueError):
    """The message may be shown."""
