"""Create both release downloads from a verified build; never publish them.

python scripts/package_release.py --iscc <ISCC.exe> --output <new-directory>
Use --label <name> to clearly mark a development preview without changing its version.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.core.self_update import MANIFEST, digest, validate_archive
from app.version import APP_VERSION


def package(source: Path, output: Path, compiler: Path, label: str = "", registration_id: str = "") -> dict:
    source, output, compiler = source.resolve(), output.resolve(), compiler.resolve()
    if not compiler.is_file():
        raise FileNotFoundError("Inno Setup compiler missing; specify --iscc or install Inno Setup")
    if not (source / MANIFEST).is_file():
        raise ValueError("Build the application with build.py before packaging")
    manifest = json.loads((source / MANIFEST).read_text(encoding="utf-8"))
    if manifest.get("version") != APP_VERSION:
        raise ValueError("Built version differs from app/version.py")
    output.mkdir(parents=True, exist_ok=True)
    base = f"ArcQuill-v{APP_VERSION}" + (f"-{label}" if label else "")
    archive = output / f"{base}-win64.zip"
    setup = output / f"{base}-setup.exe"
    checksum = output / f"{base}-SHA256SUMS.txt"
    for path in (archive, setup, checksum):
        if path.exists():
            raise FileExistsError(f"Refusing to overwrite {path}")
    # Package only the exact manifest; ignore local selfcheck reports and uninstall files.
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as target:
        for name in sorted(set(manifest["files"]) | {MANIFEST}):
            target.write(source / name, name)
    validate_archive(archive, APP_VERSION)
    # Compile from the verified ZIP, so installer and portable files cannot diverge.
    with tempfile.TemporaryDirectory(prefix="installer-input-", dir=output) as stage:
        with zipfile.ZipFile(archive) as verified:
            verified.extractall(stage)
        command = [str(compiler), f"/DAppVersion={APP_VERSION}", f"/DSourceDir={stage}",
                   f"/DPackageDir={output}", f"/DPackageName={base}-setup"]
        if registration_id:
            command.append(f"/DRegistrationId={registration_id}")
            command.append("/DShortcutGroup=ArcQuill Packaging Test")
        command.append(str(ROOT / "installer/ArcQuill.iss"))
        subprocess.run(command, check=True)
    if not setup.is_file():
        raise FileNotFoundError("Compiler did not produce the requested installer")
    entries = {path.name: {"bytes": path.stat().st_size, "sha256": digest(path)}
               for path in (archive, setup)}
    checksum.write_text("".join(f"{info['sha256']}  {name}\n" for name, info in entries.items()),
                        encoding="utf-8", newline="\n")
    return dict(version=APP_VERSION, label=label, artifacts=entries, checksum=checksum.name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "dist/ArcQuill")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--iscc", type=Path, default=shutil.which("ISCC.exe"))
    parser.add_argument("--label", default="")
    parser.add_argument("--registration-id", default="", help="Separate install registration for test builds")
    args = parser.parse_args()
    if not args.iscc:
        parser.error("Supply --iscc <Inno Setup ISCC.exe>")
    if args.label and not all(c.isascii() and (c.isalnum() or c in '.-_') for c in args.label):
        parser.error("Label must use ASCII letters, digits, dot, dash or underscore")
    print(json.dumps(package(args.source, args.output, args.iscc, args.label, args.registration_id),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
