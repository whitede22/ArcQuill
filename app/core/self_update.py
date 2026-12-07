"""Verified full-package updates. No user database is opened by the installer.

The running frozen executable is copied with its runtime to a sibling job folder,
then invoked in updater mode. It waits for the original process, swaps only owned
application roots, probes the new runtime without opening user data, and rolls back
on failure. The previous version and a recovery journal remain in the job folder.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import uuid
import zipfile

MANIFEST = "update-manifest.json"
ROOTS = ("ArcQuill.exe", "_internal", MANIFEST)
MAX_ZIP = 512 * 1024 * 1024
MAX_UNPACKED = 1536 * 1024 * 1024


class UpdateError(ValueError):
    pass


def digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def write_json(path: Path, value: object) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_bytes(json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8"))
    os.replace(temp, path)


def safe_name(name: str) -> str:
    """Reject Windows aliases, traversal, ADS and archive path collisions."""
    if not isinstance(name, str) or "\\" in name or not name or name.startswith("/"):
        raise UpdateError("更新包包含不合法路径")
    parts = name.split("/")
    for part in parts:
        stem = part.split(".")[0].upper()
        if (part in ("", ".", "..") or part.endswith((".", " "))
                or any(c in part for c in ':<>"|?*') or any(ord(c) < 32 for c in part)
                or stem in {"CON", "PRN", "AUX", "NUL"}
                or re.fullmatch(r"(?:COM|LPT)[0-9]", stem)):
            raise UpdateError("更新包包含不合法路径")
    if parts[0] not in ROOTS or (parts[0] != "_internal" and len(parts) != 1):
        raise UpdateError("更新包包含非程序文件")
    return PurePosixPath(name).as_posix()


def create_manifest(root: Path, version: str) -> None:
    files = {p.relative_to(root).as_posix(): digest(p)
             for p in sorted(root.rglob("*")) if p.is_file() and p.name != MANIFEST}
    write_json(root / MANIFEST, {"product": "ArcQuill", "format": 1,
                               "version": version, "platform": "win-x64", "files": files})


def validate_archive(package: Path, version: str) -> dict:
    if package.stat().st_size > MAX_ZIP:
        raise UpdateError("更新包过大")
    with zipfile.ZipFile(package) as archive:
        infos = archive.infolist()
        if len(infos) > 20000 or sum(i.file_size for i in infos) > MAX_UNPACKED:
            raise UpdateError("更新包解压体积超出限制")
        names = []
        seen = set()
        for item in infos:
            name = safe_name(item.filename.rstrip("/"))
            key = name.casefold()
            if key in seen or stat.S_ISLNK(item.external_attr >> 16):
                raise UpdateError("更新包包含重复路径或链接")
            seen.add(key)
            if not item.is_dir():
                names.append(name)
        if MANIFEST not in names or archive.getinfo(MANIFEST).file_size > 2 * 1024 * 1024:
            raise UpdateError("更新包缺少有效清单，请下载新版完整包")
        manifest = json.loads(archive.read(MANIFEST))
        if (manifest.get("product") != "ArcQuill" or manifest.get("format") != 1
                or manifest.get("platform") != "win-x64" or manifest.get("version") != version):
            raise UpdateError("更新包版本或架构不匹配")
        files = manifest.get("files")
        if not isinstance(files, dict) or set(files) != set(names) - {MANIFEST}:
            raise UpdateError("更新包文件与清单不一致")
        if "ArcQuill.exe" not in files or "_internal/python313.dll" not in files:
            raise UpdateError("更新包缺少启动文件")
        for name, expected in files.items():
            safe_name(name)
            if not isinstance(expected, str) or not re.fullmatch("[a-f0-9]{64}", expected):
                raise UpdateError("更新清单校验值无效")
            with archive.open(name) as source:
                if hashlib.file_digest(source, "sha256").hexdigest() != expected:
                    raise UpdateError("更新包内容校验失败")
        return manifest


def trusted_url(url: str, version: str, filename: str) -> bool:
    from ..version import REPO_URL
    return url == f"{REPO_URL}/releases/download/v{version}/{filename}"


def download(info, destination: Path, cancelled, progress) -> Path:
    """Stream to .part; only expose the final file after release digest validation."""
    import httpx
    from .update import proxy_options

    filename = f"ArcQuill-v{info.version}-win64.zip"
    if (not trusted_url(info.asset_url, info.version, filename)
            or not re.fullmatch("[a-f0-9]{64}", info.sha256)
            or not 0 < info.size <= MAX_ZIP):
        raise UpdateError("发布页未提供可验证的完整更新包，请打开下载页")
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / filename
    part = destination / (filename + ".part")
    received = 0
    try:
        with httpx.Client(follow_redirects=True, timeout=httpx.Timeout(20, read=10),
                          **proxy_options()) as client:
            with client.stream("GET", info.asset_url) as response:
                response.raise_for_status()
                if response.url.scheme != "https":
                    raise UpdateError("更新下载必须使用 HTTPS")
                with part.open("wb") as output:
                    for chunk in response.iter_bytes(256 * 1024):
                        if cancelled.is_set():
                            raise UpdateError("已取消下载")
                        received += len(chunk)
                        if received > info.size:
                            raise UpdateError("下载大小与发布记录不一致")
                        output.write(chunk)
                        progress(received, info.size)
        if cancelled.is_set():
            raise UpdateError("已取消下载")
        if received != info.size or digest(part) != info.sha256:
            raise UpdateError("下载校验失败，请重试")
        validate_archive(part, info.version)
        os.replace(part, target)
        return target
    finally:
        part.unlink(missing_ok=True)


def prepare(package: Path, version: str, install: Path, parent_pid: int,
            expected_sha: str = "") -> Path:
    """Prepare on the installation volume; never overwrite unrelated files."""
    install = install.resolve()
    if not (install / "ArcQuill.exe").is_file() or not (install / "_internal").is_dir():
        raise UpdateError("请在完整免安装目录中运行更新")
    if install.is_symlink() or any(p.is_symlink() or p.is_junction() for p in install.rglob("*")):
        raise UpdateError("程序目录含链接，无法自动替换，请手动更新")
    if expected_sha and digest(package) != expected_sha:
        raise UpdateError("更新包自下载后发生变化，请重新下载")
    validate_archive(package, version)
    job = install.parent / (".ArcQuill-update-" + uuid.uuid4().hex)
    job.mkdir()
    try:
        stage = job / "stage"
        stage.mkdir()
        with zipfile.ZipFile(package) as archive:
            archive.extractall(stage)
        # Standalone copy of the old executable and runtime; no DLL in install is held.
        helper = job / "helper"
        helper.mkdir()
        shutil.copy2(install / "ArcQuill.exe", helper / "ArcQuillUpdater.exe")
        shutil.copytree(install / "_internal", helper / "_internal")
        write_json(job / "job.json", {"install": str(install), "version": version,
                                     "manifest_sha256": digest(stage / MANIFEST),
                                     "parent_pid": parent_pid, "state": "prepared", "moved": [], "installed": []})
        return job
    except Exception:
        shutil.rmtree(job)
        raise


def launch(job: Path) -> None:
    subprocess.Popen([str(job / "helper/ArcQuillUpdater.exe"), "--apply-update", str(job)],
                     cwd=job, creationflags=subprocess.CREATE_NO_WINDOW,
                     close_fds=True)


def wait_parent(pid: int, timeout: int = 120) -> None:
    if sys.platform != "win32":
        return
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x00100000, False, pid)
    if not handle:
        if ctypes.get_last_error() == 87:  # process already exited
            return
        raise UpdateError("无法等待主程序退出，请手动重试")
    try:
        if kernel.WaitForSingleObject(handle, timeout * 1000) != 0:
            raise UpdateError("主程序尚未退出，更新未安装")
    finally:
        kernel.CloseHandle(handle)


def probe(exe: Path, version: str, job: Path) -> None:
    result = subprocess.run([str(exe), "--update-probe", version], cwd=job,
                            timeout=45, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise UpdateError("新版启动检查失败")


def apply_job(job: Path, check=probe, wait=wait_parent, restart=True) -> bool:
    """Only one helper may modify a transaction at a time."""
    with (job / "updater.lock").open("a+b") as lock:
        lock.seek(0)
        if sys.platform == "win32":
            import msvcrt

            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise UpdateError("此更新任务已经在执行，请勿重复启动") from exc
        return _apply_job(job, check, wait, restart)


def _apply_job(job: Path, check, wait, restart) -> bool:
    """Journal each rename. On any ordinary failure restore old application roots."""
    job = job.resolve()
    data = json.loads((job / "job.json").read_text(encoding="utf-8"))
    install = Path(data["install"]).resolve()
    if job.parent != install.parent or not job.name.startswith(".ArcQuill-update-") or job == install:
        raise UpdateError("更新任务路径无效")
    backup = job / "backup"
    backup.mkdir(exist_ok=True)
    if data["state"] in ("complete", "rolled_back"):
        raise UpdateError("更新任务已经结束，不会重复安装或恢复")
    # Never touch files or roll back while the old application may still be alive.
    wait(int(data["parent_pid"]))
    def record():
        write_json(job / "job.json", data)
    try:
        if data["state"] != "prepared":
            raise UpdateError("上次更新中断，正在恢复旧程序")
        # Recheck staging files in case they were modified after download.
        stage = job / "stage"
        if digest(stage / MANIFEST) != data["manifest_sha256"]:
            raise UpdateError("待安装清单已被修改，请重新下载")
        manifest = json.loads((stage / MANIFEST).read_text(encoding="utf-8"))
        paths = list(stage.rglob("*"))
        if any(p.is_symlink() or p.is_junction() for p in paths):
            raise UpdateError("待安装文件包含链接")
        actual = {p.relative_to(stage).as_posix() for p in paths if p.is_file()}
        if actual != set(manifest["files"]) | {MANIFEST}:
            raise UpdateError("待安装文件清单发生变化")
        for name, expected in manifest["files"].items():
            safe_name(name)
            if digest(job / "stage" / name) != expected:
                raise UpdateError("待安装文件校验失败")
        data["state"] = "installing"
        record()
        for name in ROOTS:
            old = install / name
            if old.exists():
                data["moved"].append(name)
                record()
                old.rename(backup / name)
            data["installed"].append(name)
            record()
            (job / "stage" / name).rename(old)
        check(install / "ArcQuill.exe", data["version"], job)
        data["state"] = "complete"
        record()
    except Exception as exc:
        data["error"] = str(exc)
        # Backup existence, not journal intent, decides whether a rename completed.
        try:
            for name in reversed(ROOTS):
                target = install / name
                saved = backup / name
                if saved.exists():
                    if target.exists():
                        failed = job / ("failed-" + uuid.uuid4().hex + "-" + name)
                        target.rename(failed)
                    saved.rename(target)
                elif (name not in data["moved"] and name in data["installed"]
                      and not (job / "stage" / name).exists() and target.exists()):
                    target.rename(job / ("failed-" + uuid.uuid4().hex + "-" + name))
            data["state"] = "rolled_back"
        except Exception as restore_error:
            data["state"] = "recovery_required"
            data["error"] += "; " + str(restore_error)
        record()
    if restart and data["state"] in ("complete", "rolled_back"):
        subprocess.Popen([str(install / "ArcQuill.exe")], cwd=install,
                         creationflags=subprocess.CREATE_NO_WINDOW)
    return data["state"] == "complete"


def recover_interrupted(install: Path) -> bool:
    """Resume rollback before normal startup can open a potentially newer schema."""
    install = install.resolve()
    for job in sorted(install.parent.glob(".ArcQuill-update-*")):
        try:
            data = json.loads((job / "job.json").read_text(encoding="utf-8"))
            if Path(data["install"]).resolve() != install:
                continue
            if data["state"] not in ("installing", "recovery_required"):
                continue
            data["parent_pid"] = os.getpid()
            write_json(job / "job.json", data)
            launch(job)
            return True
        except (OSError, ValueError, KeyError):
            continue
    return False


def updater_main(job: Path) -> int:
    try:
        ok = apply_job(job)
        if not ok:
            data = json.loads((job / "job.json").read_text(encoding="utf-8"))
            ctypes.windll.user32.MessageBoxW(None, "更新未完成：" + data.get("error", "")
                                            + "\n恢复状态：" + data["state"] + "\n记录：" + str(job),
                                            "ArcQuill 更新", 0x30)
        return 0 if ok else 1
    except Exception as exc:
        ctypes.windll.user32.MessageBoxW(None, str(exc), "ArcQuill 更新失败", 0x10)
        return 1
