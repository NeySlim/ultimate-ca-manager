# UCM Documentation

Technical documentation for Ultimate Certificate Manager.

## Guides

- **[USER_GUIDE.md](./USER_GUIDE.md)**: Getting started
- **[ADMIN_GUIDE.md](./ADMIN_GUIDE.md)**: Server configuration & administration
- **[ADVANCED-FEATURES.md](./ADVANCED-FEATURES.md)**: Advanced features overview
- **[SECURITY.md](./SECURITY.md)**: Security documentation
- **[RBAC.md](./RBAC.md)**: Access control: built-in roles, custom roles, groups and permissions limited to some CAs
- **[TRANSLATIONS.md](./TRANSLATIONS.md)**: Wording rules for the ten interface languages, with the term tables and their sources

## Installation

- **[installation/README.md](./installation/README.md)**: All installation methods (DEB, RPM, Docker)
- **[installation/docker.md](./installation/docker.md)**: Docker & docker-compose deployment

## Integrations

- **[integrations/intune-scep.md](./integrations/intune-scep.md)**: Microsoft Intune SCEP enrollment (live challenge validation via Entra app registration)
- **[integrations/acme-proxy-clients.md](./integrations/acme-proxy-clients.md)**: ACME proxy for hosts without DNS API access (per-client setup, DNS resolver limits)
- **[integrations/acme-proxy-dns-update.md](./integrations/acme-proxy-dns-update.md)**: ACME proxy DNS UPDATE (RFC 2136) listener: settings for cert-manager, acme.sh, certbot, lego, win-acme and Posh-ACME

## API

- **[API_REFERENCE.md](./API_REFERENCE.md)**: Complete API reference (347+ endpoints)

## Operations

- **[HSM_DOCKER.md](./HSM_DOCKER.md)**: HSM integration in Docker
- **[LOG_ROTATION.md](./LOG_ROTATION.md)**: Log rotation configuration
- **[MANAGING_INSTANCES.md](./MANAGING_INSTANCES.md)**: Managing several instances: the state route, the API key scopes and source networks a console uses, the instance identity
- **[REDIS.md](./REDIS.md)**: Redis, optional: holds the sessions and events of a high-availability cluster instead of PostgreSQL
- **[TESTING.md](./TESTING.md)**: Testing & linting guide (unit + E2E + ESLint + Ruff)

### ACME testing notes

- **[testing/PUBLIC-ENDPOINTS.md](./testing/PUBLIC-ENDPOINTS.md)**: Admin/protocol/ACME URLs, DNS preflight, env vars, pitfalls
- **[testing/ACME-PUBLIC-VHOST.md](./testing/ACME-PUBLIC-VHOST.md)**: Public ACME vhost, wildcard TLS, test plan
- **[testing/ACME-PROXY-MULTI-CA.md](./testing/ACME-PROXY-MULTI-CA.md)**: Multi-CA proxy endpoints
- **[testing/ACME-DNS-PROPAGATION.md](./testing/ACME-DNS-PROPAGATION.md)**: DNS-01 propagation checks
- **[testing/ACME-PROXY-DNS-UPDATE.md](./testing/ACME-PROXY-DNS-UPDATE.md)**: ACME proxy DNS UPDATE (RFC 2136) listener: tests and end-to-end lab with real clients

## Architecture

| Component | Stack |
|-----------|-------|
| Backend | Flask + SQLAlchemy |
| API | REST v2 (`/api/v2`) |
| Auth | Session-based |
| Database | SQLite (default) or PostgreSQL 13+ |
| Frontend | React 19 + Radix UI + Vite |

## Links

- **[GitHub](https://github.com/NeySlim/ultimate-ca-manager)**
- **[Wiki](https://github.com/NeySlim/ultimate-ca-manager/wiki)**
- **[Docker Hub](https://hub.docker.com/r/neyslim/ultimate-ca-manager)**
- **[Changelog](../CHANGELOG.md)**
