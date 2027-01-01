"""Typed refusals of the code signing engine: `reason` is a stable code, the message is for the operator."""


class CodeSigningError(Exception):
    """Nothing was signed, or the signature made was discarded."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


class ContentRefused(CodeSigningError):
    """What the caller sent is not one of the digests UCM signs."""


class CertificateRefused(CodeSigningError):
    """The signing certificate, its key or its issuers cannot sign code now."""


class TimestampFailed(CodeSigningError):
    """The TSA of UCM gave no timestamp."""
