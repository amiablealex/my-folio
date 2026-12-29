"""Settings, all from environment variables. The defaults suit the container."""

import os
from pathlib import Path


class Config:
    # Encrypted data: one folder per person. Never inside the repository.
    DATA_DIR = Path(os.environ.get("FOLIO_DATA_DIR", "/data"))
    BACKUP_DIR = Path(os.environ.get("FOLIO_BACKUP_DIR", "/backups"))

    # Demo mode adds an "Open the demo" button with made-up figures and no
    # password. Only compose.dev.yaml turns it on.
    DEMO = os.environ.get("FOLIO_DEMO") == "1"

    # Set by the Home Assistant app. See home_assistant.py.
    HOME_ASSISTANT = os.environ.get("FOLIO_HOME_ASSISTANT") == "1"

    # The updates checker when this is the Windows program. See desktop/.
    DESKTOP = None

    # Largest upload accepted (a backup being restored).
    MAX_CONTENT_LENGTH = 32 * 1024 * 1024

    # Cost of one password guess: scrypt with 64 MB of memory.
    SCRYPT_N = 2**16

    # Seconds before a sign-in ends however busy it is.
    SESSION_MAX = 12 * 60 * 60

    # Checks for idle sign-ins in the background. Tests turn this off.
    HOUSEKEEPING = True
