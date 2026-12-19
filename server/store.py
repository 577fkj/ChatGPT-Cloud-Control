import base64
import json
import secrets
import sqlite3
import time
from pathlib import Path

from .protocol import request_summary, read_har
from .versions import client_version, version_key, version_order


class Store:
    def __init__(self, directory: Path):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(directory / "state.sqlite3", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL NOT NULL, source TEXT NOT NULL,
                url TEXT NOT NULL, headers TEXT NOT NULL, body BLOB NOT NULL, decoded TEXT NOT NULL,
                encoding TEXT NOT NULL, response TEXT, error TEXT);
            CREATE TABLE IF NOT EXISTS overrides (
                section TEXT NOT NULL, id TEXT NOT NULL, path TEXT NOT NULL, value TEXT NOT NULL,
                PRIMARY KEY(section, id, path));
        """)
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(requests)")}
        with self.db:
            if "client_version" not in columns:
                self.db.execute("ALTER TABLE requests ADD COLUMN client_version TEXT NOT NULL DEFAULT 'unknown'")
                for row in self.db.execute("SELECT id,decoded FROM requests").fetchall():
                    self.db.execute("UPDATE requests SET client_version=? WHERE id=?",
                                    (version_key(client_version(json.loads(row[1]))), row[0]))
            if "replay_response" not in columns:
                self.db.execute("ALTER TABLE requests ADD COLUMN replay_response TEXT")
        if self.get("requestRetention") is None:
            self.set("requestRetention", 10)
        if self.get("admin_password") is None:
            self.set("admin_password", secrets.token_urlsafe(18))
        if self.get("network") is None:
            self.set("network", {"proxy": "", "upstreamIp": "", "githubRepo": "577fkj/ChatGPT-Cloud-Control",
                                 "githubBranch": "main", "githubPath": "rules/catalog.json", "githubToken": "",
                                 "fetchMissingVersionFromUpstream": True})
        else:
            network = self.get("network")
            if "githubToken" not in network and not network.get("githubRepo"):
                network["githubRepo"] = "577fkj/ChatGPT-Cloud-Control"
            network.setdefault("githubToken", "")
            network.setdefault("fetchMissingVersionFromUpstream", True)
            self.set("network", network)

    def get(self, key, default=None):
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key, value):
        with self.db:
            self._write(key, value)
            if key == "config":
                self._bump_revision()

    def migrate_version_rules(self, version):
        with self.db:
            if self.get("versionRulesMigrated"):
                return
            profiles = self.get("versionConfigs", [])
            duplicate = any(row.get("version") and version_key(row["version"]) == version_key(version) for row in profiles)
            profile = {"id": secrets.token_urlsafe(10), "name": "版本 " + version_key(version), "enabled": not duplicate,
                       "version": version_key(version), "minVersion": "", "maxVersion": "", "revision": 1,
                       "config": self.get("config"), "overrides": self.overrides()}
            self._write("versionConfigs", profiles + [profile])
            self._write("currentProfileId", profile["id"])
            pending = self.get("pendingReplay")
            if pending and pending.get("profileId", "default") == "default":
                self._write("pendingReplay", {**pending, "profileId": profile["id"]})
            self._write("versionRulesMigrated", True)

    def update_profile(self, profile_id, revision, **changes):
        with self.db:
            profiles = self.get("versionConfigs", [])
            profile = next((row for row in profiles if row["id"] == profile_id), None)
            if profile is None:
                return "missing"
            if type(revision) is not int or profile["revision"] != revision:
                return "changed"
            profile.update(changes, revision=revision + 1)
            if "config" in changes:
                profile.pop("source", None)
            self._write("versionConfigs", profiles)

    def sync_version_configs(self, incoming):
        if not incoming:
            return {"added": 0, "updated": 0}
        with self.db:
            profiles = self.get("versionConfigs", [])
            added = updated = 0
            for item in incoming:
                version = version_key(item["version"])
                existing = next((row for row in profiles if row.get("version") and
                                 version_key(row["version"]) == version and
                                 not row.get("minVersion") and not row.get("maxVersion")), None)
                if existing is None:
                    profile = dict(item)
                    profile.update(id=secrets.token_urlsafe(10), version=version, revision=1,
                                   overrides=item.get("overrides", []))
                    profiles.append(profile)
                    added += 1
                    continue
                if existing.get("source") not in ("rules", "github"):
                    continue
                fields = ("name", "enabled", "version", "minVersion", "maxVersion", "config")
                changes = {key: item[key] for key in fields if existing.get(key) != item.get(key)}
                if not changes:
                    continue
                existing.update(changes, revision=existing["revision"] + 1, source=item.get("source", "github"))
                updated += 1
            if added or updated:
                self._write("versionConfigs", profiles)
        return {"added": added, "updated": updated}

    def profile_override(self, profile_id, revision, value, remove=False):
        profiles = self.get("versionConfigs", [])
        profile = next((row for row in profiles if row["id"] == profile_id), None)
        if profile is None:
            return "missing"
        fields = ("section", "id", "path")
        overrides = [row for row in profile.get("overrides", []) if any(row[key] != value[key] for key in fields)]
        if not remove:
            overrides.append({key: value[key] for key in (*fields, "value")})
        return self.update_profile(profile_id, revision, overrides=overrides)

    def _write(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, json.dumps(value, ensure_ascii=False, allow_nan=False)))

    def _bump_revision(self):
        self._write("configRevision", self.get("configRevision", 0) + 1)

    def capture(self, *, url, headers, body, decoded, encoding, response=None, source="client"):
        with self.db:
            cursor = self.db.execute("""INSERT INTO requests
                (created,source,url,headers,body,decoded,encoding,response) VALUES (?,?,?,?,?,?,?,?)""",
                (time.time(), source, url, json.dumps(headers), body, json.dumps(decoded), encoding,
                 json.dumps(response) if response is not None else None))
            self.db.execute("UPDATE requests SET client_version=? WHERE id=?",
                            (version_key(client_version(decoded)), cursor.lastrowid))
            self._trim_requests()
        return cursor.lastrowid

    def _trim_requests(self):
        self.db.execute("""DELETE FROM requests WHERE id IN (
            SELECT id FROM (SELECT id,ROW_NUMBER() OVER (PARTITION BY client_version ORDER BY id DESC) AS position FROM requests)
            WHERE position>?)""", (self.get("requestRetention", 10),))

    def set_retention(self, count):
        if type(count) is not int or not 1 <= count <= 1000:
            raise ValueError("每个版本保留数量需要为 1 至 1000 的整数")
        with self.db:
            self._write("requestRetention", count)
            self._trim_requests()

    def import_har(self, raw):
        entries = read_har(raw)
        for entry in entries:
            self.capture(**entry)
            if entry["response"]:
                self.set("config", entry["response"])
        return len(entries)

    def requests(self, version=""):
        query = "SELECT id,created,source,encoding,decoded,error,client_version AS clientVersion,response IS NOT NULL AS hasResponse FROM requests"
        rows = self.db.execute(query + (" WHERE client_version=?" if version else "") + " ORDER BY id DESC",
                               (version_key(version),) if version else ()).fetchall()
        rows = sorted(rows, key=lambda row: (version_order(row["clientVersion"]), row["id"]), reverse=True)
        return [{**{k: row[k] for k in row.keys() if k != "decoded"}, "summary": request_summary(json.loads(row["decoded"]))} for row in rows]

    def request_versions(self):
        rows = self.db.execute("SELECT client_version AS version,COUNT(*) AS count,MAX(created) AS lastSeen FROM requests GROUP BY client_version").fetchall()
        return sorted([dict(row) for row in rows], key=lambda row: version_order(row["version"]), reverse=True)

    def request(self, request_id):
        row = self.db.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        for key in ("headers", "decoded", "response", "replay_response"):
            result[key] = json.loads(result[key]) if result[key] else None
        result["replayResponse"] = result.pop("replay_response")
        result["bodyBase64"] = base64.b64encode(result.pop("body")).decode()
        return result

    def replay_result(self, request_id, response=None, error=None, profile_id="default", client_version=None, stage=True):
        with self.db:
            if response is None:
                self.db.execute("UPDATE requests SET error=? WHERE id=?", (error, request_id))
            else:
                self.db.execute("UPDATE requests SET replay_response=?,error=? WHERE id=?",
                                (json.dumps(response), error, request_id))
                if not stage:
                    return
                self._write("pendingReplay", {"id": secrets.token_urlsafe(18), "requestId": request_id,
                                             "fetchedAt": time.time(), "config": response,
                                             "profileId": profile_id, "clientVersion": client_version})

    def apply_replay_review(self, review_id, revision, config, cloud_rules, clear_overrides):
        with self.db:
            pending = self.get("pendingReplay")
            if pending is None or pending["id"] != review_id:
                return "replaced"
            profile_id = pending.get("profileId", "default")
            profiles = self.get("versionConfigs", [])
            profile = next((row for row in profiles if row["id"] == profile_id), None) if profile_id != "default" else None
            if profile_id != "default" and profile is None:
                return "replaced"
            current_revision = profile["revision"] if profile else self.get("configRevision", 0)
            if type(revision) is not int or revision != current_revision:
                return "changed"
            if config is not None:
                if profile:
                    overrides = [] if clear_overrides else [row for row in profile.get("overrides", [])
                        if (row["section"], row["id"]) not in cloud_rules]
                    profile.update(config=config, overrides=overrides, revision=profile["revision"] + 1)
                    self._write("versionConfigs", profiles)
                    self._write("pendingReplay", None)
                    return None
                self._write("config", config)
                if clear_overrides:
                    self.db.execute("DELETE FROM overrides")
                else:
                    self.db.executemany("DELETE FROM overrides WHERE section=? AND id=?", cloud_rules)
                self._bump_revision()
            self._write("pendingReplay", None)
        return None

    def overrides(self):
        return [{"section": r[0], "id": r[1], "path": json.loads(r[2]), "value": json.loads(r[3])}
                for r in self.db.execute("SELECT section,id,path,value FROM overrides")]

    def override(self, value, remove=False):
        identity = (value["section"], value["id"], json.dumps(value["path"]))
        with self.db:
            if remove:
                self.db.execute("DELETE FROM overrides WHERE section=? AND id=? AND path=?", identity)
            else:
                self.db.execute("INSERT OR REPLACE INTO overrides VALUES (?,?,?,?)", (*identity, json.dumps(value["value"], allow_nan=False)))
            self._bump_revision()

    def remove_rule_overrides(self, section, rule_id):
        with self.db:
            self.db.execute("DELETE FROM overrides WHERE section=? AND id=?", (section, rule_id))
            self._bump_revision()
