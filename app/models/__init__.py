"""Models package.

Importing this package registers every table on Base.metadata,
and re-exports the classes so the rest of the app can keep using:

    from app.models import User, Document, Chunk

"""

from app.models.chunk import EMBEDDING_DIM, Chunk
from app.models.document import Document, DocumentStatus
from app.models.user import User

__all__ = [
    "User",
    "Document",
    "DocumentStatus",
    "Chunk",
    "EMBEDDING_DIM",
]