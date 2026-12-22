"""Gerbang image amd64 terarah PR193. Persiapan privat; bukan izin dispatch."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid

PRODUCT = "164c5ad24d9b7bc14772da476c7b9d5f0bcb38ee"
BASE = "e2e386cedaedd89ec66fc5c746d44fcdcfc4dab9"
TREE = "0ccf213c01a87205ce9926f01b582143fa2a1ae3"
FILE = "app/services/pengiriman_pk.py"
FILE_SHA = "dc7c00acb8d283dec500966564f87c112205579e4763971a55844bdb8d7c0083"
DOCKER_SHA = "5f1a79e527b476a1a59521fa11948d36499d71408f4747fe3918f734cdcc0e19"
PG = "postgres:18.6@sha256:e3d24f6906d0760bf4da0dae872415391ededefad23fd471c47dc53b0ddf3c42"
REF = "refs/heads/codex/padiflow-transfer-direct-image-v1"
LABEL = "io.hmu.qa.transfer-image"
HTTP_PROBE = 'import json,sys,urllib.error,urllib.request\npath=sys.argv[1]\nassert path in ("/health","/api/transfer-bertahap")\nclass NoRedirect(urllib.request.HTTPRedirectHandler):\n    def redirect_request(self,req,fp,code,msg,headers,newurl):\n        return None\nopener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())\nstatus=None\nbody=b""\ntry:\n    with opener.open("http://127.0.0.1:9000"+path,timeout=3) as response:\n        status=response.status\n        if path=="/health":\n            body=response.read(32768)\nexcept urllib.error.HTTPError as exc:\n    status=exc.code\nexcept OSError:\n    pass\nschema_ok=False\nif path=="/health" and status==200:\n    try:\n        schema_ok=json.loads(body).get("status")=="ok"\n    except (ValueError,AttributeError):\n        pass\nprint(json.dumps(dict(status=status,schema_ok=schema_ok)))\n'
BINS = ("padiflow-pelanggan-reader", "padiflow-return-out-local",
        "padiflow-ticket-threshold-settings", "padiflow-ticket-process-requirement",
        "padiflow-riwayat-navigasi", "padiflow-jeda-kondisi")

def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
    tmp.replace(path)

def emit(stage, **data):
    print(json.dumps(dict(stage=stage, **data), sort_keys=True), flush=True)

def command_error_category(stderr):
    value = stderr.lower()
    for marker, category in (
        ("no public port", "published-port-missing"),
        ("invalid publish", "publish-argument"),
        ("range of cpus", "cpu-allocation"),
        ("minimum memory limit", "memory-allocation"),
        ("network", "network-unavailable"),
        ("permission denied", "permission-denied"),
        ("cannot connect to the docker daemon", "docker-unavailable"),
        ("exec format error", "entrypoint-format"),
    ):
        if marker in value:
            return category
    return "unclassified"

def cleanup(out):
    """Hapus hanya resource berlabel UUID job ini; tanpa prune atau wildcard."""
    statefile = out / "state.json"
    if not statefile.exists():
        emit("cleanup", ok=True, started=False)
        return True
    state = json.loads(statefile.read_text())
    owner = state["owner"]
    if len(owner) != 32 or any(c not in "0123456789abcdef" for c in owner):
        raise RuntimeError("invalid-owner")
    errors = []
    clean_deadline = time.monotonic() + 150
    def cmd(args):
        remaining = clean_deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("cleanup-budget")
        return subprocess.run(args, text=True, capture_output=True, timeout=min(15, remaining))
    try:
        assert cmd(["docker", "info", "--format", "{{.OSType}}"]).stdout.strip() == "linux"
        anonymous_volumes = set()
        for kind, names in (("container", state["containers"]), ("volume", [state["volume"]]),
                            ("network", [state["network"]])):
            for name in names:
                listed = cmd(["docker", kind, "ls", *(["-a"] if kind == "container" else []),
                              "--filter", "label=" + LABEL + "=" + owner,
                              "--format", "{{.Name}}" if kind in ("network", "volume") else "{{.Names}}"])
                assert listed.returncode == 0
                if name not in listed.stdout.splitlines():
                    inventory = cmd(["docker", kind, "ls", *(["-a"] if kind == "container" else []),
                                     "--format", "{{.Name}}" if kind in ("network", "volume") else "{{.Names}}"])
                    if inventory.returncode != 0:
                        errors.append(kind + "-inventory")
                    elif name in inventory.stdout.splitlines():
                        errors.append(kind + "-ownership")
                    continue
                if kind == "container":
                    details = cmd(["docker", "container", "inspect", name])
                    assert details.returncode == 0
                    value = json.loads(details.stdout)[0]
                    assert value["Config"]["Labels"].get(LABEL) == owner
                    anonymous_volumes.update(m["Name"] for m in value.get("Mounts", [])
                                             if m["Type"] == "volume" and m["Name"] != state["volume"])
                removed = cmd(["docker", kind, "rm", *(["-f", "-v"] if kind == "container" else []), name])
                if removed.returncode != 0:
                    errors.append(kind + "-remove")
                verify = cmd(["docker", kind, "ls", *(["-a"] if kind == "container" else []),
                              "--filter", "label=" + LABEL + "=" + owner,
                              "--format", "{{.Name}}" if kind in ("network", "volume") else "{{.Names}}"])
                if verify.returncode != 0 or name in verify.stdout.splitlines():
                    errors.append(kind + "-still-present")
                if kind == "volume":
                    inventory = cmd(["docker", "volume", "ls", "--format", "{{.Name}}"])
                    if inventory.returncode != 0:
                        errors.append("volume-inventory")
                    elif name in inventory.stdout.splitlines():
                        errors.append("volume-still-present")
        if anonymous_volumes:
            inventory = cmd(["docker", "volume", "ls", "--format", "{{.Name}}"])
            if inventory.returncode != 0:
                errors.append("anonymous-volume-inventory")
            elif anonymous_volumes.intersection(inventory.stdout.splitlines()):
                errors.append("anonymous-volume-still-present")
        images = cmd(["docker", "image", "ls", "--filter", "label=" + LABEL + "=" + owner,
                      "--format", "{{.ID}}"])
        assert images.returncode == 0
        for image in set(images.stdout.splitlines()):
            if image:
                if cmd(["docker", "image", "rm", "-f", image]).returncode != 0:
                    errors.append("image-remove")
        verify = cmd(["docker", "image", "ls", "--filter", "label=" + LABEL + "=" + owner,
                      "--format", "{{.ID}}"])
        if verify.returncode != 0 or verify.stdout.strip():
            errors.append("image-still-present")
    except (AssertionError, OSError, ValueError, KeyError, subprocess.SubprocessError):
        errors.append("cleanup-infrastructure")
    private = Path(state["private"])
    expected_parent = Path(os.environ["RUNNER_TEMP"]).resolve()
    if private.parent.resolve() != expected_parent or private.name != "pf-transfer-image-" + owner:
        errors.append("private-path")
    elif private.exists():
        try:
            shutil.rmtree(private)
        except OSError:
            errors.append("private-remove")
    if private.exists():
        errors.append("private-still-present")
    result = dict(ok=not errors, errors=sorted(set(errors)), owner=owner)
    save(out / "cleanup.json", result)
    emit("cleanup", **result)
    return not errors

def gate(source, out):
    deadline = time.monotonic() + 60 * 60
    state = None
    stage = "preflight"
    result = dict(product=PRODUCT, tree=TREE, pass_gate=False, stage=stage)
    out.mkdir(parents=True, exist_ok=True)
    def run(args, *, timeout=30, cwd=None, action=None):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("budget")
        if action is not None:
            assert action in ("app-create-start", "app-http-probe", "app-restart")
            result["action"] = action
            emit("command", action=action, started=True)
        # Saat build belum ada berkas kredensial QA; context hanya source publik.
        # Pertahankan log build resmi agar kegagalan compiler tidak kehilangan bukti.
        if args[:2] == ["docker", "build"]:
            p = subprocess.run(args, cwd=cwd, text=True, timeout=min(timeout, remaining))
        else:
            p = subprocess.run(args, cwd=cwd, text=True, capture_output=True,
                               timeout=min(timeout, remaining))
        if p.returncode:
            result["command_exit"] = p.returncode
            if action is not None:
                result["command_error_category"] = command_error_category(p.stderr or "")
            raise RuntimeError("command-failed")
        return (p.stdout or "").strip()
    def request(container, path):
        assert path in ("/health", "/api/transfer-bertahap")
        value = json.loads(run(["docker", "exec", container, "python", "-c", HTTP_PROBE, path],
                               timeout=7, action="app-http-probe"))
        assert set(value) == {"status", "schema_ok"}
        assert value["status"] is None or type(value["status"]) is int
        assert type(value["schema_ok"]) is bool
        return value
    def health(container):
        stop = min(deadline, time.monotonic() + 180)
        while time.monotonic() < stop:
            value = request(container, "/health")
            if value["status"] == 200 and value["schema_ok"]:
                return dict(status=200, schema_ok=True)
            time.sleep(2)
        raise TimeoutError("health")
    try:
        assert platform.system() == "Linux" and platform.machine() == "x86_64"
        assert os.environ.get("RUNNER_ARCH") == "X64"
        assert os.environ.get("GITHUB_REPOSITORY") == "hadimulyautama/penggilingan-beras"
        assert os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
        assert os.environ.get("GITHUB_REF") == REF
        assert shutil.disk_usage(source).free >= 24 * 1024**3
        assert not (source / ".env").exists()
        assert run(["git", "rev-parse", "HEAD"], cwd=source) == PRODUCT
        assert run(["git", "rev-parse", "HEAD^{tree}"], cwd=source) == TREE
        assert not run(["git", "status", "--porcelain"], cwd=source)
        assert run(["git", "diff", "--name-only", BASE, PRODUCT], cwd=source) == FILE
        assert hashlib.sha256((source / FILE).read_bytes()).hexdigest() == FILE_SHA
        assert hashlib.sha256((source / "Dockerfile").read_bytes()).hexdigest() == DOCKER_SHA
        assert run(["docker", "info", "--format", "{{.OSType}}/{{.Architecture}}"]) in (
            "linux/x86_64", "linux/amd64")
        owner = uuid.uuid4().hex
        names = ["pf-transfer-" + owner + suffix for suffix in ("-app", "-pg", "-inspect")]
        private = Path(os.environ["RUNNER_TEMP"]) / ("pf-transfer-image-" + owner)
        state = dict(owner=owner, containers=names, network="pf-transfer-" + owner,
                     volume="pf-transfer-" + owner + "-pgdata", image="pf-transfer:" + owner, private=str(private))
        save(out / "state.json", state)
        private.mkdir(mode=0o700)
        emit(stage, product=PRODUCT, tree=TREE, architecture="linux/amd64")
        stage = "build"
        emit(stage, started=True)
        run(["docker", "build", "--platform", "linux/amd64", "--progress", "plain",
             "--label", LABEL + "=" + owner,
             "--build-arg", "RAILWAY_GIT_COMMIT_SHA=" + PRODUCT,
             "-t", state["image"], str(source)], timeout=50 * 60)
        metadata = json.loads(run(["docker", "image", "inspect", state["image"]]))[0]
        assert metadata["Os"] == "linux" and metadata["Architecture"] == "amd64"
        assert metadata["Config"]["Entrypoint"] == ["/entrypoint.sh"]
        assert metadata["Config"]["Cmd"] == ["python", "-m", "app.server"]
        check = (
            "import hashlib,json,os,sys;from pathlib import Path;"
            "assert sys.version_info[:3]==(3,11,18);"
            "assert Path('/app/KOMIT').read_text()==" + repr(PRODUCT) + ";"
            "p=Path('/app/" + FILE + "');"
            "assert hashlib.sha256(p.read_bytes()).hexdigest()==" + repr(FILE_SHA) + ";"
            "compile(p.read_text(),str(p),'exec');"
            "names=" + repr(BINS) + ";"
            "assert all(os.access('/app/bin/'+n,os.X_OK) for n in names);"
            "print(json.dumps({'python':sys.version.split()[0],"
            "'binary_sha256':{n:hashlib.sha256(Path('/app/bin/'+n).read_bytes()).hexdigest() for n in names}}))"
        )
        identity = json.loads(run(["docker", "run", "--rm", "--network", "none",
            "--name", names[2], "--label", LABEL + "=" + owner,
            "--entrypoint", "python", state["image"], "-c", check]))
        result.update(image_id=metadata["Id"], image_identity=identity, image_source_sha256=FILE_SHA)
        emit("image-identity", ok=True, image_id=metadata["Id"])
        stage = "postgres"
        run(["docker", "pull", "--platform", "linux/amd64", PG], timeout=300)
        run(["docker", "network", "create", "--internal", "--label", LABEL + "=" + owner, state["network"]])
        password = secrets.token_urlsafe(32)
        pgfile = private / "postgres.env"
        pgfile.write_text("POSTGRES_USER=fixture\nPOSTGRES_DB=uji_transfer_image\nPOSTGRES_PASSWORD=" + password + "\n")
        pgfile.chmod(0o600)
        appfile = private / "app.env"
        appfile.write_text(
            "DATABASE_URL=postgresql+asyncpg://fixture:" + password + "@pg:5432/uji_transfer_image\n"
            "PORT=9000\nWEB_CONCURRENCY=1\nAPP_TIMEZONE=Asia/Jakarta\n"
            "SECRET_KEY=" + secrets.token_urlsafe(48) + "\n"
            "ADMIN_NAME=Admin QA Image\nADMIN_SANDI_AWAL=" + secrets.token_urlsafe(24) + "\n"
            "PADIFLOW_TICKET_THRESHOLDS=1\nPADIFLOW_RETUR_SUPPLIER_LOCAL=1\n")
        appfile.chmod(0o600)
        assert not run(["docker", "volume", "ls", "--filter", "name=" + state["volume"],
                        "--format", "{{.Name}}"])
        run(["docker", "volume", "create", "--label", LABEL + "=" + owner, state["volume"]])
        run(["docker", "run", "-d", "--name", names[1], "--network", state["network"],
             "--network-alias", "pg", "--label", LABEL + "=" + owner,
             "--memory", "1g", "--cpus", "1",
             "--mount", "type=volume,source=" + state["volume"] + ",target=/var/lib/postgresql",
             "--env-file", str(pgfile), PG])
        pg_meta = json.loads(run(["docker", "container", "inspect", names[1]]))[0]
        mounts = pg_meta.get("Mounts", [])
        data_mounts = [m for m in mounts if m["Destination"] == "/var/lib/postgresql"]
        assert len(data_mounts) == 1 and data_mounts[0]["Type"] == "volume"
        assert data_mounts[0]["Name"] == state["volume"]
        assert all(m["Type"] != "volume" or m["Name"] == state["volume"] for m in mounts)
        result["pg_volume_owned"] = True
        ready = False
        for _ in range(30):
            try:
                run(["docker", "exec", names[1], "pg_isready", "-U", "fixture", "-d", "uji_transfer_image"], timeout=5)
                ready = True
                break
            except RuntimeError:
                time.sleep(2)
        assert ready
        pgversion = run(["docker", "exec", names[1], "psql", "-U", "fixture", "-d",
                         "uji_transfer_image", "-Atc", "SHOW server_version_num"])
        assert pgversion == "180006"
        emit(stage, ready=True, version=pgversion)
        stage = "startup"
        emit(stage, started=True)
        run(["docker", "run", "-d", "--name", names[0], "--network", state["network"],
             "--label", LABEL + "=" + owner, "--memory", "2g", "--cpus", "2",
             "--env-file", str(appfile), state["image"]], action="app-create-start")
        result["health"] = health(names[0])
        status = request(names[0], "/api/transfer-bertahap")["status"]
        assert status == 401
        result["anonymous_api"] = status
        emit(stage, health=200, anonymous_api=401, original_entrypoint=True, original_cmd=True)
        stage = "restart"
        run(["docker", "restart", "--time", "10", names[0]], timeout=45, action="app-restart")
        result["restart_probe_inside_container"] = True
        result["restart_health"] = health(names[0])
        status = request(names[0], "/api/transfer-bertahap")["status"]
        assert status == 401
        for container in names[:2]:
            details = json.loads(run(["docker", "container", "inspect", container]))[0]
            assert details["State"]["Running"] and not details["State"]["OOMKilled"]
        result["pass_gate"] = True
        result["stage"] = "complete"
        emit(stage, health=200, anonymous_api=401, oom=False)
    except (AssertionError, RuntimeError, TimeoutError, OSError, ValueError, subprocess.SubprocessError) as exc:
        result.update(stage=stage, error_category=type(exc).__name__)
        if state is not None:
            try:
                info = subprocess.run(["docker", "container", "inspect", state["containers"][0]],
                                      text=True, capture_output=True, timeout=10)
                if info.returncode == 0:
                    value = json.loads(info.stdout)[0]["State"]
                    result["runtime_state"] = {key: value[key] for key in ("Status", "ExitCode", "OOMKilled")}
            except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                result["runtime_state_unavailable"] = True
        emit("failure", stage_failed=stage, error_category=type(exc).__name__,
             command_exit=result.get("command_exit"), action=result.get("action"),
             command_error_category=result.get("command_error_category"),
             runtime_state=result.get("runtime_state"))
    finally:
        save(out / "result.json", result)
        clean = cleanup(out) if state is not None else True
        result["cleanup_ok"] = clean
        result["pass_gate"] = bool(result["pass_gate"] and clean)
        save(out / "result.json", result)
    return 0 if result["pass_gate"] else 1

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cleanup", action="store_true")
    args = parser.parse_args()
    if args.cleanup:
        raise SystemExit(0 if cleanup(args.out.resolve()) else 1)
    if args.source is None:
        parser.error("--source required")
    raise SystemExit(gate(args.source.resolve(), args.out.resolve()))
