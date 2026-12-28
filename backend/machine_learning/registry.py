from datetime import datetime, timezone

from sqlalchemy.orm import Session

from backend.db.models import MLModelVersion


class ModelRegistry:
    """Store machine learning model evaluation metadata."""

    def __init__(self, session: Session):
        self.session = session

    def register(
        self,
        model_name: str,
        version: str,
        metrics: dict,
    ) -> MLModelVersion:

        record = MLModelVersion(
            model_name=model_name,
            version=version,
            metrics=metrics,
            created_at=datetime.now(timezone.utc),
        )

        self.session.add(record)
        self.session.commit()
        self.session.refresh(record)

        return record