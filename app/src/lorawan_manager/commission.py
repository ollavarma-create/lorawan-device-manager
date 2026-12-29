"""Create-only provisioning of new MCP9808 bench nodes."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import secrets

import grpc
from chirpstack_api import api, common


def profile_template(tenant, seconds):
    return api.DeviceProfile(
        tenant_id=tenant, name=f"MCP9808 EU868 v1 ({seconds}s)",
        region=common.EU868, mac_version=common.LORAWAN_1_0_4,
        reg_params_revision=common.RP002_1_0_4, supports_otaa=True,
        adr_algorithm_id="default", uplink_interval=seconds,
        payload_codec_runtime=api.JS,
        payload_codec_script=Path("payloads/mcp9808-v1/decode.js").read_text(encoding="utf-8"),
        measurements={"temp": api.Measurement(name="Temperature (°C)", kind=api.GAUGE),
                      "bench_sample": api.Measurement(name="Bench sample", kind=api.STRING)})


def matches(actual, expected):
    for key in ("tenant_id", "region", "mac_version", "reg_params_revision", "supports_otaa",
                "supports_class_b", "supports_class_c", "uplink_interval", "payload_codec_runtime",
                "is_relay", "is_relay_ed"):
        if getattr(actual, key) != getattr(expected, key):
            return False
    return (actual.payload_codec_script.strip() == expected.payload_codec_script.strip()
            and all(k in actual.measurements and actual.measurements[k].kind == m.kind
                    for k, m in expected.measurements.items()))


def commission(operation, opts, tenant, call, apps, profiles, devices, profile_list):
    eui = opts["eui"]
    if not re.fullmatch("[0-9a-f]{16}", eui):
        raise ValueError("Invalid DevEUI.")
    if operation == "bench_ota":
        minutes = opts["minutes"]
        if type(minutes) is not int or not 1 <= minutes <= 15:
            raise ValueError("OTA duration must be 1–15 minutes.")
        device = call(devices.Get, api.GetDeviceRequest(dev_eui=eui)).device
        if (device.application_id != opts["application"] or device.device_profile_id != opts["profile"]
                or device.tags.get("managed_by") != "lorawan-device-manager" or device.is_disabled):
            raise ValueError("Device no longer matches the managed plan. Refresh inventory.")
        actual = call(profiles.Get, api.GetDeviceProfileRequest(id=device.device_profile_id)).device_profile
        if not matches(actual, profile_template(tenant, opts["seconds"])):
            raise ValueError("The active profile does not match the MCP9808 bench.")
        item = api.DeviceQueueItem(dev_eui=eui, f_port=1, confirmed=False, data=bytes((2, minutes)))
        return {"queue_id": call(devices.Enqueue, api.EnqueueDeviceQueueItemRequest(queue_item=item)).id}

    if operation == "bench_sample":
        now = datetime.now(timezone.utc)
        req = api.GetDeviceMetricsRequest(dev_eui=eui, aggregation=common.HOUR)
        req.start.FromDatetime(now - timedelta(hours=1))
        req.end.FromDatetime(now)
        states = call(devices.GetMetrics, req).states
        sample = states["bench_sample"].value if "bench_sample" in states else ""
        identifier, _, value = sample.partition(":")
        if identifier and identifier == opts["bench_id"] and value and -40 <= float(value) <= 125:
            return {"temperature": float(value)}
        return {"waiting": True}

    # Tenant tokens may get PERMISSION_DENIED on Get for an unknown DevEUI.
    # Enumerate authorized applications and rely on Create for atomic uniqueness.
    from .chirpstack import list_items

    applications = list(list_items(lambda r: call(apps.List, r), api.ListApplicationsRequest,
                                   tenant_id=tenant))
    for app in applications:
        rows = list_items(lambda r: call(devices.List, r), api.ListDevicesRequest,
                          application_id=app.id, search=eui)
        if any(row.dev_eui.lower() == eui for row in rows):
            return {"message": "DevEUI already registered. No keys or device settings were changed."}

    seconds = opts["seconds"]
    expected = profile_template(tenant, seconds)
    app_id, profile_id = opts["application"], opts["profile"]
    app_name = opts["new_app"].strip()
    if app_id:
        app = call(apps.Get, api.GetApplicationRequest(id=app_id)).application
        if app.tenant_id != tenant:
            raise ValueError("Application is outside the selected tenant.")
        app_name = app.name
    elif any(a.name.casefold() == app_name.casefold() for a in applications):
        raise ValueError("Application already exists. Refresh inventory and select it.")
    elif not app_name:
        raise ValueError("Enter a new application name.")

    if not profile_id:
        profile_id = next((p.id for p in profile_list() if p.name == expected.name), "")
    profile_name = expected.name
    if profile_id:
        actual = call(profiles.Get, api.GetDeviceProfileRequest(id=profile_id)).device_profile
        if not matches(actual, expected):
            raise ValueError("Profile mismatch. Use a dedicated MCP9808 profile with the bench codec, "
                             "measurements, EU868 OTAA Class A and the same interval. No changes made.")
        profile_name = actual.name
    preview = dict(application=app_id, profile=profile_id, app_name=app_name, profile_name=profile_name)
    if operation == "bench_check":
        return preview
    if operation != "bench_create" or opts["preview"] != preview:
        raise ValueError("Target changed. Check again before creating the device.")

    # For 1.0.x ChirpStack stores the AppKey in the nwk_key field.
    join = opts["join"]
    if not re.fullmatch("[0-9a-f]{16}", join) or not int(join, 16):
        raise ValueError("Invalid JoinEUI.")
    key = secrets.token_hex(16)
    marker = secrets.token_hex(12)
    if not app_id:
        app_id = call(apps.Create, api.CreateApplicationRequest(
            application=api.Application(tenant_id=tenant, name=app_name))).id
    if not profile_id:
        profile_id = call(profiles.Create, api.CreateDeviceProfileRequest(device_profile=expected)).id
    device = api.Device(dev_eui=eui, name=opts["name"], application_id=app_id,
                        device_profile_id=profile_id, join_eui=join,
                        tags={"managed_by": "lorawan-device-manager"},
                        variables={"bench_id": marker})
    call(devices.Create, api.CreateDeviceRequest(device=device))
    keys = api.DeviceKeys(dev_eui=eui, nwk_key=key, app_key="0"*32, gen_app_key="0"*32)
    try:
        call(devices.CreateKeys, api.CreateDeviceKeysRequest(device_keys=keys))
    except grpc.RpcError as error:
        return {"message": f"Device created, key installation unconfirmed ({error.code().name}). "
                           "Inspect OTAA keys in ChirpStack. USB has not been written."}
    return dict(application=app_id, profile=profile_id, key=key, bench_id=marker)
