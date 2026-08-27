# Jumia Vendor API authentication spike

This spike validates the current internal seller account with one read-only `GET /shops` request.
It does not enable listing, stock, price or order operations, and it is not the multi-tenant OAuth
connection used by the later SaaS release.

Jumia's current Vendor Center documentation describes two OAuth 2.0 application types. For the
internal store, use **Self Authorization**, the machine-to-machine option. The later customer-facing
application will use Authorization Code Flow with explicit seller interaction and managed,
encrypted token storage.

Official references:

- [Vendor API documentation](https://vendorcenter.jumia.com/api-docs/)
- [Jumia Vendor API authentication guide](https://file.jumia-global.com.cn/jumia/rich_text/d96d2019-7df2-4b86-b340-8327198efa06.pdf)
- [Jumia Vendor API Postman collection](https://www.postman.com/jumiagandalf/jumia-vendor-api/documentation/ggwctko/vendor-api-collection)

## Create the internal application

1. Sign in to [Jumia Vendor Center](https://vendorcenter.jumia.com/).
2. Open **Settings**, then **Manage Applications**.
3. Create a **Self Authorization** application.
4. Copy its client ID.
5. Generate and copy the refresh token. Treat it like a password.
6. Put the values in the local `.env`; never commit them:

```dotenv
JUMIA_API_CLIENT_ID=your-client-id
JUMIA_API_REFRESH_TOKEN=your-refresh-token
# Only set this if Vendor Center issued/requires it for the chosen application type.
JUMIA_API_CLIENT_SECRET=
```

Then run:

```bash
.venv/bin/market-crawler check-jumia-connection
```

A successful result contains only non-secret connection metadata, for example:

```json
{
  "active_country_codes": ["KE"],
  "authenticated": true,
  "business_client_codes": ["jumia-ke"],
  "kenya_available": true,
  "refresh_token_persisted": true,
  "shop_count": 1,
  "token_expires_in_seconds": 43200
}
```

Jumia returns a new refresh token during exchange. The command atomically stores it at
`.local/jumia/refresh_token` with user-only permissions, and that ignored file takes precedence over
the original `.env` value on later runs. The command never prints access tokens, refresh tokens,
client secrets, shop emails or shop IDs.

Do not copy these credentials into the crawler's GitHub Actions secrets. The near-free crawler tier
does not have the recovery and encrypted tenant-token controls required for seller credentials.
Before external sellers connect, implement Authorization Code callbacks, encrypted managed token
storage, token recovery and an audit trail as specified in Phase F.

## What this proves

A successful check proves only that:

- OAuth refresh succeeds against `https://vendor-api.jumia.com/token`;
- the resulting bearer token can read `/shops`;
- an active Kenyan business client is visible when `kenya_available` is `true`.

The published schema wraps the shop array in a `shops` property. The live endpoint observed during
the Kenyan connection spike returned that same shop structure as a top-level array. The diagnostic
accepts both response shapes while exposing only aggregate, non-identifying metadata.

It does not prove catalog, QC, stock, price or order scopes. Validate each of those separately with
read-only calls where available before implementing marketplace writes.

## Audit read capabilities

After the basic connection succeeds, run the non-mutating capability audit:

```bash
.venv/bin/market-crawler audit-jumia-capabilities
```

The audit exchanges one access token and makes five bounded `GET` requests. It checks shop access,
the first category page, at most one product with its QC/price data, at most one stock record, and
orders from a one-day historical Kenya window with a page size of one. Returned marketplace records
are discarded immediately. Output contains only endpoint status and response-shape validity.

The command exits with status `3` if authentication succeeded but one or more read capabilities are
unavailable. It never probes product creation, listing updates, price updates, stock updates or
order actions. Those write permissions require explicit Jumia confirmation or a safe sandbox test.

The founder's Kenyan Self Authorization application returned HTTP `200` with valid response shapes
for all five probes during the initial live audit. This confirms read access for that application;
it does not imply that external seller applications or write operations are approved.
