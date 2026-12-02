# Shopy API

REST examples for the web client (C-001). The full schema is served by the api at
`/docs` and `/openapi.json`. The assistant WebSocket (C-002) is described in
[Assistant WebSocket (protocol v1)](#assistant-websocket-protocol-v1).

Built so far: `GET /health`, the auth routes and `GET /me` (GH-4); the admin product
and variant routes (GH-6); the admin index routes (GH-15); `GET`/`PUT /me/preferences`
(GH-20); `GET /products/{id}`, `GET /products/{id}/images` and `WS /ws/assistant`
(GH-26).

## Conventions

- JSON bodies only (`Content-Type: application/json`); unknown fields are rejected
  with 422, reported as `"field": "body"` (the unknown name is not echoed).
- **Access token:** a JWT (HS256, 15 min) in `Authorization: Bearer <token>`. It
  carries only the user ID; the role is read from the database on every request.
- **Refresh token:** an opaque token in the `refresh_token` cookie, sent only to
  `/auth/*`:
  `refresh_token=<token>; HttpOnly; Max-Age=2592000; Path=/auth; SameSite=strict; Secure`.
  30 days, renewed on every refresh (sliding). The server stores only its SHA-256.
- **CORS:** only `APP_ORIGIN`, with credentials; methods GET, POST, PUT, PATCH,
  DELETE; headers `Authorization`, `Content-Type`. The client sends requests to
  `/auth/*` with `credentials: "include"`.
- **`202 Accepted`** means the work is queued in the outbox, not done: the worker
  rebuilds the index chunks later, and only text that changed costs an embedding call.
- **Token body** (register, login, refresh):

```json
{"access_token": "eyJhbGciOiJIUzI1NiIs…", "token_type": "bearer", "expires_in": 900}
```

### Errors
Every error uses one envelope. `fields` appears only on validation errors (422); the
submitted input is never sent back. One exception: a CORS preflight that is not
allowed gets Starlette's `400` with a plain-text body such as `Disallowed CORS origin`
(no input echoed; the browser never shows that body to the page).

```json
{"error": {"code": "validation_error", "message": "Invalid input.",
           "fields": [{"field": "email", "message": "Invalid email address."}]}}
```

| Status | `code` | When |
|---|---|---|
| 422 | `validation_error` | invalid body, query or path parameter; unknown field; malformed JSON; an unknown `category_id` (admin) |
| 401 | `invalid_credentials` | login with a wrong email or password (one generic answer) |
| 401 | `unauthorized` | missing, invalid or expired access token (`WWW-Authenticate: Bearer`); invalid refresh cookie |
| 403 | `forbidden` | a customer on `/admin` |
| 404 | `not_found` | unknown route; an unknown product or variant ID in the path (admin); an unknown product, or another store's (`/products`) |
| 405 | `method_not_allowed` | wrong method |
| 409 | `email_taken` | register with an email that exists (case-insensitive) |
| 409 | `sku_taken` | a variant SKU that another variant already has (admin) |
| 429 | `rate_limited` | a rate limit is reached (`Retry-After: <seconds>`) |

### Rate limits
Fixed windows, counted in the api process's memory: they reset when the api restarts
and are only correct with one api process. The key is the client address the api
sees; no forwarded header is trusted (production topology: Q-014). No account is ever
locked: a limit ends with its window.

| Route | Limit |
|---|---|
| `POST /auth/login` | 20 attempts per IP per 15 min, and 5 failed attempts per email per 15 min (the 6th attempt gets 429, even with the right password; attempts still in progress count, so parallel requests cannot get past the limit) |
| `POST /auth/register` | 5 per IP per hour (invalid requests count) |
| `POST /auth/refresh` | 60 per IP per minute |
| `POST /auth/logout` | 60 per IP per minute (a bucket of its own) |
| `POST /webauthn/register/options`, `POST /webauthn/register/verify` | 30 per IP per 15 min, both routes together (invalid requests count) |
| `POST /proposals/{id}/screen-confirm`, `/webauthn/options`, `/webauthn/verify` | 30 per IP per 15 min, the three routes together (invalid requests count) |

## Auth

### `POST /auth/register`
Creates a customer and signs them in. The email is trimmed and lowercased (at most 254
characters). Password: 8–128 characters, at least one uppercase letter and one digit
(0–9). A `role` field is rejected: admins exist only through the seed.

```http
POST /auth/register
Content-Type: application/json

{"email": "ana@example.ro", "password": "<password>"}
```

`201 Created` with the token body and `Set-Cookie: refresh_token=…`.
Errors: 409 `email_taken`, 422 `validation_error`, 429.

```json
{"error": {"code": "validation_error", "message": "Invalid input.",
           "fields": [{"field": "password", "message": "Password must contain at least one uppercase letter and one digit."}]}}
```

### `POST /auth/login`

```http
POST /auth/login
Content-Type: application/json

{"email": "ana@example.ro", "password": "<password>"}
```

`200 OK` with the token body and `Set-Cookie: refresh_token=…`. A wrong password and
an unknown email get the same answer:

```json
{"error": {"code": "invalid_credentials", "message": "Invalid email or password."}}
```

### `POST /auth/refresh`
No body, no access token: only the cookie. Rotates the refresh token (the old one is
revoked) and returns a new access token.

```http
POST /auth/refresh
Cookie: refresh_token=<token>
```

`200 OK` with the token body and a new `Set-Cookie: refresh_token=…`.
A missing, unknown or expired cookie gets 401 `unauthorized` and clears it:
`Set-Cookie: refresh_token=""; expires=<now>; HttpOnly; Max-Age=0; Path=/auth; SameSite=strict; Secure`.
A revoked token presented again (already rotated or logged out) is treated as stolen:
401, and every active refresh token of that user is revoked (all devices signed out).
Two tabs refreshing with the same cookie at once trigger this too.

### `POST /auth/logout`
Only the cookie. Revokes that refresh token and clears the cookie. Always
`204 No Content`, also without a cookie or with an invalid one. Access tokens already
issued stay valid until they expire (at most 15 min); the client drops its copy.

```http
POST /auth/logout
Cookie: refresh_token=<token>
```

## Me

### `GET /me`

```http
GET /me
Authorization: Bearer <access token>
```

```json
{"id": 1, "email": "ana@example.ro", "role": "customer", "created_at": "2026-11-19T10:15:00.123456Z"}
```

Without a valid token: 401 `unauthorized` with `WWW-Authenticate: Bearer`.

### `GET /me/preferences`
The caller's saved sizes (per category slug) and preferred brands; any signed-in
role. No route takes a user id: the user always comes from the token. Before the
first save the answer is empty (nothing is written):

```http
GET /me/preferences
Authorization: Bearer <access token>
```

```json
{"sizes": {}, "preferred_brands": []}
```

### `PUT /me/preferences`
Replaces both fields (both required); the first save creates them. Answers `200 OK`
with what was saved. Values are trimmed; brands are kept as sent (no dedupe, no
catalog check). Limits: `sizes` keys are the five category slugs, each size 1–50
characters; at most 20 brands, each 1–100 characters. The assistant's product search
reads them on every search: the size only when the customer names that category, the
brands to rank their products first.

```http
PUT /me/preferences
Authorization: Bearer <access token>
Content-Type: application/json

{"sizes": {"clothing": "M", "home": "Mare"}, "preferred_brands": ["Nike", "Nivea"]}
```

```json
{"sizes": {"clothing": "M", "home": "Mare"}, "preferred_brands": ["Nike", "Nivea"]}
```

```json
{"error": {"code": "validation_error", "message": "Invalid input.",
           "fields": [{"field": "sizes", "message": "Sizes must map a category slug (clothing, laundry-and-cleaning, cosmetics-and-personal-care, small-electronics, home) to a size of 1 to 50 characters."}]}}
```

## Addresses

The caller's own delivery addresses; no route takes a user id, and another user's
address id is `404 not_found`. The first address becomes the default; the default
moves only through `POST /me/addresses/{id}/default`; deleting the default makes the
remaining address with the lowest id the default. Addresses are never added by
voice. Limits: `label` optional, 1–50 characters; `full_name` 1–100; `phone` 1–30;
`street` 1–200; `city`, `county` 1–100; `postal_code` six digits. Values are
trimmed; unknown fields (including `is_default`) are a 422.

### `GET /me/addresses`

```json
[{"id": 3, "label": "Acasă", "full_name": "Elena Dobre", "phone": "0700 000 001",
  "street": "Strada Teilor nr. 14, ap. 5", "city": "Cluj-Napoca", "county": "Cluj",
  "postal_code": "400123", "is_default": true}]
```

### `POST /me/addresses`
`201 Created` with the address (the shape above).

```http
POST /me/addresses
Authorization: Bearer <access token>
Content-Type: application/json

{"label": "Birou", "full_name": "Elena Dobre", "phone": "0700 000 002",
 "street": "Bulevardul Eroilor nr. 27", "city": "Cluj-Napoca", "county": "Cluj",
 "postal_code": "400129"}
```

### `PATCH /me/addresses/{id}`
Only the fields sent change (`label` may be `null`); `200 OK` with the address.

### `POST /me/addresses/{id}/default`
`200 OK` with the address, now `is_default: true`; the previous default is cleared.

### `DELETE /me/addresses/{id}`
`204 No Content`.

## Payment methods

Cards are added only in Settings with the Stripe Payment Element (D-016), never by
voice. The server stores only Stripe's payment method id, brand, last4, expiry and
the primary flag, and never returns a Stripe id. The first card is primary.
Stripe failures are `502 payments_error`; without a Stripe test key on the server
the routes that call Stripe answer `503 payments_unavailable`.

### `POST /me/payment-methods/setup-intent`
Creates the caller's Stripe Customer on first use, then a SetupIntent for a card.
The client confirms it with Stripe.js (`stripe.confirmSetup`).

```json
{"client_secret": "seti_…_secret_…"}
```

### `POST /me/payment-methods`
After the client confirmed the SetupIntent: the server reads it from Stripe and
saves its card when it succeeded for the caller's own Customer. `201 Created`, or
`200 OK` with the same card when it was already saved. A SetupIntent of another
Customer is `404 not_found`; one that has not succeeded is `409 setup_not_succeeded`.

```http
POST /me/payment-methods
Authorization: Bearer <access token>
Content-Type: application/json

{"setup_intent_id": "seti_1Abc"}
```

```json
{"id": 4, "brand": "visa", "last4": "4242", "exp_month": 12, "exp_year": 2034, "is_primary": true}
```

### `GET /me/payment-methods`
The caller's cards (the shape above), by id.

### `POST /me/payment-methods/{id}/primary`
`200 OK` with the card, now primary; the previous primary is cleared.

### `DELETE /me/payment-methods/{id}`
Detaches the card in Stripe, then deletes it: `204 No Content`. If Stripe fails the
card stays (`502 payments_error`). Deleting the primary makes the remaining card with
the lowest id primary.

## Passkeys (WebAuthn registration)

A customer registers a passkey (Face ID or the iPhone passcode) before the first
order. The server uses py_webauthn 3.x; the relying party comes from
`WEBAUTHN_RP_ID`, `WEBAUTHN_RP_NAME` and `WEBAUTHN_ORIGIN` (the api does not start
without them). Every challenge is 32 random bytes, valid 5 minutes and single use: it
is spent by the first verify that presents it, even when that verify fails. Any
verification failure (unknown, reused, expired or another user's challenge, wrong
origin or RP ID, user not verified, bad signature or attestation) is
`400 webauthn_invalid` with a fixed message.

### `POST /webauthn/register/options`
No body. Returns `PublicKeyCredentialCreationOptionsJSON` for
`navigator.credentials.create()` (`startRegistration({optionsJSON})` in
`@simplewebauthn/browser`). The caller's own passkeys are in `excludeCredentials`.

```json
{
  "rp": {"name": "Shopy", "id": "localhost"},
  "user": {"id": "AAAAAAAAAAc", "name": "ana@example.ro", "displayName": "ana@example.ro"},
  "challenge": "q3V5o0cQb7Jv8iF7c9xQ0bqvZk7bYb1g3f0bE9lZ2Ow",
  "pubKeyCredParams": [{"type": "public-key", "alg": -7}, {"type": "public-key", "alg": -257}],
  "timeout": 300000,
  "excludeCredentials": [],
  "authenticatorSelection": {"authenticatorAttachment": "platform", "residentKey": "preferred", "requireResidentKey": false, "userVerification": "required"},
  "attestation": "none"
}
```

### `POST /webauthn/register/verify`
The browser's `RegistrationResponseJSON`, as `create()` (or `startRegistration`)
returns it; unknown fields are `422`. `201 Created` with the passkey; a credential
already registered (by anyone) is `409 credential_exists`.

```http
POST /webauthn/register/verify
Authorization: Bearer <access token>
Content-Type: application/json

{
  "id": "mH3k…", "rawId": "mH3k…", "type": "public-key",
  "authenticatorAttachment": "platform", "clientExtensionResults": {},
  "response": {"clientDataJSON": "eyJ0eXBlIjoid2ViYXV0aG4uY3JlYXRlIi…", "attestationObject": "o2NmbXRkbm9uZW…", "transports": ["internal", "hybrid"]}
}
```

```json
{"id": 3, "transports": ["internal", "hybrid"], "created_at": "2026-11-30T15:02:11.512Z", "last_used_at": null}
```

### `GET /me/passkeys`
The caller's passkeys (the shape above), by id. No credential id, no public key.

### `DELETE /me/passkeys/{id}`
`204 No Content`. Another user's passkey is `404 not_found`. The last passkey may be
deleted; an order then needs a new one (P4d).

## Proposals (confirmation and Face ID)

GH-36 (brief §12.3–§12.6). Every route needs `Authorization: Bearer <access>`; a
proposal of another user is 404 `not_found`. The three routes share one limit per
IP (30 per 15 minutes). Nothing reaches `PLACING` without a verified assertion.

| Code | Status | When |
|---|---|---|
| `webauthn_invalid` | 400 | the assertion does not verify (signature, challenge, origin, RP ID, user verification, sign count, a passkey of another user, a spent or expired challenge) |
| `proposal_not_open` | 409 | the proposal is not in a state this route accepts |
| `proposal_expired` | 409 | the proposal passed `expires_at`; it is now `EXPIRED` |
| `proposal_invalidated` | 409 | a price, stock, variant or card changed; it is now `INVALIDATED`; `error.changes` lists what |
| `proposal_hash_mismatch` | 409 | the proposal rows no longer hash to the challenge's hash; nothing changes |

```json
{"error": {"code": "proposal_invalidated", "message": "A price, stock or card changed since the proposal.",
  "changes": [{"variant_id": 31, "name": "Hanorac Nike", "field": "price", "was": 24999, "now": 26999}]}}
```

`field` is `price`, `stock` (`was` = stock at proposal) or `unavailable` (archived;
`was` and `now` null); a card that is gone is `{"field": "payment_method"}`.

### `POST /proposals/{id}/screen-confirm`
The on-screen tap, from `PROPOSED` or `SCREEN_FALLBACK`. Revalidates, then
`AWAITING_BIOMETRIC`.

```json
{"proposal_id": 7, "status": "AWAITING_BIOMETRIC", "expires_at": "2026-11-30T16:25:00Z"}
```

### `POST /proposals/{id}/webauthn/options`
Only in `AWAITING_BIOMETRIC`. Stores a single-use challenge = SHA-256(proposal hash ‖
32-byte nonce), 5 minutes, and returns `PublicKeyCredentialRequestOptionsJSON` for
`navigator.credentials.get()`:

```json
{"challenge": "q8f…", "timeout": 300000, "rpId": "app.test",
 "allowCredentials": [{"id": "AbC…", "type": "public-key", "transports": ["internal"]}],
 "userVerification": "required"}
```

### `POST /proposals/{id}/webauthn/verify`
Body: the `AuthenticationResponseJSON` of `navigator.credentials.get()` (`id`, `rawId`,
`type`, `response {clientDataJSON, authenticatorData, signature, userHandle?}`,
`authenticatorAttachment?`, `clientExtensionResults?`). The challenge is spent before
it is checked. On success the assertion is stored in `order_confirmations`, the order
is written (status `PLACING`, the stock taken) and, after that commit, its Stripe
PaymentIntent is created (key: the proposal id; currency `ron`):

```json
{"proposal_id": 7, "status": "PLACING", "order_id": 12, "payment": {"status": "succeeded"}}
```

The card needs 3-D Secure: `"payment": {"status": "requires_action", "client_secret":
"pi_…_secret_…"}` (the client finishes it with Stripe.js). Declined:
`{"proposal_id": 7, "status": "PAYMENT_FAILED", "order_id": 12, "payment": {"status":
"declined"}}`, the stock given back and `order.payment_failed` pushed. The order
becomes `PLACED` when the `payment_intent.succeeded` webhook arrives. Errors besides
the ones above: `503 payments_unavailable` (no payments provider; checked before the
challenge is spent), `502 payments_error` (Stripe failed otherwise; the order stays
`PLACING`).

A `cancellation` proposal (GH-38) moves its order from `PLACED` to `CANCELLING`
instead, then refunds its PaymentIntent (key `cancel-<proposal id>`); a successful
refund cancels the order (stock back), sends one Romanian email and pushes
`order.cancelled`:

```json
{"proposal_id": 9, "status": "CANCELLED", "order_id": 12, "refund": {"status": "succeeded"}}
```

The order is no longer `PLACED` (e.g. shipped): `409 proposal_invalidated` with
`"changes": [{"field": "order_status", "was": "PLACED", "now": "SHIPPED"}]`, no refund.
The refund fails: `502 payments_error`, the order stays `CANCELLING`.

## Orders

### `GET /me/orders`
The caller's orders, newest first:

```json
[{"id": 12, "status": "PLACED", "total_minor": 64998, "created_at": "2026-12-01T10:00:00Z", "placed_at": "2026-12-01T10:00:03Z"}]
```

### `GET /me/orders/{id}`
One of the caller's orders (another user's: `404 not_found`):

```json
{"id": 12, "status": "PLACED",
 "items": [{"variant_id": 3, "name": "Hanorac Nike Club", "quantity": 2, "unit_price_minor": 24999}],
 "subtotal_minor": 49998, "shipping_minor": 0, "total_minor": 49998,
 "address": {"label": "Acasă", "full_name": "Ana Popescu", "phone": "+40712345678", "street": "Str. Lalelelor 5", "city": "Cluj-Napoca", "county": "Cluj", "postal_code": "400001"},
 "payment_method": {"brand": "visa", "last4": "4242"},
 "delivery_estimate": "2–4 zile lucrătoare",
 "created_at": "2026-12-01T10:00:00Z", "placed_at": "2026-12-01T10:00:03Z"}
```

## Products

For any signed-in user (customer or admin). One store in v1: a product of another
store is 404 like an unknown one. Prices (`price_minor`, in bani) and `stock` are read
from the database at every request. `rating_avg` is a string with two decimals, or
`null` before the first review. IDs in the path are integers 1…2^63−1, anything else
is 422; an unknown ID is 404 `not_found` (`"Product not found."`). Without a valid
token: 401 `unauthorized`.

### `GET /products/{id}`
The product card (the same fields `ui.show_products` carries) plus `category`,
`description` and `attributes`. Variants are ordered by id.

```http
GET /products/12
Authorization: Bearer <access token>
```

```json
{"id": 12, "name": "Hanorac Nike", "brand": "Nike", "rating_avg": "4.30", "rating_count": 12,
 "variants": [{"id": 31, "attributes": {"size": "S", "color": "negru"}, "price_minor": 24999, "stock": 5},
              {"id": 32, "attributes": {"size": "M", "color": "negru"}, "price_minor": 24999, "stock": 0}],
 "category": {"slug": "clothing", "name": "Îmbrăcăminte"},
 "description": "Hanorac cu glugă. Material moale și cald.",
 "attributes": {"material": "bumbac"}}
```

### `GET /products/{id}/images`
The product's images ordered by `position`, then id; an empty list when it has none.
No URL and no storage key: the app loads `GET /images/{id}` (Q-019).

```http
GET /products/12/images
Authorization: Bearer <access token>
```

```json
{"product_id": 12, "images": [{"id": 5, "alt_text": "Față", "position": 1},
                              {"id": 6, "alt_text": null, "position": 2}]}
```

### `GET /images/{id}`
The image bytes from object storage (GH-53), no auth (an `<img>` sends no token), with
its content type (`image/svg+xml` for the seed images) and `Cache-Control: public,
max-age=86400`. An unknown id, another store's image or a missing object is a 404
`not_found`.

## Admin · products

Every `/admin` route needs an admin: no token gets 401 `unauthorized`, a customer gets
403 `forbidden`. The role is checked before the body is validated, so a customer
never learns what a valid body looks like (only body text that is not JSON at all gets
its 422 first). No images (Q-001), reviews or categories here.

- **IDs** in the path are integers 1…2^63−1; anything else (`0`, `-1`, `abc`) is 422.
  An ID that no row has is 404 `not_found` (`"Product not found."` or
  `"Variant not found."`). A variant is found only under its own product:
  `/admin/products/2/variants/7` is 404 when variant 7 belongs to product 1.
- **Writable fields.** Product: `category_id`, `brand`, `name`, `description`,
  `attributes`. Variant: `sku`, `attributes`, `price_minor`, `stock`. Everything else
  (`id`, `store_id`, `product_id`, `rating_avg`, `rating_count`, `version`) is an
  unknown field: 422 under `"field": "body"`. `store_id` is always the store's own.
- **Text** (`brand`, `name`, `description`, variant attribute values) is trimmed and
  must not be empty; there is no maximum length.
- **`category_id`** must be a category of the store; otherwise 422 under
  `category_id` (`"Unknown category."`).
- **`attributes`** is replaced whole on PATCH, never merged. Keys match
  `^[a-z][a-z0-9_]*$`. Product values: text, whole number, `true`/`false`, or a list
  of text. Variant values: non-empty text. Any problem is one 422 under
  `attributes`; the bad key is never named. `{}` is valid.
- **`price_minor`** (bani, VAT included) and **`stock`**: integers 0…2147483647.
  `"100"`, `1.5`, `100.0` and `true` are not integers (422).
- **`sku`**: `^[A-Z0-9]+(-[A-Z0-9]+)*$`, unique across all variants (409 `sku_taken`).
- **PATCH** sends only the fields to change; `{}` is valid and changes nothing.
  `null` is rejected (422 `"must not be null"`), although `/docs` shows the PATCH
  fields as nullable. No `If-Match`: the last write wins.
- **Versions** go up by one in SQL, and only when a value really changes (sending a
  field with its current value, or attributes in another key order, changes nothing;
  `1` → `true` is a change). Every response carries `version`.

| Change | `products.version` | variant `version` |
|---|---|---|
| a product field | +1 | — |
| a variant created or deleted | +1 | — |
| a variant's `sku` or `attributes` | +1 | — |
| a variant's `price_minor` or `stock` | — | +1 |
| `{}` or the same values | — | — |

- **DELETE** is permanent. Deleting a product deletes its variants, images and reviews
  with it. The last variant of a product may be deleted. Both answer
  `204 No Content`.

### `GET /admin/products`
`limit` 1–100 (default 50) and `offset` (default 0), ordered by `id`; no search or
filters. Items have no `variants`. `rating_avg` is a string with two decimals, or
`null` while the product has no reviews.

```http
GET /admin/products?limit=2&offset=0
Authorization: Bearer <access token>
```

```json
{"items": [{"id": 1, "store_id": 1, "category_id": 1, "brand": "Nike",
            "name": "Hanorac Nike Club", "description": "Hanorac cu glugă reglabilă.",
            "attributes": {"material": "bumbac", "fit": "regular"},
            "rating_avg": "4.30", "rating_count": 7, "version": 3,
            "updated_at": "2026-11-26T10:15:00.123456Z"},
           {"id": 2, "…": "…"}],
 "total": 200}
```

A bad `limit` or `offset` is reported with its location:

```json
{"error": {"code": "validation_error", "message": "Invalid input.",
           "fields": [{"field": "query.limit", "message": "Input should be less than or equal to 100"}]}}
```

### `POST /admin/products`
Every writable field is required. The product starts without variants (add them with
`POST /admin/products/{id}/variants`), with `version` 1.

```http
POST /admin/products
Authorization: Bearer <access token>
Content-Type: application/json

{"category_id": 1, "brand": "Nike", "name": "Hanorac Nike Club",
 "description": "Hanorac cu glugă reglabilă.",
 "attributes": {"material": "bumbac", "fit": "regular"}}
```

`201 Created` with the product detail:

```json
{"id": 201, "store_id": 1, "category_id": 1, "brand": "Nike", "name": "Hanorac Nike Club",
 "description": "Hanorac cu glugă reglabilă.",
 "attributes": {"material": "bumbac", "fit": "regular"},
 "rating_avg": null, "rating_count": 0, "version": 1,
 "updated_at": "2026-11-26T10:15:00.123456Z", "variants": []}
```

```json
{"error": {"code": "validation_error", "message": "Invalid input.",
           "fields": [{"field": "category_id", "message": "Unknown category."}]}}
```

### `GET /admin/products/{id}`
The product detail: the list item plus its `variants`, ordered by `id`.

```json
{"id": 1, "store_id": 1, "category_id": 1, "brand": "Nike", "name": "Hanorac Nike Club",
 "description": "Hanorac cu glugă reglabilă.", "attributes": {"material": "bumbac"},
 "rating_avg": "4.30", "rating_count": 7, "version": 3,
 "updated_at": "2026-11-26T10:15:00.123456Z",
 "variants": [{"id": 1, "product_id": 1, "sku": "CLO-001-NEGRU-M",
               "attributes": {"size": "M", "color": "negru"},
               "price_minor": 24999, "stock": 17, "version": 1}]}
```

```json
{"error": {"code": "not_found", "message": "Product not found."}}
```

### `PATCH /admin/products/{id}`
Any subset of the writable product fields; answers `200 OK` with the product detail.

```http
PATCH /admin/products/1
Authorization: Bearer <access token>
Content-Type: application/json

{"name": "Hanorac Nike Club Fleece", "attributes": {"material": "bumbac", "fit": "oversize"}}
```

```json
{"error": {"code": "validation_error", "message": "Invalid input.",
           "fields": [{"field": "attributes", "message": "Attributes must map lowercase keys (a-z, 0-9, _) to text, whole numbers, true/false or lists of text."}]}}
```

### `DELETE /admin/products/{id}`
`204 No Content`; the variants, images, reviews and cart lines go with it. When an
order proposal references any of its variants (archived or not): `409`.

```json
{"error": {"code": "product_referenced", "message": "An order proposal references a variant of this product."}}
```

### `GET /admin/products/{id}/variants`
A plain array of the product's variants, ordered by `id` (`[]` when it has none).

```json
[{"id": 1, "product_id": 1, "sku": "CLO-001-NEGRU-M",
  "attributes": {"size": "M", "color": "negru"},
  "price_minor": 24999, "stock": 17, "version": 1}]
```

### `POST /admin/products/{id}/variants`
Every writable field is required. `201 Created` with the variant (`version` 1); the
product's `version` goes up by one.

```http
POST /admin/products/1/variants
Authorization: Bearer <access token>
Content-Type: application/json

{"sku": "CLO-001-NEGRU-L", "attributes": {"size": "L", "color": "negru"},
 "price_minor": 24999, "stock": 12}
```

```json
{"error": {"code": "sku_taken", "message": "This SKU is already in use."}}
```

### `PATCH /admin/products/{id}/variants/{variant_id}`
Any subset of the writable variant fields; `200 OK` with the variant. A new price or
stock bumps the variant's `version`; a new `sku` or `attributes` bumps the product's.

```http
PATCH /admin/products/1/variants/1
Authorization: Bearer <access token>
Content-Type: application/json

{"price_minor": 19999}
```

```json
{"id": 1, "product_id": 1, "sku": "CLO-001-NEGRU-M",
 "attributes": {"size": "M", "color": "negru"},
 "price_minor": 19999, "stock": 17, "version": 2}
```

```json
{"error": {"code": "validation_error", "message": "Invalid input.",
           "fields": [{"field": "price_minor", "message": "Input should be less than or equal to 2147483647"}]}}
```

### `DELETE /admin/products/{id}/variants/{variant_id}`
`204 No Content`; the product's `version` goes up by one. A variant an order proposal
references is archived instead of deleted (Q-017): it stays for the proposal, its
cart lines are removed, and it disappears from every list, detail, search and tool;
reading or writing it again is a `404`.

```json
{"error": {"code": "not_found", "message": "Variant not found."}}
```

## Admin · index

The same admin rules as above: no token gets 401 `unauthorized`, a customer gets 403
`forbidden`; IDs in the path are integers 1…2^63−1 (otherwise 422), and an unknown
product is 404 `not_found` (`"Product not found."`). The two POSTs take no body; one
sent is ignored. Both answer `202 Accepted` and only add outbox rows (reason `full`).

### `POST /admin/reindex`
Enqueues every product, every product's reviews and every policy. It always enqueues,
even when rows are already pending; the worker skips text that has not changed, so a
repeat adds rows but makes no paid call.

```http
POST /admin/reindex
Authorization: Bearer <access token>
```

`202 Accepted`:

```json
{"enqueued": 405}
```

### `POST /admin/products/{id}/reindex`
Enqueues the product and its reviews. The product's `version` does not change.

`202 Accepted`:

```json
{"enqueued": 2}
```

```json
{"error": {"code": "not_found", "message": "Product not found."}}
```

### `GET /admin/index-status`
Paged as `GET /admin/products`: `limit` 1–100 (default 50) and `offset` (default 0),
ordered by product `id`, with `total` (every product); a bad `limit` or `offset` is
422 under `query.limit` / `query.offset`. No filters.

```http
GET /admin/index-status?limit=2&offset=0
Authorization: Bearer <access token>
```

```json
{"items": [{"product_id": 1, "name": "Hanorac Nike Club", "current_version": 3,
            "indexed_version": 3, "up_to_date": true,
            "product": {"pending": 0, "given_up": 0, "last_error": null},
            "reviews": {"chunks": 2, "pending": 0, "given_up": 0, "last_error": null}},
           {"product_id": 2, "name": "Espressor Philips", "current_version": 2,
            "indexed_version": 1, "up_to_date": false,
            "product": {"pending": 1, "given_up": 0, "last_error": "daily cost cap reached"},
            "reviews": {"chunks": 1, "pending": 0, "given_up": 0, "last_error": null}}],
 "total": 200,
 "summary": {"products": 200, "up_to_date": 198, "outdated": 1, "not_indexed": 1,
             "pending_rows": 1, "given_up_rows": 0}}
```

- **`indexed_version`** is the version in the product's index chunk; `null` = never
  indexed. `up_to_date` is true only when it equals `current_version`.
- **`product`** and **`reviews`** count the outbox rows of each source that are not
  done. `pending`: waiting or retrying (fewer than 5 failed attempts; this includes
  rows held back by the cost cap or missing configuration). `given_up`: 5 failed
  attempts, counted only until a later row of that source finishes (a new reindex is
  the retry). `reviews.chunks` is the number of the product's review chunks.
- **`last_error`** is the error of the newest unfinished row of that source (`null`
  when it has not failed yet, or when every row is done): plain text, at most 500
  characters, returned as written by the worker; render it as text, never as HTML.
- **`summary`** covers every product and every outbox row, policies and deleted
  products included, not just the page. `outdated`: indexed at another version;
  `not_indexed`: no product chunk.

## Assistant WebSocket (protocol v1)

`WS /ws/assistant` (C-002): a text conversation with the assistant. Every message is
one JSON text frame with `type` and `v: 1`; turn messages carry the client's
`turn_id`. Voice (`audio.*`), confirmation and order events arrive with later
phases.

### Connect
- The `Origin` header must equal `APP_ORIGIN`; otherwise the handshake is refused
  (close code `4403`, before the socket opens; the browser sees a failed connection).
- After it opens, the first successful message must be `session.start` within 10
  seconds; otherwise the server closes the socket with code `4401`. An invalid,
  expired or unknown user's token closes it with `4401` at once. Until then the
  socket answers `error no_session` (or `invalid_message`) and stays open.
- The token is checked once: the session may outlive it (15 minutes). A reconnect is
  a new session with no memory of the old one; several sockets per user are allowed.
  There is no acknowledgement event: the first turn shows that the session works.

```json
{"type": "session.start", "v": 1, "access_token": "eyJhbGciOiJIUzI1NiIs…"}
```

### Client → server

| `type` | Fields | Rules |
|---|---|---|
| `session.start` | `access_token` (1–2048 characters), `resume` (optional bool, default false; D-026) | once per socket; a second one gets `error session_already_started`; `resume: true` continues the user's latest conversation if it was active within 24 h (else a new one) and the server answers `conversation.history` |
| `conversation.new` | none | D-026 (New chat): stops the running turn, ends this conversation and starts an empty one (new cart); the server answers `conversation.history` with no messages |
| `text.utterance` | `turn_id` (UUID string, sent back as written), `text` (1–500 characters after trimming), `speak` (optional bool, default false; GH-52) | one turn at a time: while a turn runs, `error turn_in_progress`; `speak: true` asks for `agent.audio.chunk` |
| `audio.utterance` | `turn_id`, `mime_type` (`audio/mp4` or `audio/webm`), `duration_ms` (1–30000), `speak` (optional bool) | GH-51: exactly one binary frame (the audio, 1 byte–1 MiB) follows; a text frame, a disconnect or nothing within 10 s instead → `error invalid_message` (with the `turn_id`) and no turn; the audio is never stored |
| `turn.cancel` | `turn_id` | stops the running turn; an unknown or finished `turn_id` is ignored |

```json
{"type": "text.utterance", "v": 1, "turn_id": "0b6a3c1e-2f4d-4a5b-8c7d-9e0f1a2b3c4d", "text": "Vreau un hanorac negru"}
{"type": "audio.utterance", "v": 1, "turn_id": "0b6a3c1e-2f4d-4a5b-8c7d-9e0f1a2b3c4d", "mime_type": "audio/mp4", "duration_ms": 2500}
{"type": "turn.cancel", "v": 1, "turn_id": "0b6a3c1e-2f4d-4a5b-8c7d-9e0f1a2b3c4d"}
{"type": "conversation.new", "v": 1}
```

`conversation.history` (D-026; no `turn_id`), right after `session.start {resume: true}`
and after `conversation.new`: the texts to show again, oldest first; each user text
followed by the assistant text sent (the turns that completed), also the model's
history. No cards, images, cart or open proposal are restored.

```json
{"type": "conversation.history", "v": 1, "messages": [{"role": "user", "text": "Vreau un hanorac"}, {"role": "assistant", "text": "Ce mărime porți?"}]}
```

Every frame (other than the audio after an `audio.utterance` header) is checked in this order: a binary frame or more than 4096 bytes of UTF-8
→ `invalid_message`; not a JSON object → `invalid_message`; `v` missing or not the
integer 1 → `unsupported_version`; an unknown `type`, an unknown or missing field, a
wrong type or length → `invalid_message`. Errors never repeat the input and the
socket stays open.

### Server → client
Nothing of a reply is sent before the output guard approves it (PATTERN-004). A
completed turn sends, in this order: `agent.text.delta`, then `ui.show_products` (at
most one), then `ui.show_images` (one per product, in the order the assistant asked),
then `ui.cart_updated` (when the turn changed the cart), then `proposal.created`
(when the turn created a proposal), then `agent.turn.done`. A proposal turn's delta
is the proposal's summary, word for word. A turn that answered an open proposal
(GH-36) sends its fixed Romanian text as the delta, then one `proposal.*` or
`confirmation.required` event (none after a cancel), then `agent.turn.done`. A refusal or the safe reply ("Nu pot confirma informația
asta…") is a delta without `ui.*` events. Every turn ends with exactly one
`agent.turn.done`. A voice turn (GH-51) first checks the daily limits, then
transcribes, then sends `transcript.final` before everything above.

| `type` | Fields | When |
|---|---|---|
| `transcript.final` | `turn_id`, `text` | GH-51: what the customer said (trimmed, at most 500 characters); the turn then runs as a text turn |
| `agent.text.delta` | `turn_id`, `text` | the approved reply, whole (one event per turn in P3) |
| `agent.audio.chunk` | `turn_id`, `seq`, `mime_type` (`audio/mpeg`), `audio` (base64), `text` (the sentence as shown, before normalization) | GH-52: only when the utterance had `speak: true` and Azure TTS is configured; one per sentence of the delta before it, `seq` from 0, in order; none after `turn.cancel` |
| `ui.show_products` | `turn_id`, `products` | product cards, read from the database when sent, in the reply's order (1–3; a product deleted meanwhile is left out, and no event is sent when none is left) |
| `ui.show_images` | `turn_id`, `product_id`, `images` | images the assistant asked to show; no URL yet (Q-019) |
| `ui.cart_updated` | `turn_id`, `cart` | the cart after a turn that changed it, read when sent: `lines` (`variant_id`, `product_id`, `name`, `brand`, `attributes`, `quantity`, `unit_price_minor`, `line_total_minor`), `subtotal_minor`, `shipping_minor`, `total_minor` |
| `proposal.created` | `turn_id`, `proposal` | an order proposal, read when sent: `id`, `status`, `lines`, the three totals, `address`, `payment_method {id, brand, last4}` (or null), `summary_text`, `expires_at` (UTC, 5 minutes after creation); never the hash |
| `proposal.ambiguous` | `turn_id`, `proposal_id`, `ambiguous_count` | the answer was not a clear yes or no; the delta repeats the summary |
| `proposal.screen_fallback` | `turn_id`, `proposal_id` | a second unclear answer (or any answer once there): confirm on screen |
| `confirmation.required` | `turn_id`, `proposal_id`, `expires_at` | a clear yes (revalidated): start the Face ID step |
| `proposal.invalidated` | `turn_id`, `proposal_id`, `changes` | a price, stock, variant or card changed (same `changes` as the REST 409) |
| `proposal.expired` | `turn_id`, `proposal_id` | the proposal passed `expires_at` |
| `limit.reached` | `turn_id`, `text` | a daily limit is reached: show `text` (Romanian) as the reply; no paid call was made |
| `agent.turn.done` | `turn_id`, `status` | `completed`, `cancelled`, `limit` or `error` |
| `error` | `code`, `message`, `turn_id` (when the message had a valid one) | see the codes below |

```json
{"type": "agent.text.delta", "v": 1, "turn_id": "0b6a3c1e-…", "text": "Hanoracul Nike costă 249,99 lei."}
{"type": "ui.show_products", "v": 1, "turn_id": "0b6a3c1e-…", "products": [
  {"id": 12, "name": "Hanorac Nike", "brand": "Nike", "rating_avg": "4.30", "rating_count": 12,
   "variants": [{"id": 31, "attributes": {"size": "S", "color": "negru"}, "price_minor": 24999, "stock": 5}]}]}
{"type": "ui.show_images", "v": 1, "turn_id": "0b6a3c1e-…", "product_id": 12,
 "images": [{"id": 5, "alt_text": "Față", "position": 1}]}
{"type": "ui.cart_updated", "v": 1, "turn_id": "0b6a3c1e-…", "cart": {"lines": [
  {"variant_id": 31, "product_id": 12, "name": "Hanorac Nike", "brand": "Nike", "attributes": {"size": "S", "color": "negru"},
   "quantity": 1, "unit_price_minor": 24999, "line_total_minor": 24999}],
  "subtotal_minor": 24999, "shipping_minor": 0, "total_minor": 24999}}
{"type": "proposal.created", "v": 1, "turn_id": "0b6a3c1e-…", "proposal": {"id": 7, "status": "PROPOSED",
  "lines": [{"variant_id": 31, "product_id": 12, "name": "Hanorac Nike", "brand": "Nike", "attributes": {"size": "S", "color": "negru"},
             "quantity": 1, "unit_price_minor": 24999, "line_total_minor": 24999}],
  "subtotal_minor": 24999, "shipping_minor": 0, "total_minor": 24999,
  "address": {"label": "Acasă", "full_name": "Ana Popescu", "phone": "+40700000000", "street": "Str. Lalelelor 5",
              "city": "Cluj-Napoca", "county": "Cluj", "postal_code": "400001"},
  "payment_method": {"id": 3, "brand": "visa", "last4": "4242"},
  "summary_text": "Comanda ta: 1 bucată Hanorac Nike (S, negru). Total: 249,99 lei. Plata cu cardul Visa care se termină în 4242. Livrare la Ana Popescu, Str. Lalelelor 5, Cluj-Napoca, județul Cluj, 400001. Confirmi comanda?",
  "expires_at": "2026-11-30T16:25:00Z"}}
{"type": "proposal.ambiguous", "v": 1, "turn_id": "0b6a3c1e-…", "proposal_id": 7, "ambiguous_count": 1}
{"type": "confirmation.required", "v": 1, "turn_id": "0b6a3c1e-…", "proposal_id": 7, "expires_at": "2026-11-30T16:25:00Z"}
{"type": "agent.turn.done", "v": 1, "turn_id": "0b6a3c1e-…", "status": "completed"}
{"type": "limit.reached", "v": 1, "turn_id": "0b6a3c1e-…", "text": "Asistentul nu mai poate răspunde astăzi: limita zilnică a fost atinsă. Încearcă din nou mâine."}
{"type": "error", "v": 1, "turn_id": "0b6a3c1e-…", "code": "assistant_unavailable", "message": "The assistant is unavailable right now."}
```

| `code` | `message` | When |
|---|---|---|
| `invalid_message` | `Invalid message.` | the frame or the message is invalid |
| `unsupported_version` | `Unsupported protocol version; send v 1.` | `v` is missing or not 1 |
| `no_session` | `Send session.start first.` | a turn message before `session.start` |
| `session_already_started` | `The session has already started.` | a second `session.start` |
| `turn_in_progress` | `A turn is already in progress.` | an utterance while a turn runs (with its `turn_id`) |
| `assistant_unavailable` | `The assistant is unavailable right now.` | the LLM, search or embeddings failed or are not configured; followed by `agent.turn.done` with `status: "error"` |
| `empty_transcript` | `Nothing was heard; please try again.` | speech to text heard nothing; followed by `agent.turn.done` with `status: "error"` |

### Order events
Sent outside any turn (no `turn_id`) to every open session of the order's owner:

```json
{"type": "order.placed", "v": 1, "order_id": 12, "status": "PLACED", "total_minor": 64998}
{"type": "order.payment_failed", "v": 1, "order_id": 12}
{"type": "order.cancelled", "v": 1, "order_id": 12, "status": "CANCELLED", "total_minor": 64998}
```

### Turns and storage
- Each utterance is checked against the daily limits first (the customer's message
  count and the store's daily cost). At a limit: `limit.reached`, then
  `agent.turn.done {status: "limit"}`; no `agent.text.delta`.
- `turn.cancel` stops the assistant mid-turn: `agent.turn.done {status: "cancelled"}`;
  the reply is not sent or stored. The cost of the call in flight is still counted.
- Every session is stored as a conversation (closed when the socket closes, for any
  reason), with its messages in order: the utterance (also at a limit), each tool
  call with its input and result, and the reply actually sent (the reply, the
  refusal, the safe reply or the limit text). Drafts the guard rejected are never
  stored. A turn that ends in `assistant_unavailable` or is cancelled has no reply
  row. Only text is stored, never audio (D-020).

## Webhooks

### `POST /webhooks/stripe`
Called by Stripe; no token. The `Stripe-Signature` header is checked over the raw
body with `STRIPE_WEBHOOK_SECRET` (C-004). A verified event answers `200 OK`
`{"received": true}`. `payment_intent.succeeded` places the order named in its
`metadata.order_id` (only while it is `PLACING`), pushes `order.placed` and sends
the Romanian confirmation email once (a failed send answers `500 mail_error`, so
Stripe delivers again); `payment_intent.payment_failed` moves it to `PAYMENT_FAILED`
and gives the stock back. Replays, unknown orders and other event types change
nothing. Missing, invalid or too old signatures (over 300 s) and unparsable
bodies: `400 invalid_signature`. Without the secret on the server:
`503 webhooks_unavailable`.

## Health

### `GET /health`
`200 OK` `{"status": "ok"}`.
