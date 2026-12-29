"""Local device plans and read-only ChirpStack inventory snapshots."""

import json
import sqlite3

import yaml


def catalog(project):
    data = yaml.safe_load((project / "templates/catalog.yaml").read_text(encoding="utf-8"))
    if data["version"] != 1:
        raise ValueError("Unsupported template catalog version")
    return data


def pin_defaults(data, board, sensor):
    battery = data["boards"][board]["battery"]
    return {**data["radio"]["pins"], **data["sensors"][sensor]["pins"],
            **data["batteries"][battery]["pins"]}


def validate_pins(pins):
    used = {}
    for role, pin in pins.items():
        if pin not in {4, 5, 13, 14, 16, 17, 18, 19, 21, 22, 23, 25, 26, 27, 32, 33, 34, 35, 36, 39}:
            return f"GPIO{pin} is outside the supported WROOM pin set."
        if pin in used:
            return f"GPIO{pin} is assigned to both {used[pin]} and {role}."
        if pin >= 34 and role not in ("ADC", "MISO", "DIO0"):
            return f"{role} requires an output or internal pull-up on this board."
        if role == "ADC" and pin < 32:
            return "Use an ADC1 pin for battery sensing."
        used[pin] = role
    return ""


def plan_status(plan, servers):
    if plan.get("dev_eui"):
        return "Provisioned" if plan.get("provisioned") else "Registered"
    # Older plans only saved the target IDs. Infer a display status, never an identity for writes.
    if ("dev_eui" not in plan and plan.get("sensor") == "mcp9808"
            and plan.get("profile") and plan.get("application")):
        snapshot = servers.get(plan.get("scope"), {})
        devices = snapshot.get("devices", {}).get(plan["application"], [])
        matches = [item for item in devices if item.get("tagged") and item["name"] == plan["name"]
                   and item.get("profile_id") == plan["profile"]]
        if len(matches) == 1:
            return "Provisioned*" if matches[0].get("seen") not in (None, "", "Never") else "Registered*"
    return "Draft"


class Inventory:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS plans (
                id INTEGER PRIMARY KEY, config TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS snapshots (
                scope TEXT PRIMARY KEY, catalog TEXT NOT NULL
            );
        """)

    def save(self, plan, identifier=None):
        with self.db:
            row = self.db.execute(
                "INSERT INTO plans(id, config) VALUES(?, ?) "
                "ON CONFLICT(id) DO UPDATE SET config=excluded.config",
                (identifier, json.dumps(plan)),
            )
            return identifier if identifier is not None else row.lastrowid

    def plans(self):
        return [(key, json.loads(config)) for key, config in self.db.execute("SELECT id, config FROM plans")]

    def snapshot(self, scope, result):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO snapshots VALUES(?,?)", (scope, json.dumps(result)))

    def servers(self):
        return {key: json.loads(config) for key, config in self.db.execute(
            "SELECT scope, catalog FROM snapshots ORDER BY scope"
        )}
