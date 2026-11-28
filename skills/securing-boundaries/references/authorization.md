# Authorization patterns

Last verified: 2026-11-28. Assumes FastAPI with SQLAlchemy 2.x, ASP.NET Core 10.

## Contents
- Three levels, three failures
- Where the check lives
- Deny by default
- Object level: single, nested, list and bulk
- Function level
- Property level
- Identity that travels: jobs, consumers, caches
- 404 or 403
- The negative test matrix

## Three levels, three failures
| Level | OWASP | Question | Typical miss |
|---|---|---|---|
| Object | API1:2023 BOLA | May this caller act on *this* record? | `get(id)` then return |
| Function | API5:2023 BFLA | May this caller use *this operation* at all? | Admin route protected only by not being linked |
| Property | API3:2023 BOPLA | May this caller read or write *this field*? | `is_admin` writable through PATCH; `ssn` in the default response |

All three need a server-side decision. Authentication is the precondition, never the answer.

## Where the check lives
One policy module per resource type, called by every handler that touches that type. Two shapes, pick per case:

1. **Scoped query (default).** The caller's scope is part of the `WHERE`. The record is either found within scope or
   not found. No window where an out-of-scope record is in memory.
   ```python
   def documents_visible_to(user: User) -> Select[tuple[Document]]:
       return select(Document).where(Document.tenant_id == user.tenant_id,
                                     or_(Document.owner_id == user.id, Document.shared_with.any(id=user.id)))

   doc = s.scalars(documents_visible_to(user).where(Document.id == doc_id)).one_or_none()
   ```
2. **Load then decide.** When the rule needs the record's fields (state, amount, workflow stage), load it, then call
   the policy with the user and the record before doing anything else.
   ```python
   def can_approve(user: User, invoice: Invoice) -> bool:
       return (invoice.tenant_id == user.tenant_id and "approver" in user.roles
               and invoice.amount <= user.approval_limit and invoice.created_by != user.id)
   ```
   ```csharp
   public sealed class InvoiceApprovalHandler : AuthorizationHandler<ApproveRequirement, Invoice>
   {
       protected override Task HandleRequirementAsync(AuthorizationHandlerContext ctx, ApproveRequirement req, Invoice inv)
       {
           if (inv.TenantId == ctx.User.TenantId() && ctx.User.IsInRole("approver")
               && inv.Amount <= ctx.User.ApprovalLimit() && inv.CreatedBy != ctx.User.UserId())
               ctx.Succeed(req);
           return Task.CompletedTask;
       }
   }
   ```
The tenant and user come from the validated token or session, never from the path, query or body. A `tenant_id` in
the request is input to compare against, not a fact.

## Deny by default
Make "no authorization configured" fail closed, so a new endpoint without a decision is rejected rather than open.

```csharp
builder.Services.AddAuthorization(o =>
    o.FallbackPolicy = new AuthorizationPolicyBuilder().RequireAuthenticatedUser().Build());
// Public endpoints opt out explicitly with .AllowAnonymous().
```
```python
# FastAPI: authentication as a router-level dependency; public routes live on a separate, explicit router.
api = APIRouter(dependencies=[Depends(current_user)])
public = APIRouter()
```
Add an architecture test that lists every route and fails if one has neither a policy nor an explicit public marker.
An exception in the policy is a denial (`handling-errors`, ERR-6).

## Object level: single, nested, list and bulk
- **Single:** scoped query or load-then-decide, as above.
- **Nested routes** (`/projects/{project_id}/tasks/{task_id}`): check the task belongs to that project *and* the
  project is visible to the caller. Checking only the parent lets a caller read any task by pairing it with a project
  they own.
- **Lists and search:** the scope is in the query, before pagination. Filtering after the page is fetched leaks counts
  and produces short pages.
- **Bulk operations** (`POST /documents/delete {ids: [...]}`): authorize every id. Load with the scoped query and
  compare the count to the request; reject the whole batch if any id is out of scope.
- **References inside bodies:** a create request with `folder_id` or `assignee_id` needs those ids checked too. This is
  the most-missed case: the primary resource is checked, the referenced one isn't.
- **Exports, reports, webhooks, file downloads by key:** the same rule. A signed URL is an authorization decision made
  earlier; keep its lifetime short and its scope narrow.

## Function level
- Admin and support operations live behind an explicit role or permission check, enforced server-side, ideally on a
  separate router or route group with the policy applied once.
- Don't infer privilege from the URL shape (`/admin/...`) or from a client flag.
- HTTP method matters: a user allowed `GET /users/{id}` isn't thereby allowed `DELETE /users/{id}`. Check per operation.

## Property level
- **Writes:** separate input models per role (`UpdateProfile` for users, `AdminUpdateUser` for admins). A field absent
  from the model can't be set (SEC-2).
- **Reads:** separate output models, or a serializer that drops fields by role. Never return the ORM entity: new
  columns would leak by default.
- **State transitions:** a user may edit a draft but not set `status="approved"`. Model transitions as operations
  (`POST /invoices/{id}/approve`) with their own checks, not as a writable field.

## Identity that travels: jobs, consumers, caches
- A background job or queue message carries the acting principal (user id, tenant id, scopes) and the consumer
  re-authorizes. "It came from our queue" isn't authorization: the producer may have been tricked.
- Caches that hold authorized data are keyed by everything the authorization depended on (tenant, user or role),
  or they serve one user's data to another.
- Service-to-service calls on behalf of a user pass the user's identity (token exchange, or a signed context), so the
  downstream service can authorize. A service account with global access turns every upstream bug into a breach.

## 404 or 403
Return 404 when the caller isn't allowed to know the record exists (another user's or tenant's object). Return 403 when
they can see it but not perform this action (a viewer trying to edit a document shared with them). Be consistent
within an API; timing and error-body differences between the two cases also leak existence.

## The negative test matrix
For each resource, one test per row that applies. Each must fail if its check is removed.

| Case | Request | Expected |
|---|---|---|
| Other user, same tenant | A's id as B | 404 |
| Other tenant | Tenant 1's id as tenant 2 | 404 |
| Missing role | Admin route as normal user | 403 |
| Read-only role writes | `PATCH` as viewer | 403 |
| Nested mismatch | Own project id with another project's task id | 404 |
| Bulk with one foreign id | `ids=[own, foreign]` | Whole request rejected; nothing changed |
| Referenced foreign id | Create with `folder_id` from another user | 404 or 422; nothing created |
| Privileged field | `PATCH {"role": "admin"}` as user | 422; role unchanged |
| Unauthenticated | No token | 401 |

```python
@pytest.mark.parametrize("method", ["get", "patch", "delete"])
def test_document_is_invisible_to_other_users(client, make_user, make_document, method):
    owner, other = make_user(), make_user()
    doc = make_document(owner=owner)
    resp = getattr(client, method)(f"/documents/{doc.id}", headers=auth(other))
    assert resp.status_code == 404
    assert document_unchanged(doc)
```

## Sources
- OWASP API Security Top 10 2023 (API1, API3, API5): https://owasp.org/API-Security/editions/2023/en/0x11-t10/
- OWASP Authorization Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html
- OWASP Insecure Direct Object Reference Prevention Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Insecure_Direct_Object_Reference_Prevention_Cheat_Sheet.html
- ASP.NET Core, "Resource-based authorization": https://learn.microsoft.com/aspnet/core/security/authorization/resourcebased
- ASP.NET Core, "Policy-based authorization" (fallback policy): https://learn.microsoft.com/aspnet/core/security/authorization/policies
