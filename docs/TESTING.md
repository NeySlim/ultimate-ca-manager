# UCM Testing Guide

## Overview

UCM uses a comprehensive testing strategy with unit tests and E2E tests.

| Test Type | Framework | Status |
|-----------|-----------|--------|
| Unit Tests (Frontend) | Vitest + React Testing Library | Active |
| Unit Tests (Backend) | pytest | Active |
| E2E Tests | Playwright, against a real instance | Active (CI jobs "End-to-end (browser k/3)") |
| Linting (Frontend) | ESLint v10 | Active |
| Linting (Backend) | Ruff | Active |

Node.js versions for the frontend lint and tests: ESLint 10 needs `^20.19 || ^22.13 || >=24`, Vitest 5 `^22.12 || ^24 || >=26`, jsdom 31 `^22.22.2 || ^24.15 || >=26` and react-router 8 `>=22.22`.

## Linting

### Frontend (ESLint)

```bash
cd frontend
npm run lint          # Check for issues
npm run lint:fix      # Auto-fix issues
```

Configured with `react-hooks` plugin to catch stale closures, conditional hooks, and undefined variables.

### Backend (Ruff)

```bash
cd backend
ruff check .          # Check for issues
ruff check --fix .    # Auto-fix issues
```

Configured for bug-catching rules only (E/F/B/S categories).

## Unit Tests

### Backend Tests

```bash
cd backend
pip install -r requirements-dev.txt   # runtime and test dependencies

# Run all tests
pytest

# Run with verbose output
pytest -v

# Run specific test file
pytest tests/test_certificates.py

# Run with coverage
pytest --cov=. --cov-report=term-missing
```

#### Test Files

| File | Coverage |
|------|----------|
| test_auth_methods.py | Login, logout, 2FA, method detection |
| test_account.py | Profile, password, API keys, 2FA, sessions |
| test_users.py | CRUD, bulk operations, roles |
| test_rbac.py | Permissions, custom roles |
| test_cas.py | CA CRUD, import, export, hierarchy |
| test_certificates.py | Cert lifecycle, export, revoke, renew |
| test_csrs.py | CSR create, sign, export |
| test_templates.py | Template CRUD, duplicate, import/export |
| test_settings.py | All settings categories |
| test_system.py | Database, HTTPS, backup, updates |
| test_dashboard.py | Stats, charts, activity |
| test_audit.py | Logs, export, cleanup |
| test_acme.py | ACME server, client, domains |
| test_crl.py | CRL generation, OCSP |
| test_crl_aki_rfc5280.py | RFC 5280 §5.2.1. CRL AKI = issuing CA SKI (#202/#203) |
| test_crl_rfc5280_profile.py | IDP/FreshestCRL/reasonCode profile (#204) |
| test_rfc5280_cert_crl_profile_gaps.py | CSR SKI/AKI, CA AIA, invalidityDate, unhold removeFromCRL |
| test_hsm.py | HSM providers, keys |
| test_sso_routes.py | SSO providers, sessions |
| test_mtls.py | mTLS settings, certificates |
| test_webauthn.py | WebAuthn credentials |
| test_truststore.py | Trust store CRUD |
| test_webhooks.py | Webhook CRUD, test |
| test_misc_routes.py | Search, reports, policies, groups, DNS |

#### Test Pattern

Each test file covers 3 levels per endpoint:
1. **Authentication**: 401 without auth
2. **Authorization**: 403 with wrong role (viewer testing admin endpoints)
3. **Happy path**: 200/201 with valid data

#### Test Infrastructure

- Session-scoped fixtures in `conftest.py` (shared SQLite temp DB)
- Factory helpers: `create_ca()`, `create_cert()`, `create_user()`
- CSRF disabled via `CSRF_DISABLED=true` environment variable
- No external dependencies (no Docker, no network)
- A test file leaves the shared tables and settings as it found them: new certificates, CAs, accounts and settings are removed for it, anything else fails it with `<file> left the shared tables changed: …`, naming each table or `system_config` key (`UCM_TEST_LEAK_MODE=warn` only warns)
- No test reaches outside the loopback, nor asks the resolver of `resolv.conf` (the `UCM_TEST_*` benches excepted): a resolution or a connection fails the test with `network guard: …` and the name or address, even if the product caught the error
- To fix such a failure, simulate the network (the `outside_unreachable` fixture, or a double of the call); `@pytest.mark.reaches_outside` lifts the guard for an opt-in test
- An SSH deploy target that is not local is always an unknown name, no fixture needed
- The guard does not see subprocesses or libraries with sockets of their own (libpq, gRPC)
- PostgreSQL mode: `UCM_TEST_APP_PG_URL` runs the same fixtures on PostgreSQL, see [testing/postgres-harness.md](testing/postgres-harness.md)
- A test that restores through a restore route calls `tests/restore_support.post_to_the_end`: it asks for the job with `Prefer: respond-async` and reads its final answer, so a loaded host past the route's bounded wait never turns it into a 202
- The CI deals the test files to its parts by measured duration (`scripts/ci/test-durations.txt`, longest first, each to the lightest part); when the parts drift apart, regenerate the file from the logs of both families of jobs, "Backend Tests (k/N)" and "Backend Tests (fault scenarios k/N)", with `scripts/ci/test_durations.py`
- The jobs "Backend Tests (k/N)" run every file but the fault scenarios, a file per worker (`--dist loadfile`); the jobs "Backend Tests (fault scenarios k/N)" run the files that `scripts/ci/fault-scenario-tests.txt` lists (`tests/test_package_leftover_retry_*.py`), test by test (`--dist load`), since one of these files lasts up to 24 minutes on one worker. On a push of `dev` they run only when a path that `scripts/ci/fault-scenario-paths.txt` lists (the whole backend but its tests, since the conftest imports the application, and the scenarios, their harness and helpers) changed since the commit before the push (`scripts/ci/impact.sh`), and only once the `tests.yml` of `main` runs them every night (`scripts/ci/nightly-scheduled.sh`: GitHub schedules the workflow of the default branch, `main`); every other run plays them, the nightly run of `dev` and every manual run included. A red fault job is replayed only by the next push that touches their paths, the nightly run or a manual run: a later push that touches none of them shows the job green with its steps skipped
- To replay a failed part, list its files as the job does, from `backend/`: `SHARD_EXCLUDE=../scripts/ci/fault-scenario-tests.txt ../scripts/ci/shard-tests.sh K 3` for "Backend Tests (K/3)", `../scripts/ci/shard-tests.sh K 7 ../scripts/ci/fault-scenario-tests.txt` for "Backend Tests (fault scenarios K/7)", then run `pytest -n 4 --dist loadfile` (`--dist load` for the fault scenarios) on that list. A test that fails in its part and passes alone depends on a file run before it on its worker: run the list without xdist (`-p no:xdist`) to keep the order, then halve the files before the failing one, keeping the failing file last, until one file is left. The list moves with `scripts/ci/test-durations.txt`: replay a part from the commit that failed.
- The PostgreSQL jobs have their own durations: `pg-app-durations.txt` for "Backend Tests (PostgreSQL app k/5)", `pg-marked-durations.txt` for "Backend Tests (PostgreSQL marked k/3)", which deals every test file and keeps the `postgres` ones; regenerate each, and `e2e-durations.txt`, with `scripts/ci/test_durations.py -o <file>` from the logs of those jobs
- A push of `dev` runs every job but the one-process suite and the HA bench, which run every night on `dev` (the HA bench once `main` carries the `tests.yml` that schedules it); on other branches the E2E job and the FIPS image build (`dev` and `main` only) are skipped too; a manual run of `tests.yml` runs the one-process suite and the fault scenarios (and the HA bench with `ha`), and the jobs of a push too with `full`, the FIPS image build excepted

#### Optional backends: SoftHSM, GSSAPI, Redis

Tests that need a system component carry a marker: `needs_softhsm`, `needs_gssapi` or `needs_redis` (`tests/optional_backends.py`). Without the component they are skipped; with `UCM_TEST_REQUIRE_SOFTHSM=1`, `UCM_TEST_REQUIRE_GSSAPI=1` or `UCM_TEST_REQUIRE_REDIS=1` a skip of a marked test fails instead. The CI job "Backend Tests (SoftHSM, GSSAPI, Redis)" installs the three and runs each marker with its variable set.

The Redis tests need the `redis-server` binary on the `PATH`, nothing else: each test run starts its own server on a Unix socket in its temporary directory (`--port 0`, no persistence) and stops it at the end; a system Redis, running or not, is never used.

```bash
cd backend
UCM_TEST_REQUIRE_REDIS=1 pytest -m needs_redis tests/
```

They run two applications on one Redis (sessions shared, closed and expired across both, Redis stopped and restarted), and three processes for the WebSocket events (two web processes with a Socket.IO client each, and one process that emits like the scheduler). The test of Redis taking precedence over the PostgreSQL session table needs `redis-server` and a PostgreSQL URL (`UCM_TEST_APP_PG_URL` or `UCM_TEST_PG_URL`) and is not marked `needs_redis`: run `pytest tests/test_redis_sessions_pg.py`. No CI job has Redis and PostgreSQL together, so CI skips it.

### Frontend Tests

```bash
cd frontend

# Run all tests
npm test

# Run with coverage
npm run test:coverage

# Run in watch mode (vitest watches when run in a terminal)
npm test
```

### Test Structure

```
frontend/src/
├── components/__tests__/          # shell, dialogs, shared components
├── components/atelier/__tests__/  # Atelier primitives (Facts, Breakable, tables)
├── pages/__tests__/               # one file per behaviour of a page
├── lib/__tests__/ and services/__tests__/
└── styles/__tests__/              # tokens, contrast, the copied mockup CSS
```

### Writing Tests

```jsx
import { render } from '@testing-library/react'
import { describe, it, expect } from 'vitest'
import { Breakable } from '../Breakable'

describe('Breakable', () => {
  it('lets a long name wrap after its separators', () => {
    const { container } = render(<p><Breakable text="pki.example.test" /></p>)
    expect(container).toHaveTextContent('pki.example.test')
    expect(container.querySelectorAll('wbr')).toHaveLength(2)
  })
})
```

## Release Smoke

The release smoke (`release-smoke.yml`, with `scripts/ci/package-smoke.sh` for the packages) is called by "Build & Release" on a tag before anything is published, so its definition and scripts are those of the tag, and every checkout names the tag `v<version>`. It boots the images that run pushed without a tag, pulled by their amd64 digest (standard and FIPS), and installs the packages from that run's artifacts. Only a green smoke lets the run tag the standard and FIPS images (both registries) and update the Docker Hub page, then create the GitHub release. The smoke boots the amd64 images only: the arm64 images are tagged without it. The standard and FIPS images are tagged by two jobs side by side, so if one of them fails after a green smoke, the other's tags are public while no release is created. A failed smoke, standard or FIPS, fails the run with none of these done; its "Nothing Published" job lists the untagged digests left on the registries, which the workflow does not delete, and the git tag stays. It can also be started by hand (workflow dispatch with the version), which checks out the same tag and runs that tag's scripts (`scripts/ci/release_version.py`, `scripts/ci/wait-health.sh`): a manual smoke only checks tags that carry them, and an earlier version is checked from its own release line. A "Build & Release" run started manually on a branch builds the packages and the images to check them, but pushes no image, publishes no release and calls no smoke.

Each package job and, on a tag, each image job writes the CycloneDX SBOM of what it built (`scripts/ci/sbom.py`, see [SBOM.md](SBOM.md)) and fails if it cannot. Each manifest job requires the SBOM of both architectures on the digests it is about to tag, and the release job checks every SBOM against its package file or image digest, the schema and `sbom-index.json` before it deletes or publishes an asset (`test_sbom.py`, `test_workflow_sbom.py`).

The release notes are the CHANGELOG section of the version, unless a written text `docs/releases/<version without -rcN>.md` exists (a release candidate shows the text of its version): that text then replaces the list, followed by links to the CHANGELOG and UPGRADE at the tag and the installation part. From 3.2 a stable needs that text: "Validate Release Tag" refuses the tag before anything is built, and a rehearsal only warns (`test_release_version.py`).

The `latest` and `latest-fips` image tags, and the "Latest" mark of the GitHub release, go to a stable version that no published stable tag exceeds: never to a release candidate, never to a maintenance release of an older line, never to a branch run (`scripts/ci/release_version.py latest`).

## E2E Tests

The end-to-end suite drives Chromium against a real instance: the backend of the checkout, a fresh SQLite database in a temporary directory, and the interface built by `npm run build`. One script sets it up, the same in the CI and on a workstation.

### Running

```bash
# From the repository root: builds the interface, starts UCM on a free loopback port,
# runs Playwright, stops UCM. The exit code is Playwright's.
bash scripts/ci/e2e.sh

# Arguments go to `playwright test`: one file, one test, a headed browser
bash scripts/ci/e2e.sh e2e/certificates.spec.ts
bash scripts/ci/e2e.sh -g "revoked" --headed
```

The script needs `python` (or `UCM_PYTHON`) with `backend/requirements.txt` installed, `npm`, and the system libraries of Chromium (`npx playwright install-deps chromium`, as root). It downloads Chromium with `npx playwright install chromium`, into `PLAYWRIGHT_BROWSERS_PATH` when set. It writes only under a temporary directory and under `frontend/` (`dist/`, `playwright-report/`, `test-results/`). The administrator password is generated for each run and handed to the tests. It refuses to run while a `.env` file sits at the root of the checkout: the backend loads it, so its database, Redis and keys would become those of the test instance.

### What it covers

One file per domain under `frontend/e2e/`; every test creates its own objects through the API and checks what the screen shows and what the API returns afterwards.

| File | Covers |
|------|--------|
| `auth.spec.ts` | Password sign-in, refused password, sign-out, a session ended by the server, French and dark mode kept across a reload |
| `navigation.spec.ts` | Every route of `src/navigation/registry.js` (detail routes with a created object) opens with a heading, no error screen and no console error; the legacy URLs; the side menu |
| `overview.spec.ts` | The overview cards load; a queue entry opens the object it names |
| `cas.spec.ts` | A root then an intermediate created on screen, seen in the hierarchy |
| `certificates.spec.ts` | Issue, the detail panel, renew, revoke (the next CRL lists the serial), PEM export |
| `csrs.spec.ts`, `templates.spec.ts`, `crl-ocsp.spec.ts` | CSR import and signing, template creation, CRL generation and OCSP switch |
| `protocols.spec.ts` | ACME, SCEP and EST settings saved and read back |
| `truststore.spec.ts` | A managed CA added to the trust store, the certificate decoder |
| `users.spec.ts` | An operator neither sees nor opens the administration pages (sent back to the overview); users, groups and custom roles created on screen |
| `settings.spec.ts`, `audit.spec.ts` | A general setting saved and read back; an action of the test found in the audit log |
| `key-recovery.spec.ts`, `account.spec.ts` | Key recovery with dual control; password change and TOTP enrollment |
| `backup-restore.spec.ts` | A backup created then restored on screen, with its report; runs alone, after the others, since a restore replaces the database |

The configuration is `frontend/playwright.config.ts`: Chromium only, no retry (a flaky test is fixed, not replayed), traces and screenshots kept on failure, English forced. A test marked `test.fail()` documents a known product defect, with its reason on the same line; it turns red once the defect is fixed, so the mark is removed then.

### Lab tests

`frontend/e2e/lab/` holds the tests that need external services (an ACME CA reachable on the Internet and a DNS provider). The configuration leaves them out unless `UCM_LAB=1` is set; they run against an instance prepared for them, never in the CI:

```bash
cd frontend
UCM_LAB=1 UCM_E2E_BASE_URL=https://ucm.example.test:8443 UCM_E2E_ADMIN_PASSWORD='...' \
  npx playwright test e2e/lab/acme-dns-preferred-chain.spec.ts
```

Without `UCM_E2E_MANAGED=1`, which only `scripts/ci/e2e.sh` sets, and always with `UCM_LAB=1`, the global setup changes no setting and the backup restore test does not run. The other tests still create objects and save settings: on a shared instance, name the lab files to run, as above.

## CI/CD Integration

The "End-to-end (browser k/3)" jobs of `tests.yml` run on pull requests, on each push of `dev`, and on a manual run with `full`. Each installs the dependencies and calls `scripts/ci/e2e.sh` with `UCM_E2E_PART=k/3`: its own instance and its share of the spec files, dealt by `scripts/ci/e2e-durations.txt`; `overview`, `mtls` and `restore` run on the last part. On failure the Playwright report, the traces and the server's whole logs are kept as the `e2e-report-k` artifact. To replay a part: `UCM_E2E_PART=k/3 bash scripts/ci/e2e.sh`. `backend/tests/test_workflow_e2e.py` pins when the job runs and what it runs.

## Troubleshooting

### The instance does not start

`scripts/ci/e2e.sh` prints the last lines of the server console, application log and access log when the instance is not healthy within 180 seconds or when a test fails.

### A test fails in the CI only

Download the `e2e-report-k` artifact and open a trace with `npx playwright show-trace <trace.zip>`; the console log of the job also holds the accessibility tree of the page at the failure.

### A request stays without an answer

`test-results/server/requests.log`, in the same artifact, gives the server's side of the trace, in UTC:

| Line | Meaning |
|------|---------|
| `accept`, `tls`, `close` | A connection, named by the browser's port |
| `req`, then `end` | A request received, then its status and duration; `req` alone was never answered |
| `stall` | The server ran nothing for more than half a second, with the code it was in |

A request of the trace with no `req` line never reached the server. `UCM_E2E_KEEP_LOGS=1` keeps these logs after a run that passed.
