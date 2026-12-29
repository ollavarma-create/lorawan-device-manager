from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .editor import DeviceEditor, TargetDialog
from .temperature import TemperatureBench
from .inventory import Inventory, catalog, plan_status


class Fleet(QWidget):
    def __init__(self, project, settings):
        super().__init__()
        self.project = project
        self.settings = settings
        self.data = catalog(project)
        folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
        folder.mkdir(parents=True, exist_ok=True)
        self.store = Inventory(folder / "devices.sqlite3")
        layout = QVBoxLayout(self)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        new = QPushButton("New device…")
        new.clicked.connect(lambda: self.edit_plan(new=True))
        self.edit = QPushButton("Edit…")
        self.edit.clicked.connect(lambda: self.edit_plan())
        self.clone = QPushButton("Clone…")
        self.clone.clicked.connect(lambda: self.edit_plan(clone=True))
        self.temperature = QPushButton("Build / USB…")
        self.temperature.setToolTip("Build a selected MCP9808 development board plan with its GPIO pins and interval.")
        self.temperature.clicked.connect(self.open_temperature)
        for button in (new, self.edit, self.clone, self.temperature):
            actions.addWidget(button)
        self.drain = QPushButton("Drain tools…")
        self.drain.setToolTip("Manage drain bench profiles, copy the decoder or queue a drain command.")
        self.drain.clicked.connect(settings.open_drain)
        actions.addWidget(self.drain)
        actions.addStretch()
        sync = QPushButton("ChirpStack connections…")
        sync.clicked.connect(settings.open_connections)
        actions.addWidget(sync)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Device / application", "Hardware or profile", "Power / last seen (UTC)", "Status"])
        self.tree.setColumnWidth(0, 300)
        self.tree.setColumnWidth(1, 240)
        self.tree.setColumnWidth(2, 170)
        self.tree.currentItemChanged.connect(self.selection_changed)
        layout.addWidget(self.tree)
        self.tip = QLabel()
        self.tip.setWordWrap(True)
        self.tip.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.tip)
        settings.inventory_ready.connect(self.update_server)
        self.reload()

    def update_server(self, scope, result):
        self.store.snapshot(scope, result)
        self.reload()

    def reload(self):
        self.tree.clear()
        plans = QTreeWidgetItem(self.tree, ["Local device plans"])
        servers = self.store.servers()
        for identifier, plan in self.store.plans():
            board = self.data["boards"].get(plan["board"], {})
            row = QTreeWidgetItem(plans, [plan["name"], board.get("name", plan["board"]),
                                         plan["power"], plan_status(plan, servers)])
            if row.text(3).endswith("*"):
                row.setToolTip(3, "Inferred from one manager-tagged inventory match by name, application and profile.")
            row.setData(0, Qt.ItemDataRole.UserRole, (identifier, plan))
        for scope, snapshot in servers.items():
            transport, address, tenant = scope.split("|")
            if self.settings.connections.findData(scope) < 0:
                self.settings.connections.addItem(f"{address} · {tenant} · {transport}", scope)
            root = QTreeWidgetItem(self.tree, [address, tenant, snapshot["updated"], "Snapshot"])
            root.setToolTip(0, f"{transport} · {tenant}")
            for name, app_id in snapshot["applications"]:
                app = QTreeWidgetItem(root, [name])
                for device in snapshot["devices"][app_id]:
                    row = QTreeWidgetItem(app, [device["name"], device["profile"], device["seen"],
                                                "Manager tag" if device["tagged"] else "External"])
                    row.setToolTip(0, device["eui"])
        self.tree.expandAll()
        self.selection_changed()

    def selection_changed(self):
        row = self.tree.currentItem()
        self.selected = row.data(0, Qt.ItemDataRole.UserRole) if row else None
        self.edit.setEnabled(bool(self.selected))
        self.clone.setEnabled(bool(self.selected))
        drain = bool(self.selected and self.selected[1].get("encoding") == "drain-v1")
        self.drain.setVisible(drain)
        self.temperature.setVisible(not drain)
        self.temperature.setEnabled(bool(self.selected and self.selected[1]["sensor"] == "mcp9808"))
        if self.selected:
            plan = self.selected[1]
            self.tip.setText(f"{plan['sensor']} · {plan['encoding']} · {plan['seconds']} s · "
                             f"{row.text(3)} · {plan.get('dev_eui') or 'Local device plan'}")
        else:
            self.tip.setText("Open ChirpStack connections and refresh inventory to load registered devices. "
                             "New device works offline. Server snapshots are read-only.")

    def target_servers(self):
        servers = self.store.servers()
        settings = self.settings
        if settings.connected:
            servers[settings.credential_scope()] = {
                key: [(box.itemText(i), box.itemData(i)) for i in range(box.count()) if box.itemData(i)]
                for key, box in (("applications", settings.application), ("profiles", settings.profile))
            }
        return servers

    def open_temperature(self):
        identifier, plan = self.selected

        def save():
            self.store.save(plan, identifier)
            row = self.tree.currentItem()
            row.setData(0, Qt.ItemDataRole.UserRole, (identifier, plan))
            row.setText(3, plan_status(plan, self.store.servers()))
            self.selection_changed()

        def choose_target():
            editor = TargetDialog(dialog, self.target_servers(), plan)
            if editor.exec():
                target = dict(scope=editor.server.currentData(), application=editor.application.currentData(),
                              profile=editor.profile.currentData())
                if any(plan.get(k) != v for k, v in target.items()):
                    plan["dev_eui"] = ""
                    plan.pop("provisioned", None)
                plan.update(target)
                save()
                dialog.status.setText(f"Local target saved: {editor.application.currentText()} · "
                                      f"{editor.profile.currentText()}. Use Provision device to register.")
            editor.deleteLater()

        try:
            dialog = TemperatureBench(self, self.project, plan, choose_target, self.settings, save)
        except ValueError as error:
            QMessageBox.warning(self, "Review device plan", str(error))
            return
        dialog.exec()
        dialog.deleteLater()

    def edit_plan(self, new=False, clone=False):
        identifier, plan = (None, None) if new else self.selected
        if plan and (plan["template"] not in self.data["devices"]
                     or plan["board"] not in self.data["boards"]
                     or plan["sensor"] not in self.data["sensors"]
                     or plan["power"] not in self.data["power"]
                     or plan["encoding"] not in self.data["sensors"][plan["sensor"]]["formats"]):
            QMessageBox.warning(self, "Missing template", "Restore the original template before editing this plan.")
            return
        editor = DeviceEditor(self, self.data, self.target_servers(), plan, clone)
        if editor.exec():
            if plan and not clone and all(
                    editor.plan[k] == plan[k] for k in ("scope", "application", "profile", "board", "sensor")):
                for key in ("dev_eui", "provisioned", "ota_eui"):
                    if key in plan:
                        editor.plan[key] = plan[key]
            else:
                editor.plan["dev_eui"] = ""
            saved = self.store.save(editor.plan, None if clone else identifier)
            self.reload()
            plans = self.tree.topLevelItem(0)
            for index in range(plans.childCount()):
                row = plans.child(index)
                if row.data(0, Qt.ItemDataRole.UserRole)[0] == saved:
                    self.tree.setCurrentItem(row)
                    break
