"""Refusals of the CA/Browser Forum mode of a CA (#483)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import fips_mode

PROBLEM_TYPE = 'urn:ucm:problem:cabf-refused'
# The Baseline Requirements text the sections below are numbered against
BR_VERSION = '2.3.2'


@dataclass(frozen=True)
class Requirement:
    """One requirement a certificate breaks (or should not break): BR section, stable code, text."""
    section: str
    code: str
    message: str
    # The values the message names, for an interface that words the code in its own language
    params: Optional[dict] = field(default=None, compare=False, hash=False)

    def as_dict(self) -> dict:
        out = {'section': self.section, 'code': self.code, 'message': self.message}
        if self.params:
            out['params'] = dict(self.params)
        return out

    def as_finding(self, severity) -> dict:
        return {'severity': severity, **self.as_dict()}

    def __str__(self) -> str:
        return f'BR {self.section}: {self.message}'


class CabfRefused(fips_mode.FipsRestricted):
    """A signature the CA/Browser Forum mode of the issuing CA refuses; nothing was signed."""

    def __init__(self, violations):
        self.violations = list(violations)
        super().__init__('Refused by the CA/Browser Forum mode of the issuing CA (Baseline Requirements '
                         f'{BR_VERSION}): ' + '; '.join(str(v) for v in self.violations))

    def as_details(self) -> dict:
        return {'br_version': BR_VERSION, 'violations': [v.as_dict() for v in self.violations]}
