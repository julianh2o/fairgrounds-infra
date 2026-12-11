"""Emit only the Docker metadata used by Olympus."""

import json
import shutil
import subprocess
from pathlib import PurePosixPath


def docker(*args):
    return subprocess.check_output(("docker", *args), text=True)


def collect():
    if not shutil.which("docker"):
        return []
    containers = docker("ps", "-q", "--no-trunc").split()
    if not containers:
        return []
    rows = []
    images = {}
    for container in json.loads(docker("container", "inspect", *containers)):
        image_id = container["Image"]
        if image_id not in images:
            images[image_id] = json.loads(docker("image", "inspect", image_id))[0]
        image = images[image_id]
        labels = container["Config"]["Labels"] or {}
        directory = PurePosixPath(labels.get("com.docker.compose.project.working_dir", ""))
        stack = directory.name if directory.parent == PurePosixPath("/opt") else ""
        rows.append({
            "container": container["Name"].lstrip("/"),
            "stack": stack,
            "project": labels.get("com.docker.compose.project", ""),
            "service": labels.get("com.docker.compose.service", ""),
            "image": container["Config"]["Image"],
            "imageId": image_id,
            "digests": image.get("RepoDigests") or [],
            "created": container["Created"],
            "architecture": image["Architecture"],
            "os": image["Os"],
        })
    return rows


if __name__ == "__main__":
    print(json.dumps(collect()))
