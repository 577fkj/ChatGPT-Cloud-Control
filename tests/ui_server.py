"""Isolated backend for the browser regression tests."""
import copy
import sys
import tempfile
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.app import create_app
import server.app
from test_service import CONFIG, har


app = create_app(Path(tempfile.mkdtemp(prefix="ab-ui-", dir=ROOT / ".scratch")), fetch_missing_version=False)
app.state.store.set("admin_password", "ui-test-only-password")
app.state.store.import_har(har())
config = copy.deepcopy(CONFIG)
config["dynamic_configs"]["202"]["value"]["memories"] = False
config["dynamic_configs"]["145031277"] = {
    "name": "Codex 记忆与功能覆盖",
    "value": {"enabled": False, "ratio": 0.25},
}
config["layer_configs"]["3902942138"] = {"name": "3902942138", "value": {
    "memories": True, "codex_dream_memory": True, "feature_overrides": {}}}
app.state.store.set("config", config)
app.state.store.set("versionConfigs", [{
    "id": "ui-profile", "name": "UI test", "enabled": True, "version": "26.1212.5555",
    "minVersion": "", "maxVersion": "", "preset": False, "revision": 1,
    "config": copy.deepcopy(config), "overrides": [],
}])
app.state.store.set("network", {**app.state.store.get("network"), "proxy": "http://127.0.0.1:7890"})


async def replay(record, network):
    cloud = copy.deepcopy(config)
    cloud["feature_gates"]["101"]["value"] = True
    cloud["dynamic_configs"]["202"]["value"]["ratio"] = 0.8
    cloud["dynamic_configs"]["202"]["value"]["memories"] = True
    cloud["layer_configs"]["303"] = {"value": {"enabled": True}}
    cloud["time"] += 10
    return cloud


server.app.replay = replay
uvicorn.run(app, host="127.0.0.1", port=8091, access_log=False)
