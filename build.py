#!/usr/bin/env python3
import subprocess, sys
cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed",
       "--name", "puppy-code", "--collect-all", "codecore", "puppy_code.py"]
print("Running:", " ".join(cmd)); raise SystemExit(subprocess.call(cmd))
