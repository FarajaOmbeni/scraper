# Private listing-image uploads

Listing image originals are stored in the existing private Cloudflare R2 bucket. Migration
`20260909_0018` adds `listing_image_assets`; every row carries the exact tenant, listing-project and
recommendation identity. The browser cannot supply an object key.

## Upload boundary

1. The browser accepts JPEG, PNG or WebP files up to 10 MB and calculates SHA-256 locally.
2. `POST /api/images` sends the signed-in Supabase bearer token to the Pages Function.
3. `begin_tenant_image_upload` checks tenant membership, allocates a project-bound key under
   `seller-images/<tenant>/<project>/originals/`, and records a pending original.
4. The function returns a content-type-bound R2 `PUT` URL that expires after ten minutes. R2 access
   credentials never enter the static bundle.
5. After the browser uploads directly to R2, the function performs an authenticated `HEAD`, checks
   content type and byte count, and only then marks the row `UPLOADED`.

The bucket remains private. The database retains the filename, byte count, content hash and R2 ETag
needed to audit the original before the next processing step.

## R2 CORS

Apply this policy to the bucket, replacing the origin. Add the local Pages development origin as a
second explicit entry when required.

```json
[
  {
    "AllowedOrigins": ["https://your-domain.example"],
    "AllowedMethods": ["GET", "PUT"],
    "AllowedHeaders": ["Content-Type"],
    "ExposeHeaders": ["ETag"],
    "MaxAgeSeconds": 3600
  }
]
```

## Pages bindings

Set these for production and preview environments:

- `NEXT_PUBLIC_SUPABASE_URL`
- `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`
- `R2_BUCKET`
- `R2_ENDPOINT_URL`
- `R2_ACCESS_KEY_ID` as an encrypted secret
- `R2_SECRET_ACCESS_KEY` as an encrypted secret

For local Pages Function development, copy `apps/web/.dev.vars.example` to `apps/web/.dev.vars` and
replace every placeholder. `.dev.vars` is ignored by Git.

The explicit `GET` origin allows the authenticated browser to download a short-lived private
original for local processing. It does not make the object or bucket public.
