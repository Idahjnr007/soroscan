import pytest
import os

# Set Django settings module before any Django imports
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "soroscan.settings_test")


@pytest.fixture(scope="session", autouse=True)
def configure_celery_for_tests():
    """Configure Celery to run tasks synchronously without Redis broker"""
    from django.conf import settings
    settings.CELERY_TASK_ALWAYS_EAGER = True
    settings.CELERY_TASK_EAGER_PROPAGATES = True
    settings.CELERY_BROKER_URL = 'memory://'
    settings.CELERY_RESULT_BACKEND = 'cache+memory://'

    # Re-configure the Celery app with test settings
    from soroscan.celery import app
    app.conf.update(
        task_always_eager=True,
        task_eager_propagates=True,
        broker_url='memory://',
        result_backend='cache+memory://',
    )


@pytest.fixture(scope="session")
def celery_config():
    return {
        "broker_url": "memory://",
        "result_backend": "cache+memory://",
        "task_always_eager": True,
        "task_eager_propagates": True,
    }


@pytest.fixture(autouse=True)
def enable_db_access_for_all_tests(db):
    pass


class _SerialMigrationMarkerPlugin:
    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_modifyitems(self, items):
        """Mark migration rollback tests as serial before `-m` filtering runs.

        Running them in parallel with pytest-xdist would let their
        forward/rollback dance break schemas for sibling tests on the same
        worker.
        """
        name = "test_migration_rollbacks.py"
        for item in items:
            if item.path.name == name:
                item.add_marker(pytest.mark.serial)


def pytest_configure(config):
    config.pluginmanager.register(
        _SerialMigrationMarkerPlugin(), "serial-migration-marker"
    )


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(items):
    """Run the migration rollback tests after all other tests.

    Their forward/rollback dance leaves ingest and auth schema partially
    reverted (with django_migrations rows missing), so anything running
    afterwards can see a broken schema. trylast makes this run after
    pytest-django's own modifyitems hook, which buckets transactional tests.
    """
    name = "test_migration_rollbacks.py"
    if any(item.path.name == name for item in items):
        items[:] = (
            [item for item in items if item.path.name != name]
            + [item for item in items if item.path.name == name]
        )