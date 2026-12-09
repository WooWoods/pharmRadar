"""Import every ORM model module so Base.metadata knows all tables and foreign keys.

Entry points that never import the FastAPI app (the CLI, Alembic) must import this
module; otherwise cross-domain foreign keys fail to resolve at flush time.
"""

from src.approvals import models as approvals_models
from src.drugs import models as drugs_models
from src.ingestion import models as ingestion_models
from src.intelligence import models as intelligence_models
from src.security import models as security_models
from src.trials import models as trials_models

__all__ = [
    "approvals_models",
    "drugs_models",
    "ingestion_models",
    "intelligence_models",
    "security_models",
    "trials_models",
]
