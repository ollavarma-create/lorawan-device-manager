"""ChirpStack v4 operations for inventory and bench devices."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import grpc
from chirpstack_api import api, common


PROFILE_NAME = "Drain Bench EU868 v1"
PROFILE_FIELDS = {
    "region": common.EU868,
    "mac_version": common.LORAWAN_1_0_4,
    "reg_params_revision": common.RP002_1_0_3,
    "supports_otaa": True,
    "supports_class_b": False,
    "supports_class_c": False,
    "payload_codec_runtime": api.JS,
}


def codec_script():
    return Path("payloads/drain-v1/decode.js").read_text(encoding="utf-8")


def profile_status(profile):
    fields = [name for name, value in PROFILE_FIELDS.items() if getattr(profile, name) != value]
    if fields:
        return {"compatible": False, "reason": "Different settings: " + ", ".join(fields)}
    # Compare against the known codec without executing server-supplied JavaScript.
    if profile.payload_codec_script.strip() != codec_script().strip():
        return {"compatible": False, "reason": "Codec compatibility could not be verified."}
    return {"compatible": True, "reason": "Matches the drain bench radio settings and v1 codec."}


def downlink_payload(command, value):
    if command == "interval" and 60 <= value <= 65535:
        return b"\x01" + value.to_bytes(2, "big")
    if command == "ota" and 1 <= value <= 255:
        return bytes((0x02, value))
    raise ValueError("Invalid drain bench command or value.")


def list_items(list_page, request, **fields):
    offset = 0
    while True:
        response = list_page(request(limit=100, offset=offset, **fields))
        yield from response.result
        offset += len(response.result)
        if not response.result or offset >= response.total_count:
            break


def run(address, tenant, token, tls, operation, **options):
    channel = (
        grpc.secure_channel(address, grpc.ssl_channel_credentials())
        if tls else grpc.insecure_channel(address)
    )
    metadata = (("authorization", f"Bearer {token}"),)
    with channel:
        profiles = api.DeviceProfileServiceStub(channel)
        applications = api.ApplicationServiceStub(channel)
        devices = api.DeviceServiceStub(channel)

        def call(method, request):
            return method(request, metadata=metadata, timeout=5)

        def profile_list():
            return list_items(
                lambda req: call(profiles.List, req), api.ListDeviceProfilesRequest, tenant_id=tenant
            )

        def get_profile(identifier):
            return call(profiles.Get, api.GetDeviceProfileRequest(id=identifier)).device_profile

        if operation.startswith("bench_"):
            from .commission import commission
            return commission(operation, options, tenant, call, applications, profiles, devices, profile_list)

        if operation in ("catalog", "inventory"):
            apps = list_items(
                lambda req: call(applications.List, req), api.ListApplicationsRequest, tenant_id=tenant
            )
            result = {"applications": [(item.name, item.id) for item in apps],
                      "profiles": [(item.name, item.id) for item in profile_list()]}
            if operation == "inventory":
                result["devices"] = {}
                for _, app_id in result["applications"]:
                    registered = list_items(
                        lambda req: call(devices.List, req), api.ListDevicesRequest, application_id=app_id
                    )
                    result["devices"][app_id] = [
                        dict(name=item.name, eui=item.dev_eui, profile=item.device_profile_name,
                             profile_id=item.device_profile_id,
                             seen=item.last_seen_at.ToJsonString() if item.HasField("last_seen_at") else "Never",
                             tagged=item.tags.get("managed_by") == "lorawan-device-manager")
                        for item in registered
                    ]
                result["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
            return result
        if operation == "check":
            return profile_status(get_profile(options["profile"]))
        if operation == "create":
            for item in profile_list():
                if item.name == PROFILE_NAME:
                    status = profile_status(get_profile(item.id))
                    if status["compatible"]:
                        return {"profile": item.id, "reused": True}
                    return {"message": "A profile with this name exists but does not match the bench template. Review or rename it in ChirpStack."}
            profile = api.DeviceProfile(
                tenant_id=tenant, name=PROFILE_NAME, **PROFILE_FIELDS,
                description="Foundation drain sensor bench test. fPort 1, two-byte payload.",
                adr_algorithm_id="default", uplink_interval=60,
                auto_detect_measurements=True, payload_codec_script=codec_script(),
            )
            response = call(profiles.Create, api.CreateDeviceProfileRequest(device_profile=profile))
            return {"profile": response.id, "reused": False}

        profile_id = options["profile"]
        if not profile_status(get_profile(profile_id))["compatible"]:
            return {"message": "The selected profile must match the drain bench template."}
        if operation == "devices":
            items = list_items(
                lambda req: call(devices.List, req), api.ListDevicesRequest,
                application_id=options["application"], device_profile_id=profile_id,
            )
            return {"devices": [(item.name, item.dev_eui) for item in items]}
        if operation == "enqueue":
            device = call(devices.Get, api.GetDeviceRequest(dev_eui=options["dev_eui"])).device
            if (device.application_id, device.device_profile_id) != (options["application"], profile_id):
                return {"message": "The device no longer belongs to the selected application and profile."}
            item = api.DeviceQueueItem(
                dev_eui=device.dev_eui, f_port=1, confirmed=False,
                data=downlink_payload(options["command"], options["value"]),
            )
            response = call(devices.Enqueue, api.EnqueueDeviceQueueItemRequest(queue_item=item))
            return {"queue_id": response.id}
        raise ValueError("Unknown ChirpStack operation.")


def main():
    try:
        result = run(**json.load(sys.stdin))
    except grpc.RpcError as error:
        result = {"error": error.code().name}
    except (OSError, ValueError) as error:
        result = {"message": str(error)}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
