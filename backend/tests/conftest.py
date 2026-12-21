import os
from pathlib import Path
from tempfile import TemporaryDirectory

# Keep the default test run away from the local demo database.
test_directory = TemporaryDirectory(prefix="booking-tests-")
default_database = Path(test_directory.name, "booking_test.db").as_posix()
os.environ.setdefault("DATABASE_URL", f"sqlite:///{default_database}")
os.environ.setdefault("DEMO_MODE", "true")
