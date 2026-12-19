import json
import os
import re
import tempfile
from pathlib import Path

from .protocol import SECTIONS, validate_override
from .versions import parse_version, validate_profile, version_key


VERSION_FILE = re.compile(r"\d+(?:\.\d+){0,5}")
MAX_VERSION_FILES = 1000


def validate_version_file(document, expected_version=None):
    if not isinstance(document, dict) or type(document.get("schemaVersion")) is not int or document["schemaVersion"] != 1:
        raise ValueError("版本配置文件需要 schemaVersion: 1")
    profile = validate_profile(document, [])
    if not profile["version"] or profile["minVersion"] or profile["maxVersion"]:
        raise ValueError("版本配置文件必须指定单个客户端版本")
    profile["version"] = version_key(profile["version"])
    if expected_version is not None and profile["version"] != version_key(expected_version):
        raise ValueError("版本配置文件名与文件内容中的版本不一致")

    overrides = document.get("overrides", [])
    if not isinstance(overrides, list) or len(overrides) > 20000:
        raise ValueError("overrides 必须为数组且不能超过 20000 项")
    selected = []
    identities = set()
    for override in overrides:
        if not isinstance(override, dict) or override.get("section") not in SECTIONS:
            raise ValueError("版本配置中的本地覆盖格式无效")
        if not isinstance(override.get("id"), str) or not isinstance(override.get("path"), list):
            raise ValueError("版本配置中的本地覆盖格式无效")
        if any(not isinstance(key, str) for key in override["path"]) or "value" not in override:
            raise ValueError("版本配置中的本地覆盖格式无效")
        validate_override(profile["config"], override)
        identity = override["section"], override["id"], tuple(override["path"])
        if identity in identities:
            raise ValueError("版本配置包含重复覆盖路径")
        identities.add(identity)
        selected.append({key: override[key] for key in ("section", "id", "path", "value")})
    profile["overrides"] = selected
    return profile


def read_version_profiles(directory, source):
    directory = Path(directory)
    if not directory.exists():
        return []
    paths = sorted(path for path in directory.glob("*.json") if VERSION_FILE.fullmatch(path.stem))
    if len(paths) > MAX_VERSION_FILES:
        raise ValueError("版本配置文件数量超过 1000")
    profiles = []
    seen = set()
    for path in paths:
        expected_version = version_key(path.stem)
        if expected_version in seen:
            raise ValueError("版本配置目录包含重复版本")
        parse_version(expected_version)
        profile = validate_version_file(json.loads(path.read_text(encoding="utf-8-sig")), expected_version)
        profile["source"] = source
        profiles.append(profile)
        seen.add(expected_version)
    return profiles


def write_version_profiles(directory, profiles):
    directory = Path(directory)
    validated = []
    seen = set()
    for profile in profiles:
        version = version_key(profile.get("version"))
        if version in seen:
            raise ValueError("版本配置包含重复版本")
        document = {"schemaVersion": 1, "name": profile["name"], "enabled": profile["enabled"],
                    "version": version, "config": profile["config"],
                    "overrides": profile.get("overrides", [])}
        validated.append((version, validate_version_file(document, version)))
        seen.add(version)

    directory.mkdir(parents=True, exist_ok=True)
    for version, profile in validated:
        path = directory / f"{version}.json"
        document = {"schemaVersion": 1, "name": profile["name"], "enabled": profile["enabled"],
                    "version": version, "config": profile["config"], "overrides": profile["overrides"]}
        if path.is_file():
            try:
                if json.loads(path.read_text(encoding="utf-8-sig")) == document:
                    continue
            except (OSError, ValueError):
                pass
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=directory,
                                             prefix=f".{version}.", suffix=".tmp", delete=False) as temporary:
                json.dump(document, temporary, ensure_ascii=False, indent=2, allow_nan=False)
                temporary.write("\n")
                temporary.flush()
                os.fsync(temporary.fileno())
                temporary_path = Path(temporary.name)
            os.replace(temporary_path, path)
        finally:
            if temporary_path is not None and temporary_path.exists():
                temporary_path.unlink()
