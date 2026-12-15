"""Builds the long-lived services once, for the API and the CLI alike."""

from dataclasses import dataclass

from app.core.config import Settings
from app.db.crypto import SecretBox, load_key
from app.db.registry import ConnectionRegistry, build_registry
from app.db.store import ConnectionStore
from app.services.onboarding import OnboardingService
from app.services.query import RetrievalService
from app.services.uploads import UploadService


@dataclass
class Services:
    """Everything that lives for the whole process."""

    registry: ConnectionRegistry
    retrieval: RetrievalService
    store: ConnectionStore
    onboarding: OnboardingService
    uploads: UploadService

    def close(self) -> None:
        """Release database connections."""
        self.registry.dispose_all()
        self.store.dispose()


def build_services(settings: Settings) -> Services:
    """Create the registry and services, then load saved connections and uploads.

    Raises:
        CredentialError: If ``SECRET_KEY`` is set but is not a valid key.
    """
    registry = build_registry(settings)
    retrieval = RetrievalService(settings, registry)
    box = SecretBox(load_key(settings.secret_key.get_secret_value(), settings.data_dir))
    store = ConnectionStore.open(settings.data_dir, box)
    onboarding = OnboardingService(settings, registry, store)
    uploads = UploadService(settings, registry, retrieval, onboarding)
    onboarding.load_saved()
    uploads.ensure_registered(settings.local_user)
    return Services(registry, retrieval, store, onboarding, uploads)
