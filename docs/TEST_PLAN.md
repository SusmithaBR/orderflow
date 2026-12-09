# OrderFlow — Test Plan

## Scope
REST API for products and orders: authentication and roles, product catalogue, order creation with
stock reservation, order status workflow, pricing (discount + GST), health and metrics endpoints.
Out of scope: UI, payment gateway, load beyond a single instance.

## Approach
| Level | Tool | What it covers |
|---|---|---|
| Unit | pytest | `domain.py`: every valid and invalid status transition, pricing boundaries, rounding |
| API / integration | pytest + FastAPI TestClient + SQLite | Each endpoint's happy path, validation errors, auth failures, 404/409/422 handling |
| Concurrency | pytest + ThreadPoolExecutor | 25 parallel orders against 10 units of stock must create exactly 10 orders |
| Static security | bandit | Insecure code patterns |
| Dependencies | pip-audit | Known CVEs in pinned packages |
| Container | Trivy (CI) | HIGH/CRITICAL CVEs in the image; smoke test of `/health` |

Quality gate in CI: lint clean, all tests pass, coverage >= 90%, no bandit findings, no known
vulnerable dependencies, no fixable HIGH/CRITICAL image CVEs.

## Test design techniques used
- **Boundary value analysis**: discount threshold at exactly Rs 10,000.00 vs Rs 10,000.01; quantity 0 and 1; stock 0.
- **Equivalence partitioning**: valid / invalid SKU formats, prices <= 0, negative stock, empty names.
- **State transition testing**: full matrix of the order state machine (5 valid, 6 invalid transitions).
- **Negative and security testing**: missing token, forged token, wrong password, unknown user, clerk calling an admin endpoint.
- **Data integrity**: multi-line order where line 2 fails must leave line 1's stock untouched (rollback).

## Traceability (requirement -> tests)
| Requirement | Tests |
|---|---|
| R1 Only authenticated users can order | `test_requests_without_or_with_forged_token_are_rejected` |
| R2 Only admins manage products and status | `test_clerk_cannot_create_products` |
| R3 Stock never goes negative | `test_insufficient_stock_rolls_back_whole_order`, `test_concurrent_orders_never_oversell` |
| R4 Cancelling releases stock | `test_cancel_releases_stock` |
| R5 Illegal status changes rejected | `test_invalid_transitions`, `test_invalid_transition_rejected` |
| R6 Total = subtotal, 5% off above Rs 10,000, +18% GST | `test_total_adds_gst`, `test_discount_*`, `test_rounding_half_up` |

## Example bug report (the defect the concurrency test guards against)
Reproduce it yourself by replacing the conditional UPDATE in `create_order` with a read-check-write
(`if product.stock < qty: reject; product.stock -= qty`) and running the concurrency test.

**Title:** Concurrent orders can oversell stock
**Severity:** High (data integrity, money)
**Steps:** 10 units in stock; send 25 parallel `POST /orders` for 1 unit each.
**Expected:** exactly 10 created (201), 15 rejected (409), stock = 0.
**Root cause:** two requests read the same stock value before either writes (race condition).
**Fix:** a single conditional `UPDATE products SET stock = stock - qty WHERE id = ? AND stock >= qty`,
then check the affected row count.
**Regression test:** `test_concurrent_orders_never_oversell`.
