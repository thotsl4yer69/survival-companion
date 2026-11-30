# Operating BLACKBOX on Windows

Launch `START_BLACKBOX.cmd` in the installation directory on the PC. The Windows launcher starts the dashboard, Vault-backed Kiwix and local Ollama. The Jetson installer is an alternate deployment path. Close the launcher window using Ctrl+C before switching versions. Keep a consistent backup of the application database and the node registry. Restoring an older database also restores older telemetry sequence counters. Re-enroll affected devices under fresh IDs/keys before resuming telemetry from a rolled-back backup.

## Optional encrypted field-node telemetry

The dashboard can remain on loopback. A separate HTTPS listener accepts signed telemetry only. Give the hub a fixed private IPv4 address and allow inbound TCP 8766 only from the intended device network. The installed ESP32 firmware targets the Espressif Arduino core 3.3.12. It authenticates the hub with its provisioned CA and signs each reading with its own Ed25519 seed. Configure a working RTC or a local NTP server at the hub IP so the device can validate certificate dates offline.

On the provisioning PC, use Python 3.11 or 3.12 with the packages in `deploy/requirements-telemetry.lock`. Prepare wheels on a connected matching machine with `python -m pip download --require-hashes --only-binary=:all: -r deploy/requirements-telemetry.lock -d wheels`. Install offline with `python -m pip install --no-index --find-links wheels --require-hashes -r deploy/requirements-telemetry.lock`. Keep the hub and node secrets in directories accessible only to the operator and the operating account. Windows file protection depends on the directory's ACL.

From the Ghostlink project directory, using the installation's Python:

1. Run `python deploy/create_hub_identity.py PRIVATE_DIR HUB_IP`. Use a new private directory. This produces a local CA certificate, hub certificate and private hub key. The CA signing key is ephemeral. Reprovision the trust anchor on devices when replacing this hub identity, changing IP address or before the two-year certificate expiry.
2. For each node, run `python deploy/generate_node_config.py --server HUB_IP --node-id NODE_ID --ca PRIVATE_DIR/ca.crt --registry PRIVATE_DIR/nodes.sqlite3 --ssid WIFI_NAME --wifi-password WIFI_PASSWORD --output PRIVATE_NODE_DIR/secrets.h`. Give each node a distinct ID and private directory. The generator refuses to overwrite existing identity files. The registry contains only public keys. Protect credentials from shell history or other accounts on the provisioning PC.
3. Build the sketch in `firmware/esp32s3-node` with the matching private header beside the sketch, and upload to its corresponding device. Retain the persistent sequence counter across restarts. Register a fresh identity after erasing device storage.
4. Before starting the Windows launcher, set `BLACKBOX_NODE_REGISTRY`, `BLACKBOX_NODE_TLS_CERT` and `BLACKBOX_NODE_TLS_KEY` to absolute paths for `nodes.sqlite3`, `hub.crt` and `hub.key`. Set `BLACKBOX_NODE_HOST` to the hub's private IP. `BLACKBOX_NODE_PORT` defaults to 8766. Subsequent enrollments appear without a restart.
5. Check the dashboard's Sensors view for the node ID, reading and timestamp. Each node has a separate replay counter. If a device is lost, disable the telemetry listener until the enrolled key has been revoked or the registry replaced with trusted enrollments.

## Using existing Vault content

Store the provisioned Vault on a local volume. Use the Desktop Forge wrapper's `status` and `verify --strict` commands to inspect the inventory and check file digests. A digest check compares the current content with the local inventory. Record the provenance of any custom documents you add. The signed multi-source ingestion workflow is specified for a later phase.

