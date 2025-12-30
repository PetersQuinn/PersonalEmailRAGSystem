import os
import chromadb
from chromadb.config import Settings
from .config import CHROMA_DIR

# Hard-disable telemetry warnings, still not working though.
os.environ["ANONYMIZED_TELEMETRY"] = "False"

def get_client() -> chromadb.ClientAPI:
    return chromadb.PersistentClient(
        path=CHROMA_DIR,
        settings=Settings(anonymized_telemetry=False),
    )

def get_user_collection(user_id: str):
    client = get_client()
    name = f"emails_{user_id}"
    return client.get_or_create_collection(name=name, metadata={"user_id": user_id})
