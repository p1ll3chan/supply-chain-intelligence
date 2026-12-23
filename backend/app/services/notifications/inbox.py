"""
In-app notifications for members of the current organization.

Recipients are chosen by permission (everyone whose role grants it), so notices follow role
changes automatically. Rows are added to the caller's transaction; emails, when asked for, go
through the job queue so a slow mail server never blocks a request.
"""
from typing import Iterable, List, Optional

from sqlalchemy.orm import Session

from app.auth.permissions import ROLE_PERMISSIONS
from app.core.config import get_settings
from app.models.tenancy import Notification, Organization, OrganizationMembership, User
from app.tenancy import get_tenant


def recipients(db: Session, permission: str) -> List[User]:
    org = get_tenant(db)
    roles = [r for r, perms in ROLE_PERMISSIONS.items() if permission in perms]
    return (db.query(User).join(OrganizationMembership, OrganizationMembership.user_id == User.id)
            .filter(OrganizationMembership.organization_id == org, OrganizationMembership.status == "active",
                    OrganizationMembership.role.in_(roles), User.is_active.is_(True), User.deleted_at.is_(None))
            .order_by(User.id).all())


def notify(db: Session, kind: str, title: str, *, permissions: Iterable[str], body: Optional[str] = None,
           link: Optional[str] = None, email: bool = False, exclude_user_ids: Iterable[int] = ()) -> int:
    """Notify every active member holding any of `permissions` (except exclude_user_ids).
    Returns how many were notified."""
    if get_tenant(db) is None:
        return 0
    skip = set(exclude_user_ids)
    users = {u.id: u for p in permissions for u in recipients(db, p) if u.id not in skip}
    for user in users.values():
        db.add(Notification(user_id=user.id, kind=kind, title=title[:200], body=body, link=link))
    if email and users:
        from app.jobs import enqueue
        org = db.get(Organization, get_tenant(db))
        url = get_settings().PUBLIC_APP_URL + "/" + (link or "")
        for user in users.values():
            enqueue(db, "email.send", {
                "to": user.email, "subject": f"[{org.name}] {title}"[:200],
                "body": f"{title}\n\n{body or ''}\n\nOpen it in the app: {url}\n\n"
                        f"You get this because of your role in {org.name}."})
    db.flush()   # write now, while the caller's organization is still in scope
    return len(users)
