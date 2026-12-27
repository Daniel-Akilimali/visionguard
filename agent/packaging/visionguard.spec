# pyinstaller agent/packaging/visionguard.spec
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

root = Path(SPECPATH).parent
a = Analysis(
    [str(root / "packaging" / "launcher.py")],
    pathex=[str(root), str(root.parent / "shared")],
    binaries=collect_dynamic_libs("mediapipe"),
    datas=[(str(root / "visionguard_agent" / "models"), "visionguard_agent/models"),
           (str(root / "visionguard_agent" / "local" / "static"), "visionguard_agent/local/static"),
           *collect_data_files("mediapipe", excludes=["**/*.h", "**/*.proto"])],
    hiddenimports=[*collect_submodules("mediapipe.tasks.python.vision"), *collect_submodules("uvicorn"),
                   *collect_submodules("keyring.backends"), "comtypes.stream"],
    excludes=["tkinter", "pytest", "IPython", "PyQt5", "PySide6"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="VisionGuardAgent", console=False,
          icon=str(root / "packaging" / "icon.ico"))
coll = COLLECT(exe, a.binaries, a.datas, name="VisionGuardAgent")
