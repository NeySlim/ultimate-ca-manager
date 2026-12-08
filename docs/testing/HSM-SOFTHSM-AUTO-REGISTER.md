# SoftHSM auto-register: test plan (PR #194)

## Problem

`auto_register_softhsm` wrote `library_path` / `pin` in `hsm_providers.config`, but
`PKCS11Provider` reads `module_path` / `user_pin`. The built-in **SoftHSM-Default**
provider failed **Test connection** with `module_path is required`.

## Fix summary

| Layer | Behaviour |
|-------|-----------|
| **New installs** | `auto_register_softhsm` stores canonical keys |
| **Upgrade from 2.x** | Migration 057 of 2.x rewrote legacy JSON in all `pkcs11` rows before the 2.254 pivot |
| **Startup** | `auto_register_softhsm` repairs existing SoftHSM-Default |
| **Runtime** | `PKCS11Provider` normalizes legacy aliases before validation |

## Automated regression tests

```bash
cd backend
pytest tests/test_pkcs11_config.py -v
pytest tests/test_hsm.py -q
```

Covers: normalization helper, provider legacy acceptance, auto-register keys,
startup repair.

## Manual test plan

### A. Fresh Docker deploy (SoftHSM enabled)

1. Deploy UCM image with `HSM_DEFAULT_PIN` set and SoftHSM token initialized.
2. Start application: logs should contain `Auto-registered SoftHSM provider 'SoftHSM-Default'`.
3. **Modules → Administration → HSM Management** → provider **SoftHSM-Default** shows library path and token label.
4. Click **Test connection** → expect success (not `module_path is required`).
5. DB check: `config` JSON contains `module_path` and `user_pin`, not `library_path` / `pin`.

### B. Startup repair of a legacy row

1. On a copy of production DB, insert or keep a row with legacy keys:
   ```json
   {"library_path": "/usr/lib/softhsm/libsofthsm2.so", "pin": "…", "token_label": "UCM-Default"}
   ```
2. Restart UCM: at startup, auto-registration rewrites the **SoftHSM-Default** row with canonical keys.
3. Re-read `hsm_providers.config` → canonical keys only.
4. **Test connection** in UI succeeds.

### C. Runtime fallback (any other PKCS#11 row)

1. A PKCS#11 row other than SoftHSM-Default still has `library_path` / `pin`.
2. **Test connection** should still work (`PKCS11Provider` normalizes legacy keys when it reads them).

## Lab validation (native Debian)

On your UCM host:

- SoftHSM2 installed; token **UCM-Default** in `/opt/ucm/data/softhsm/tokens/`
- `HSM_DEFAULT_PIN` in `/etc/ucm/ucm.env` → auto-register **SoftHSM-Default**
- `POST /api/v2/hsm/providers/1/test` → **Connection successful**

Full install procedure: [HSM-LAB-SOFTHSM-NATIVE.md](./HSM-LAB-SOFTHSM-NATIVE.md)

## Non-regression scope

- All existing `tests/test_hsm.py` (auth, CRUD, validation, OpenBao mappings).
- PKCS#11 providers created via API with `module_path` / `user_pin` unchanged.
- Non-PKCS#11 providers (Azure, GCP, OpenBao) unaffected.
