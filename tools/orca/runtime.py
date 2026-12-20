"""僅供隔離測試。從同一份官方發行檔取出對應平台的 orcad、CLI 與原生模組。"""

import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import zipfile

RELEASE = "https://github.com/stablyai/orca/releases/download/v1.4.315"
SOURCES = "https://raw.githubusercontent.com/stablyai/orca/v1.4.315"


NODE_ARCHIVES = {
    "darwin-arm64": "ff6e17d4874b76d272212b908cc020d6e815fba5a6c7eaaa06add725840307fd",
    "darwin-x64": "977614af0504c81045e7fd85596dbca0e5f951b96681516dadafedcca8c447f7",
    "linux-arm64": "261af2af250dfd7e9f25cf151d1b2713a0adf8f10a9ad116c4947f68627affe8",
    "linux-x64": "061ec3e3062115705b56b51fa9cc330ab50d34b6969387d4e4b1a50c6809acc2",
    "win-arm64": "b3cc74a295b39d4f273271e96f58c06dd2b35757ca12abec64c7d0598b434f14",
    "win-x64": "e612af99f626ab415ea225af6bce5c971feb448cb5cae250bb1c3fa50c5f7d9f",
}


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check(path, digest):
    if sha256(path) != digest:
        raise ValueError(f"雜湊不符，停止執行 {path.name}")


def download(url, path, digest):
    if not path.exists():
        subprocess.run(
            ["curl", "-fsSL", "--retry", "3", "-o", str(path), url], check=True
        )
    check(path, digest)


def extract(package, dest):
    # 發行檔的 orcad-template 同時包含各平台原生檔案。略過桌面程式和無關的套件。
    with package.open("rb") as f:
        if f.read(8) != b"!<arch>\n":
            raise ValueError("發行檔格式不符")
        while header := f.read(60):
            if header.startswith(b"data.tar.xz"):
                break
            size = int(header[48:58])
            f.seek(size + size % 2, 1)
        else:
            raise ValueError("缺少資料檔")
        with tarfile.open(fileobj=f, mode="r|xz") as archive:
            for item in archive:
                name = item.name.removeprefix("./").removeprefix("opt/Orca/resources/")
                if not item.isfile() or not name.startswith(
                    (
                        "orcad-template/",
                        "app.asar.unpacked/out/cli/",
                        "app.asar.unpacked/out/shared/",
                        "app.asar.unpacked/out/main/",
                        "app.asar.unpacked/out/package.json",
                        "app.asar.unpacked/out/mobile-web/",
                        "node_modules/",
                        "ripgrep/",
                    )
                ):
                    continue
                path = dest / name
                if not path.resolve().is_relative_to(dest.resolve()):
                    raise ValueError("檔案路徑異常")
                path.parent.mkdir(exist_ok=True, parents=True)
                with archive.extractfile(item) as src, path.open("wb") as out:
                    shutil.copyfileobj(src, out)


def test_node(root, dest, target, digest):
    """只使用符合 Orca 清單的執行檔。系統版本不同就暫存官方 Node，不變更系統安裝。"""
    installed = shutil.which("node")
    if installed and sha256(Path(installed)) == digest:
        shutil.copy(installed, dest)
    else:
        base = "node-v24.22.3-" + target
        name = base + (".zip" if sys.platform == "win32" else ".tar.gz")
        archive = root / name
        download(
            "https://nodejs.org/dist/v24.22.3/" + name, archive, NODE_ARCHIVES[target]
        )
        if sys.platform == "win32":
            with (
                zipfile.ZipFile(archive) as z,
                z.open(base + "/node.exe") as src,
                dest.open("wb") as out,
            ):
                shutil.copyfileobj(src, out)
        else:
            with (
                tarfile.open(archive, "r:gz") as tar,
                tar.extractfile(base + "/bin/node") as src,
                dest.open("wb") as out,
            ):
                shutil.copyfileobj(src, out)
    check(dest, digest)
    dest.chmod(0o755)
    os.environ["PATH"] = (
        str(dest.parent) + os.pathsep + os.environ.get("PATH", os.defpath)
    )


def prepare(root):
    arch = platform.machine().lower()
    arch = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(arch, arch)
    host = sys.platform + "-" + arch
    target = host.replace("win32-", "win-")
    if target not in NODE_ARCHIVES:
        raise ValueError("測試環境只支援 macOS、Windows、Linux 的 x64 或 arm64")
    print("準備隔離測試，核對 Orca 及 Node.js 檔案…", flush=True)
    package = root / "orca.deb"
    download(
        f"{RELEASE}/orca-ide_1.4.315_amd64.deb",
        package,
        "32274d2cb241986455f40035e042d986fb5c41808389eb304e6da96cd59483b8",
    )
    download(
        f"{SOURCES}/src/shared/remote-runtime/orcad-distribution/orcad-artifacts.ts",
        root / "artifacts.ts",
        "6c4f0d08da306846edeccf0749a977d2ebb5a66d9ad79ac0da032cbc948810ca",
    )
    resources = root / "resources"
    extract(package, resources)
    template = resources / "orcad-template"
    manifest = json.loads((template / "orcad-template.json").read_bytes())
    node_target = target
    target = host
    if target.startswith("linux-"):
        target += "-glibc"
    print("Orca 1.4.315", target, flush=True)
    backend = root / "backend"
    for name, digest in {
        **manifest["commonSha256"],
        **manifest["targets"][target]["files"],
    }.items():
        src = template / "targets" / target / name
        if not src.is_file():
            src = template / name
        if not src.is_file():
            src = resources / manifest["packagedCommonPaths"].get(name, name)
        check(src, digest)
        dest = backend / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        if name.startswith(("bin/", "ripgrep/")):
            dest.chmod(0o755)
    # Orca 在啟動時也會驗證 Node 身分與完整版本。依官方清單順序計算版本。
    node_hash = (backend / ".runtime-node").read_text().strip()
    node = (
        root
        / "runtimes"
        / ("node-" + node_hash)
        / ("node.exe" if sys.platform == "win32" else "bin/node")
    )
    node.parent.mkdir(parents=True, exist_ok=True)
    test_node(root, node, node_target, node_hash)
    subprocess.run(
        [
            node,
            "--input-type=module",
            "-e",
            """
        import {orcadMobileWebAssetFilenames,orcadArtifactFilenames,ORCAD_VERSION} from './artifacts.ts'
        import {readFileSync,writeFileSync} from 'node:fs'
        import {createHash} from 'node:crypto'
        const target=readFileSync('backend/.server-target','utf8').trim()
        const assets=orcadMobileWebAssetFilenames(readFileSync('backend/out/mobile-web/manifest.json','utf8'))
        const hash=createHash('sha256')
        for(const file of orcadArtifactFilenames(target,assets)) hash.update(readFileSync('backend/'+file))
        writeFileSync('backend/.version',ORCAD_VERSION+'+'+hash.digest('hex').slice(0,12))
    """,
        ],
        cwd=root,
        check=True,
    )
    return node, backend, resources / "app.asar.unpacked/out/cli/runtime/client.js"
