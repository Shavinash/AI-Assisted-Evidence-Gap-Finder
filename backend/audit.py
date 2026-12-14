import logging

from fastapi import Request
from sqlalchemy.orm import Session

from .models import AuditLog

logger = logging.getLogger("egf.audit")


def log_action(db: Session, request: Request | None, user_id: str | None, action: str,
               entity_type: str | None = None, entity_id: str | None = None,
               detail: str | None = None) -> None:
    ip = request.client.host if request is not None and request.client else None
    db.add(AuditLog(user_id=user_id, action=action, entity_type=entity_type,
                    entity_id=entity_id, detail=detail, ip_address=ip))
    db.commit()
    logger.info("audit user=%s action=%s entity=%s/%s", user_id, action, entity_type, entity_id)
