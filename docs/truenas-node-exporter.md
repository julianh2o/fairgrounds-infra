# TrueNAS SCALE 24.04 node exporter

`inventory.yaml` adds `truenas` (`10.10.0.6:9100`) to the existing Prometheus
`node_exporter` job, with `instance` and `host` both set to `truenas`. It does not
install or manage anything on the NAS.

## 1. NAS app — manual, separate from Prometheus

On SCALE 24.04 (Dragonfish), open **Apps → Discover Apps → Launch Docker Image**
(called **Custom App** in the [24.04 UI reference][wizard]). This is the
Kubernetes-backed wizard, not the Docker Compose YAML UI from SCALE 24.10+.
Configure a single `node-exporter` instance with these settings:

| Setting | Value |
| --- | --- |
| Container Images | `prom/node-exporter`, with an approved, pinned release tag |
| Container Entrypoint | Leave the image entrypoint unchanged. Under **Container Args**, add `--path.rootfs=/host` and `--collector.zfs` as separate arguments. |
| Networking | Enable access to the node network namespace (`hostNetwork: true`). The exporter listens directly on TCP `9100`; leave Port Forwarding empty and confirm `9100` is available. |
| Pod PID namespace | Host PID (`hostPID: true`), so the exporter sees host processes and PID 1's mount table. |
| Storage → Host Path Volumes | Host path `/`, mount path `/host`, **Read Only** enabled. |

**Wizard limitation:** The stock 24.04 iX custom-app chart does not expose or
render `hostPID` (see the [wizard fields][ix-questions] and [pod template][ix-pod]).
If the wizard cannot set host PID or rejects the read-only root mount, stop
before installing. Use a separately reviewed SCALE 24.04-compatible app/chart
that supports both settings. Do not substitute
privileged mode or turn off host-path safety checks to get past validation.

Keep the unauthenticated metrics endpoint on the trusted network, reachable
from Prometheus on `europa`. Do not publish it through Caddy or forward it to
the internet.

### Verify the app before deploying the scrape config

After the app is running, check from `europa` (or the same network path that
Prometheus uses):

```bash
curl --fail --silent --show-error --max-time 10 http://10.10.0.6:9100/metrics \
  | grep -E '^(node_uname_info|node_filesystem_size_bytes|node_zfs_[a-zA-Z0-9_]+)[{ ]'
```

Confirm `node_uname_info` names the NAS, filesystem samples describe host
mounts/datasets, and actual `node_zfs_*` samples are present. HTTP 200 alone
only proves the endpoint responds. If any are missing, check the app logs,
namespace settings, and read-only mount before proceeding.

## 2. Prometheus config — separate manual deployment

Only after the direct metrics check passes, deploy the updated inventory from
an approved `fairgrounds-infra` checkout:

```bash
./run services deploy prometheus
```

`inventory.yaml` is also a CI deployment trigger. To keep the rollout manual,
ensure the push to `main` uses the workflow's uppercase `SKIP` subject prefix;
a normal push to `main` can deploy before the exporter is ready.

After deployment, check Prometheus **Status → Targets** for an **UP**
`node_exporter` target at `http://10.10.0.6:9100/metrics`. Confirm
`up{job="node_exporter",instance="truenas"}` is `1` and that this instance
has filesystem and ZFS samples in Prometheus.

[wizard]: https://www.truenas.com/docs/scale/24.04/scaleuireference/apps/installcustomappscreens/
[ix-questions]: https://github.com/truenas/charts/blob/master/charts/ix-chart/2403.0.0/questions.yaml
[ix-pod]: https://github.com/truenas/charts/blob/master/charts/ix-chart/2403.0.0/templates/_workload.tpl
