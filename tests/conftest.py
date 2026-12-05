import importlib
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["DEVICE_API_KEY"] = "test-key"
os.environ["AGRIPILOT_ARTIFACTS"] = tempfile.mkdtemp()
os.environ["AGRIPILOT_DISABLE_ML"] = "1"

write_fixture = importlib.import_module("tests.fixtures.weather_fixture").write_fixture

_wx = Path(tempfile.mkdtemp(prefix="agripilot_test_weather_"))
write_fixture(_wx)
os.environ["AGRIPILOT_WEATHER_DIR"] = str(_wx)

init_db = importlib.import_module("app.db").init_db
init_db()
