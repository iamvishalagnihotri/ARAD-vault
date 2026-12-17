# X3 handover: `/auth/me` carries business unit and manager (HOV-style)

**From:** Nawaz · **To:** Vishal (cc Aneesh for F6) · **Date:** 18 Dec 2026
**Related:** `B2_REVIEW_DECISIONS.md` → X3 (and X1, R8, R9, N1) · frontend branch `feat/x1-frontend-bff` (commit `c5309ed`; the frontend side of X3 is done)

---

## 1. Why (short version)

When the app loads, the frontend asks "who is signed in?" and uses the answer for:
- **name:** the header;
- **role:** the menus and buttons;
- **id:** who sees the **Scan** button (`web/src/pages/AppDetail.tsx:126`: admin, or the app's owner or sponsor, compared by database `id`);
- **business_unit:** pre-fills the Register form (`web/src/pages/Register.tsx:13`).

| | Old `/api/me` (API pod) | BFF `/auth/me` before X3 |
|---|---|---|
| Reads from | `users` table | Okta login stored in Redis |
| `name`, `email`, `role` | ✅ | ✅ |
| `id` | ✅ | ❌ |
| `business_unit` | ✅ | ❌ |

## 2. How HOV does it, and what we'll do

1. **`id` is no longer needed.** The frontend compares **emails** (ignoring case) for the owner/sponsor check.
2. **Business unit and manager come from Okta, through the BFF** (`department` and `manager_id` claims in the ID token).
3. **The role stays as it is for now** (Okta groups → role, R6), with R8 keeping `users.role` in step at each login.
4. **At Stage 5,** the BFF takes the role from OpenFGA (like HOV's `get_user_role`).

## 3. What to change (BFF only, small)

### 3.1 `api/bff/models.py`: two optional fields on `SessionUser`
- `business_unit: str | None = None` (from ID token `department`)
- `manager_email: str | None = None` (from ID token `manager_id`, lowercased)

### 3.2 `api/bff/controller.py` `callback`: keep the claims in the session
- `"business_unit": id_claims.get("department") or None`
- `"manager_email": (id_claims.get("manager_id") or "").strip().lower() or None`

### 3.3 `api/bff/controller.py` `dev_login`: fill them from the `users` row
- `business_unit = user.business_unit`
- `manager_email = user.manager.email.lower() if user.manager else None`

## 4. Tests (`api/tests/bff/test_controller.py`)
- Callback with `department: "Pricing"` and `manager_id: "Maria@Example.com"` → `user.business_unit == "Pricing"`, `user.manager_email == "maria@example.com"`
- Callback with neither claim → both `null`; still `200`
- Dev login as seeded user with manager and business unit → matches `users` row
- Dev login as seeded user with no manager → `manager_email` is `null`
