"""A Fuseki server for the integration tier, and throwaway TDB2 datasets on it.

The Apache Jena project publishes no Fuseki image; ``secoresearch/fuseki`` is
maintained and pinned here by digest, so a moved tag cannot change what the
tests ran on. Its preconfigured ``ds`` dataset unions its named graphs, so the
tests never use it: they create a dataset of their own through the admin API.
"""

from __future__ import annotations

import shutil
import subprocess
import time

import requests

#: Jena/Fuseki 6.3.0, pinned by its image index digest. CI pins the same one.
FUSEKI_IMAGE = (
    "secoresearch/fuseki:6.3.0"
    "@sha256:b2d63a33dd8dad84b1d1df93b23630d6844c11ab02bfa7e6ecc19d6c862d98bf"
)
ADMIN_PASSWORD = "lazycim-test"
ADMIN = ("admin", ADMIN_PASSWORD)


class FusekiUnavailable(RuntimeError):
    """No Fuseki server could be started or reached."""


def start_container() -> tuple[str, str]:
    """Start the pinned image on a free local port: ``(container id, base url)``."""
    if shutil.which("docker") is None:
        raise FusekiUnavailable("docker not on PATH")
    run = ["docker", "run", "-d", "--rm", "-p", "127.0.0.1::3030"]
    run += ["-e", f"ADMIN_PASSWORD={ADMIN_PASSWORD}"]
    run += ["-e", "ENABLE_UPDATE=true", "-e", "ENABLE_DATA_WRITE=true"]
    try:
        started = subprocess.run(
            [*run, FUSEKI_IMAGE],
            check=True,
            capture_output=True,
            text=True,
            timeout=300,
        )
        container = started.stdout.strip()
        port = subprocess.run(
            ["docker", "port", container, "3030/tcp"],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except subprocess.CalledProcessError as error:
        raise FusekiUnavailable(error.stderr) from error
    except subprocess.TimeoutExpired as error:
        raise FusekiUnavailable(f"docker timed out: {error}") from error
    host_port = port.stdout.splitlines()[0].rsplit(":", 1)[1]
    return container, f"http://127.0.0.1:{host_port}"


def wait_until_up(base_url: str, timeout: float = 90.0) -> None:
    """Poll ``GET {base}/$/ping`` until it answers 200."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            if requests.get(f"{base_url}/$/ping", timeout=5).status_code == 200:
                return
        except requests.RequestException:
            pass
        if time.monotonic() > deadline:
            raise FusekiUnavailable(f"{base_url} did not answer /$/ping in {timeout} s")
        time.sleep(0.5)


def create_tdb2_dataset(base_url: str, name: str) -> str:
    """Create the TDB2 dataset ``name`` and return its URL.

    Only 200 is accepted. A 409 means the dataset already exists, so this run
    did not create it, and the tests would ``DROP ALL`` it: that raises too.
    """
    response = requests.post(
        f"{base_url}/$/datasets",
        data={"dbName": name, "dbType": "tdb2"},
        auth=ADMIN,
        timeout=30,
    )
    if response.status_code != 200:
        response.raise_for_status()
        raise FusekiUnavailable(f"creating {name}: HTTP {response.status_code}")
    return f"{base_url}/{name}"


def delete_dataset(base_url: str, name: str) -> None:
    """Delete the dataset ``name``; one already gone (404) is fine."""
    response = requests.delete(f"{base_url}/$/datasets/{name}", auth=ADMIN, timeout=30)
    if response.status_code not in (200, 404):
        response.raise_for_status()


def stop_container(container_id: str) -> None:
    subprocess.run(
        ["docker", "rm", "-f", container_id],
        check=False,
        capture_output=True,
        timeout=60,
    )
