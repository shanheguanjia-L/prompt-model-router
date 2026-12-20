"""僅供 CI。從同一份官方發行檔取出對應平台的 orcad、CLI 與原生模組。"""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

RELEASE = "https://github.com/stablyai/orca/releases/download/v1.4.315"
SOURCES = "https://raw.githubusercontent.com/stablyai/orca/v1.4.315"


def check(path, digest):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != digest:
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


def prepare(root):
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
    target = subprocess.check_output(
        ["node", "-p", "process.platform+'-'+process.arch"], text=True
    ).strip()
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
    original = Path(shutil.which("node"))
    check(original, node_hash)
    node.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(original, node)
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
