# Builds dist/my-folio: pyinstaller windows/my-folio.spec
import sys
from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

root = Path(SPECPATH).parent
sys.path.insert(0, str(root))
from my_folio.version import VERSION

four = (*map(int, VERSION.split(".")), 0)
about = {
    "FileDescription": "my-folio",
    "ProductName": "my-folio",
    "FileVersion": VERSION,
    "ProductVersion": VERSION,
    "OriginalFilename": "my-folio.exe",
}

a = Analysis(
    [str(root / "windows" / "my-folio.py")],
    pathex=[str(root)],
    datas=[
        (str(root / "my_folio" / folder), f"my_folio/{folder}")
        for folder in ("templates", "static", "migrations")
    ],
    hiddenimports=["logging.config", "sqlalchemy.dialects.sqlite"],
    excludes=["tkinter", "pytest", "IPython"],
)
exe = EXE(
    PYZ(a.pure),
    a.scripts,
    exclude_binaries=True,
    name="my-folio",
    console=False,
    upx=False,
    icon=str(root / "windows" / "my-folio.ico"),
    version=VSVersionInfo(
        ffi=FixedFileInfo(filevers=four, prodvers=four),
        kids=[
            StringFileInfo([StringTable("080904B0", [StringStruct(*x) for x in about.items()])]),
            VarFileInfo([VarStruct("Translation", [0x0809, 1200])]),
        ],
    ),
)
COLLECT(exe, a.binaries, a.datas, name="my-folio", upx=False)
