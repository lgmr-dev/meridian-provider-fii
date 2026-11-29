import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from meridian_provider_fii.__main__ import main  # noqa: E402
from tests.support import network_guard  # noqa: E402

network_guard.install()
sys.exit(main())
