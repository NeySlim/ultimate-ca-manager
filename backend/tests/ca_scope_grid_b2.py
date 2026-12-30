"""The routes of lot B2 in the CA scope grid (#464), for tests/test_ca_scope_route_grid.py (lot B1).

Each route of the modules in ``B2_MODULES`` has its row, keyed ``(method, rule)`` as in
``app.url_map``:

* ``SCOPED``: a holder limited to some CAs passes, and the route answers within its scope
  (404 for another CA's object, lists and counters without another CA's rows);
* ``GLOBAL_ONLY``: a holder limited to some CAs gets 403, as without the permission;
* ``REFERENCE``: no certificate, CA, approval or key recovery row in the answer.

The B1 grid merges ``B2_GRID`` into its own; ``test_ca_scope_b2_grid.py`` checks these rows
until then (every route of ``B2_MODULES`` has one, and every ``GLOBAL_ONLY`` one refuses).
"""
SCOPED, GLOBAL_ONLY, REFERENCE = 'SCOPED', 'GLOBAL_ONLY', 'REFERENCE'

# Modules whose every route is classified here, by the view's module name
B2_MODULES = (
    'api.v2.cas.bulk', 'api.v2.cas.certificates', 'api.v2.cas.cross_certificates', 'api.v2.cas.cross_repair',
    'api.v2.cas.crud', 'api.v2.cas.export', 'api.v2.cas.external', 'api.v2.cas.import_', 'api.v2.cas.key',
    'api.v2.cas.ocsp', 'api.v2.cas.parent', 'api.v2.cas.serial_reissue', 'api.v2.templates', 'api.v2.search',
    'api.v2.dashboard', 'api.v2.dashboard_overview', 'api.v2.reports', 'api.v2.key_recovery',
    'api.v2.policies', 'api.v2.discovery', 'api.v2.msca', 'api.v2.import_opnsense', 'api.v2.smart_import',
    'api.v2.tsa', 'api.v2.crl', 'api.v2.acme_client.orders', 'api.v2.scep',
)

B2_GRID = {
    # cas/bulk.py
    ('POST', '/api/v2/cas/bulk/delete'): GLOBAL_ONLY,
    ('POST', '/api/v2/cas/bulk/export'): SCOPED,
    # cas/certificates.py
    ('GET', '/api/v2/cas/<int:ca_id>/certificates'): SCOPED,
    # cas/cross_certificates.py
    ('GET', '/api/v2/cas/<int:ca_id>/cross-certificates'): SCOPED,
    ('GET', '/api/v2/cas/<int:ca_id>/chain-variants'): SCOPED,
    ('GET', '/api/v2/cas/<int:ca_id>/chain-usage'): SCOPED,
    ('POST', '/api/v2/cas/<int:ca_id>/cross-certificates'): GLOBAL_ONLY,
    ('GET', '/api/v2/cas/<int:ca_id>/cross-certificates/<int:xid>'): SCOPED,
    ('PATCH', '/api/v2/cas/<int:ca_id>/cross-certificates/<int:xid>'): GLOBAL_ONLY,
    ('DELETE', '/api/v2/cas/<int:ca_id>/cross-certificates/<int:xid>'): GLOBAL_ONLY,
    ('POST', '/api/v2/cas/<int:ca_id>/cross-certificates/<int:xid>/revoke'): GLOBAL_ONLY,
    ('GET', '/api/v2/cas/<int:ca_id>/cross-certificates/<int:xid>/export'): SCOPED,
    ('POST', '/api/v2/cas/<int:ca_id>/cross-sign'): GLOBAL_ONLY,
    # cas/cross_repair.py
    ('GET', '/api/v2/cas/cross-findings'): SCOPED,
    ('POST', '/api/v2/cas/<int:ca_id>/convert-to-cross'): GLOBAL_ONLY,
    ('POST', '/api/v2/cas/<int:ca_id>/restore-primary'): GLOBAL_ONLY,
    # cas/crud.py
    # read:cas checked by the view; with ?for= none, the CAs of that permission (#464)
    ('GET', '/api/v2/cas'): SCOPED,
    ('POST', '/api/v2/cas'): GLOBAL_ONLY,
    ('GET', '/api/v2/cas/<int:ca_id>'): SCOPED,
    ('GET', '/api/v2/cas/<int:ca_id>/cabf-preflight'): SCOPED,
    ('PATCH', '/api/v2/cas/<int:ca_id>'): GLOBAL_ONLY,
    ('DELETE', '/api/v2/cas/<int:ca_id>'): GLOBAL_ONLY,
    ('GET', '/api/v2/cas/kept-revocations'): GLOBAL_ONLY,
    # delete:cas is never limited; delete:certificates must cover every CA of the tree (#490)
    ('GET', '/api/v2/cas/<int:ca_id>/delete-tree'): SCOPED,
    ('POST', '/api/v2/cas/<int:ca_id>/delete-tree'): SCOPED,
    ('POST', '/api/v2/cas/<int:ca_id>/revoke'): GLOBAL_ONLY,
    ('GET', '/api/v2/cas/<int:ca_id>/key-certificates'): SCOPED,
    ('POST', '/api/v2/cas/<int:ca_id>/key-certificates/revoke'): GLOBAL_ONLY,
    ('POST', '/api/v2/cas/<int:ca_id>/offline'): GLOBAL_ONLY,
    ('POST', '/api/v2/cas/<int:ca_id>/restore'): GLOBAL_ONLY,
    # cas/export.py
    ('GET', '/api/v2/cas/export'): SCOPED,
    ('POST', '/api/v2/cas/export'): SCOPED,
    ('GET', '/api/v2/cas/<int:ca_id>/export'): SCOPED,
    ('POST', '/api/v2/cas/<int:ca_id>/export'): SCOPED,
    # cas/external.py
    ('GET', '/api/v2/cas/<int:ca_id>/csr'): SCOPED,
    ('POST', '/api/v2/cas/<int:ca_id>/certificate'): GLOBAL_ONLY,
    ('POST', '/api/v2/cas/<int:ca_id>/crl'): GLOBAL_ONLY,
    ('GET', '/api/v2/cas/<int:ca_id>/crl/missing'): GLOBAL_ONLY,
    ('POST', '/api/v2/cas/<int:ca_id>/renew-csr'): GLOBAL_ONLY,
    # cas/import_.py
    ('POST', '/api/v2/cas/import'): GLOBAL_ONLY,
    # cas/key.py
    ('POST', '/api/v2/cas/<int:ca_id>/key'): GLOBAL_ONLY,
    ('GET', '/api/v2/cas/<int:ca_id>/hsm-keys'): GLOBAL_ONLY,
    ('POST', '/api/v2/cas/<int:ca_id>/hsm-key'): GLOBAL_ONLY,
    # cas/ocsp.py
    ('GET', '/api/v2/cas/<int:ca_id>/ocsp-responder'): SCOPED,
    ('POST', '/api/v2/cas/<int:ca_id>/ocsp-responder'): GLOBAL_ONLY,
    ('DELETE', '/api/v2/cas/<int:ca_id>/ocsp-responder'): GLOBAL_ONLY,
    ('GET', '/api/v2/cas/<int:ca_id>/eligible-ocsp-responders'): SCOPED,
    # cas/parent.py
    ('POST', '/api/v2/cas/<int:ca_id>/parent-confirmation'): GLOBAL_ONLY,
    ('DELETE', '/api/v2/cas/<int:ca_id>/parent-confirmation'): GLOBAL_ONLY,
    # cas/serial_reissue.py
    ('GET', '/api/v2/cas/<int:ca_id>/reissue-same-key'): GLOBAL_ONLY,
    ('POST', '/api/v2/cas/<int:ca_id>/reissue-same-key'): GLOBAL_ONLY,
    ('GET', '/api/v2/cas/<int:ca_id>/previous-certificates/<int:row_id>'): SCOPED,
    # templates.py
    ('GET', '/api/v2/templates'): SCOPED,
    ('POST', '/api/v2/templates'): GLOBAL_ONLY,
    ('GET', '/api/v2/templates/<int:template_id>'): SCOPED,
    ('PUT', '/api/v2/templates/<int:template_id>'): GLOBAL_ONLY,
    ('DELETE', '/api/v2/templates/<int:template_id>'): GLOBAL_ONLY,
    ('POST', '/api/v2/templates/bulk/delete'): GLOBAL_ONLY,
    ('POST', '/api/v2/templates/<int:template_id>/duplicate'): GLOBAL_ONLY,
    ('GET', '/api/v2/templates/<int:template_id>/export'): GLOBAL_ONLY,
    ('GET', '/api/v2/templates/export'): GLOBAL_ONLY,
    ('POST', '/api/v2/templates/import'): GLOBAL_ONLY,
    ('GET', '/api/v2/cas/<int:ca_id>/templates'): SCOPED,
    ('POST', '/api/v2/cas/<int:ca_id>/templates/<int:template_id>/pin'): GLOBAL_ONLY,
    ('DELETE', '/api/v2/cas/<int:ca_id>/templates/<int:template_id>/pin'): GLOBAL_ONLY,
    # search.py
    ('GET', '/api/v2/search'): SCOPED,
    # dashboard.py
    ('GET', '/api/v2/stats/overview'): SCOPED,
    ('GET', '/api/v2/dashboard/stats'): SCOPED,
    ('GET', '/api/v2/dashboard/recent-cas'): SCOPED,
    ('GET', '/api/v2/dashboard/expiring-certs'): SCOPED,
    ('GET', '/api/v2/dashboard/activity'): REFERENCE,
    ('GET', '/api/v2/dashboard/certificate-trend'): SCOPED,
    ('GET', '/api/v2/dashboard/system-status'): SCOPED,
    # dashboard_overview.py
    ('GET', '/api/v2/dashboard/queue'): SCOPED,
    ('GET', '/api/v2/dashboard/health'): GLOBAL_ONLY,
    ('GET', '/api/v2/dashboard/compliance'): SCOPED,
    ('GET', '/api/v2/dashboard/expirations'): SCOPED,
    ('GET', '/api/v2/dashboard/revocation'): SCOPED,
    ('GET', '/api/v2/dashboard/issuance'): SCOPED,
    # reports.py
    ('GET', '/api/v2/reports/types'): GLOBAL_ONLY,
    ('POST', '/api/v2/reports/generate'): SCOPED,
    ('GET', '/api/v2/reports/download/<report_type>'): SCOPED,
    ('GET', '/api/v2/reports/executive-pdf'): SCOPED,
    ('GET', '/api/v2/reports/pdf/templates'): GLOBAL_ONLY,
    ('POST', '/api/v2/reports/pdf/generate'): SCOPED,
    ('GET', '/api/v2/reports/schedule'): GLOBAL_ONLY,
    ('PUT', '/api/v2/reports/schedule'): GLOBAL_ONLY,
    ('POST', '/api/v2/reports/send-test'): GLOBAL_ONLY,
    # key_recovery.py
    ('POST', '/api/v2/certificates/<int:cert_id>/key-recovery'): SCOPED,
    ('GET', '/api/v2/key-recovery'): SCOPED,
    ('GET', '/api/v2/key-recovery/<int:rid>'): SCOPED,
    ('POST', '/api/v2/key-recovery/<int:rid>/approve'): GLOBAL_ONLY,
    ('POST', '/api/v2/key-recovery/<int:rid>/reject'): GLOBAL_ONLY,
    ('POST', '/api/v2/key-recovery/<int:rid>/recover'): SCOPED,
    # policies.py
    ('GET', '/api/v2/policies/effective'): REFERENCE,
    ('GET', '/api/v2/policies'): GLOBAL_ONLY,
    ('GET', '/api/v2/policies/<int:policy_id>'): GLOBAL_ONLY,
    ('POST', '/api/v2/policies'): GLOBAL_ONLY,
    ('PUT', '/api/v2/policies/<int:policy_id>'): GLOBAL_ONLY,
    ('DELETE', '/api/v2/policies/<int:policy_id>'): GLOBAL_ONLY,
    ('POST', '/api/v2/policies/<int:policy_id>/toggle'): GLOBAL_ONLY,
    ('GET', '/api/v2/approvals'): SCOPED,
    ('GET', '/api/v2/approvals/<int:request_id>'): SCOPED,
    ('POST', '/api/v2/approvals/<int:request_id>/approve'): SCOPED,
    ('POST', '/api/v2/approvals/<int:request_id>/reject'): SCOPED,
    ('GET', '/api/v2/approvals/stats'): SCOPED,
    # discovery.py
    ('GET', '/api/v2/discovery/profiles'): GLOBAL_ONLY,
    ('POST', '/api/v2/discovery/profiles'): GLOBAL_ONLY,
    ('GET', '/api/v2/discovery/profiles/<int:profile_id>'): GLOBAL_ONLY,
    ('PUT', '/api/v2/discovery/profiles/<int:profile_id>'): GLOBAL_ONLY,
    ('DELETE', '/api/v2/discovery/profiles/<int:profile_id>'): GLOBAL_ONLY,
    ('POST', '/api/v2/discovery/profiles/<int:profile_id>/scan'): GLOBAL_ONLY,
    ('POST', '/api/v2/discovery/scan'): GLOBAL_ONLY,
    ('GET', '/api/v2/discovery/runs'): GLOBAL_ONLY,
    ('GET', '/api/v2/discovery/runs/<int:run_id>'): GLOBAL_ONLY,
    ('GET', '/api/v2/discovery/runs/<int:run_id>/hosts'): GLOBAL_ONLY,
    ('GET', '/api/v2/discovery/runs/<int:run_id>/hosts/export'): GLOBAL_ONLY,
    ('GET', '/api/v2/discovery'): GLOBAL_ONLY,
    ('GET', '/api/v2/discovery/stats'): GLOBAL_ONLY,
    ('GET', '/api/v2/discovery/<int:disc_id>'): GLOBAL_ONLY,
    ('DELETE', '/api/v2/discovery/<int:disc_id>'): GLOBAL_ONLY,
    ('DELETE', '/api/v2/discovery'): GLOBAL_ONLY,
    ('GET', '/api/v2/discovery/export'): GLOBAL_ONLY,
    ('POST', '/api/v2/discovery/bulk-resolve-dns'): GLOBAL_ONLY,
    ('GET', '/api/v2/discovery/bulk-resolve-dns'): GLOBAL_ONLY,
    # msca.py
    ('GET', '/api/v2/microsoft-cas'): GLOBAL_ONLY,
    ('GET', '/api/v2/microsoft-cas/enabled'): GLOBAL_ONLY,
    ('POST', '/api/v2/microsoft-cas'): GLOBAL_ONLY,
    ('GET', '/api/v2/microsoft-cas/<int:msca_id>'): GLOBAL_ONLY,
    ('PUT', '/api/v2/microsoft-cas/<int:msca_id>'): GLOBAL_ONLY,
    ('DELETE', '/api/v2/microsoft-cas/<int:msca_id>'): GLOBAL_ONLY,
    ('POST', '/api/v2/microsoft-cas/test'): GLOBAL_ONLY,
    ('POST', '/api/v2/microsoft-cas/<int:msca_id>/test'): GLOBAL_ONLY,
    ('POST', '/api/v2/microsoft-cas/<int:msca_id>/sync-crl'): GLOBAL_ONLY,
    ('POST', '/api/v2/microsoft-cas/<int:msca_id>/admin-channel/test'): GLOBAL_ONLY,
    ('POST', '/api/v2/microsoft-cas/<int:msca_id>/publish-crl'): GLOBAL_ONLY,
    ('POST', '/api/v2/microsoft-cas/<int:msca_id>/inventory-sync'): GLOBAL_ONLY,
    ('GET', '/api/v2/microsoft-cas/<int:msca_id>/reconciliation'): GLOBAL_ONLY,
    ('GET', '/api/v2/microsoft-cas/<int:msca_id>/ca/health'): GLOBAL_ONLY,
    ('GET', '/api/v2/microsoft-cas/<int:msca_id>/ca/pending'): GLOBAL_ONLY,
    ('POST', '/api/v2/microsoft-cas/<int:msca_id>/ca/pending/<int:request_id>/approve'): GLOBAL_ONLY,
    ('POST', '/api/v2/microsoft-cas/<int:msca_id>/ca/pending/<int:request_id>/deny'): GLOBAL_ONLY,
    ('GET', '/api/v2/microsoft-cas/<int:msca_id>/templates'): GLOBAL_ONLY,
    ('POST', '/api/v2/microsoft-cas/<int:msca_id>/sign/<int:csr_id>'): GLOBAL_ONLY,
    ('GET', '/api/v2/microsoft-cas/<int:msca_id>/requests/<int:request_id>'): GLOBAL_ONLY,
    ('GET', '/api/v2/microsoft-cas/requests/pending'): GLOBAL_ONLY,
    # import_opnsense.py
    ('POST', '/api/v2/import/opnsense/test'): GLOBAL_ONLY,
    ('POST', '/api/v2/import/opnsense/import'): GLOBAL_ONLY,
    # smart_import.py
    ('POST', '/api/v2/import/analyze'): GLOBAL_ONLY,
    ('POST', '/api/v2/import/execute'): GLOBAL_ONLY,
    ('GET', '/api/v2/import/formats'): REFERENCE,
    # tsa.py
    ('GET', '/api/v2/tsa/config'): GLOBAL_ONLY,
    ('PATCH', '/api/v2/tsa/config'): GLOBAL_ONLY,
    ('GET', '/api/v2/tsa/signer-candidates'): GLOBAL_ONLY,
    ('POST', '/api/v2/tsa/signer-certificate'): GLOBAL_ONLY,
    ('GET', '/api/v2/tsa/stats'): GLOBAL_ONLY,
    # crl.py
    ('GET', '/api/v2/crl'): GLOBAL_ONLY,
    ('GET', '/api/v2/crl/<int:ca_id>'): GLOBAL_ONLY,
    ('POST', '/api/v2/crl/<int:ca_id>/regenerate'): GLOBAL_ONLY,
    ('POST', '/api/v2/crl/<int:ca_id>/auto-regen'): GLOBAL_ONLY,
    ('GET', '/api/v2/crl/<int:ca_id>/delta'): GLOBAL_ONLY,
    ('POST', '/api/v2/crl/<int:ca_id>/delta/regenerate'): GLOBAL_ONLY,
    ('GET', '/api/v2/crl/<int:ca_id>/config'): GLOBAL_ONLY,
    ('POST', '/api/v2/crl/<int:ca_id>/config'): GLOBAL_ONLY,
    ('POST', '/api/v2/crl/<int:ca_id>/delta-config'): GLOBAL_ONLY,
    ('GET', '/api/v2/ocsp/status'): GLOBAL_ONLY,
    ('GET', '/api/v2/ocsp/stats'): GLOBAL_ONLY,
    # acme_client/orders.py
    ('GET', '/api/v2/acme/client/orders'): GLOBAL_ONLY,
    ('GET', '/api/v2/acme/client/orders/<int:order_id>'): GLOBAL_ONLY,
    ('PATCH', '/api/v2/acme/client/orders/<int:order_id>'): GLOBAL_ONLY,
    ('POST', '/api/v2/acme/client/orders/bulk/dns-provider'): GLOBAL_ONLY,
    ('POST', '/api/v2/acme/client/request'): SCOPED,
    ('POST', '/api/v2/acme/client/orders/<int:order_id>/verify'): GLOBAL_ONLY,
    ('GET', '/api/v2/acme/client/orders/<int:order_id>/status'): GLOBAL_ONLY,
    ('POST', '/api/v2/acme/client/orders/<int:order_id>/finalize'): GLOBAL_ONLY,
    ('DELETE', '/api/v2/acme/client/orders/<int:order_id>'): GLOBAL_ONLY,
    ('POST', '/api/v2/acme/client/orders/<int:order_id>/renew'): GLOBAL_ONLY,
    ('POST', '/api/v2/acme/client/preflight'): GLOBAL_ONLY,
    # scep.py
    ('GET', '/api/v2/scep/config'): GLOBAL_ONLY,
    ('PATCH', '/api/v2/scep/config'): GLOBAL_ONLY,
    ('GET', '/api/v2/scep/requests'): GLOBAL_ONLY,
    ('GET', '/api/v2/scep/requests/<int:request_id>'): GLOBAL_ONLY,
    ('POST', '/api/v2/scep/<int:request_id>/approve'): GLOBAL_ONLY,
    ('POST', '/api/v2/scep/<int:request_id>/reject'): GLOBAL_ONLY,
    ('GET', '/api/v2/scep/stats'): GLOBAL_ONLY,
    ('GET', '/api/v2/scep/challenges'): GLOBAL_ONLY,
    ('GET', '/api/v2/scep/challenge/<int:ca_id>'): GLOBAL_ONLY,
    ('POST', '/api/v2/scep/challenge/<int:ca_id>/regenerate'): GLOBAL_ONLY,
    ('GET', '/api/v2/scep/profiles'): GLOBAL_ONLY,
    ('POST', '/api/v2/scep/profiles'): GLOBAL_ONLY,
    ('PUT', '/api/v2/scep/profiles/<int:profile_id>'): GLOBAL_ONLY,
    ('PATCH', '/api/v2/scep/profiles/<int:profile_id>'): GLOBAL_ONLY,
    ('GET', '/api/v2/scep/intune-apps'): GLOBAL_ONLY,
    ('POST', '/api/v2/scep/intune-apps'): GLOBAL_ONLY,
    ('PUT', '/api/v2/scep/intune-apps/<int:app_id>'): GLOBAL_ONLY,
    ('PATCH', '/api/v2/scep/intune-apps/<int:app_id>'): GLOBAL_ONLY,
    ('DELETE', '/api/v2/scep/intune-apps/<int:app_id>'): GLOBAL_ONLY,
    ('POST', '/api/v2/scep/intune-apps/test'): GLOBAL_ONLY,
    ('POST', '/api/v2/scep/profiles/test-intune-connection'): GLOBAL_ONLY,
    ('DELETE', '/api/v2/scep/profiles/<int:profile_id>'): GLOBAL_ONLY,
    ('POST', '/api/v2/scep/profiles/<int:profile_id>/challenge/regenerate'): GLOBAL_ONLY,
    # A profile write: no CA limits it, so a holder limited to any CA cannot rotate its RA
    ('POST', '/api/v2/scep/profiles/<int:profile_id>/ra/rotate'): GLOBAL_ONLY,
}
