"""ACME device attestation (draft-ietf-acme-device-attest, Apple's format only).

A client account created on ``/acme/device`` orders the ``permanent-identifier`` of a device,
proves it with a ``device-attest-01`` attestation signed by the manufacturer, and gets a
certificate whose names are those of the device's entry in the authorized list, for the attested
key and no other.
"""
