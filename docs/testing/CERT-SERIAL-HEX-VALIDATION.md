# Test plan: hex serial display (certificate details)

**Scope**: certificate details (Overview), **Serial number** field, computed by `serialHex` in `frontend/src/lib/certificateDetail.js`

---

## 1. Automated tests

### Frontend (Vitest)

```bash
cd frontend
npx vitest run src/lib/__tests__/certificateDetail.test.js
```

The `serialHex` case covers:

| Input | Expected |
|-------|----------|
| Decimal serial from the API (`256`) | `01:00` |
| Compact hex (`4a8b01`) | `4A:8B:01` |
| Hex with `:` and an odd length (`4A:8B:1`) | `04:A8:B1` |
| Empty or `null` | empty string |

---

## 2. Manual UI test

1. Open **Certificates** and select a certificate issued by UCM.
2. In the **Overview** of its details, the **Serial number** field shows the serial in colon-separated uppercase hex (e.g. `47:37:E6:35:30:D7:EA:91:39:2B:51:4E:34:55:DB:E2:2E:A1:D3:0B`). The decimal value is not displayed there.
3. Compare it with `openssl x509 -serial` on the PEM certificate.

---

## 3. Serial correspondence

The API returns `serial_number` as a decimal string; the interface shows it in hex.

| Decimal (API) | Hex (interface) |
|---------------|-----------------|
| `406584939640065587371689749107479415526363616011` | `47:37:E6:35:30:D7:EA:91:39:2B:51:4E:34:55:DB:E2:2E:A1:D3:0B` |
| `316154770811771731777519343495635219991455236293` | `37:60:DE:C7:AF:D7:7B:9A:B8:9D:86:BF:BD:08:D1:05:BA:A6:80:C5` |

OpenSSL verification:

```bash
openssl x509 -in cert.pem -noout -serial
# serial=4737E63530D7EA91392B514E3455DBE22EA1D30B  → same value without the ':'
```
