"""Read the application and device profile catalog from ChirpStack v4."""

import json
import sys

import grpc
from chirpstack_api import api


def list_catalog(address, tenant, token, tls):
    connect = (
        grpc.secure_channel(address, grpc.ssl_channel_credentials())
        if tls else grpc.insecure_channel(address)
    )
    metadata = (("authorization", f"Bearer {token}"),)
    with connect as channel:
        services = {
            "applications": (api.ApplicationServiceStub(channel), api.ListApplicationsRequest),
            "profiles": (api.DeviceProfileServiceStub(channel), api.ListDeviceProfilesRequest),
        }
        catalog = {}
        for key, (service, request) in services.items():
            items = []
            while True:
                result = service.List(
                    request(tenant_id=tenant, limit=100, offset=len(items)),
                    metadata=metadata,
                    timeout=5,
                )
                items.extend((item.name, item.id) for item in result.result)
                if not result.result or len(items) >= result.total_count:
                    break
            catalog[key] = items
    return catalog


def main():
    try:
        result = list_catalog(**json.load(sys.stdin))
    except grpc.RpcError as error:
        print(json.dumps({"error": error.code().name}))
    else:
        print(json.dumps(result))


if __name__ == "__main__":
    main()
