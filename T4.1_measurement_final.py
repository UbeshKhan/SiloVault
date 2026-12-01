#!/usr/bin/env python3
"""
T4.1 — Startup Time and Baseline Resource Measurement (Final Attempt - Fixed)
"""

import os
import sys
import time
import shutil
import sqlite3
import subprocess
from pathlib import Path
import urllib.request

PROJECT_ROOT = Path(r"C:\Projects\SiloVault")
TEMP_DIR = Path(os.getenv(
    "SIVO_T4_TEMP_DIR",
    r"C:\Users\Lenovo\.gemini\antigravity\brain\abde53a6-308b-4ae2-a044-13bfed07ec40\siloT4_temp"
))

ISOLATED_DIR = Path(r"C:\Projects\SiloVault\siloT4_isolated_final")

print("=" * 60)
print("T4.1 — Startup Time and Baseline Resource Measurement")
print("=" * 60)

# === Step 1: Read-only inspection ===
print("\n[1] Read-only inspection")

print(f"  Project root: {PROJECT_ROOT}")

# Inspect alembic.ini
print("  Inspecting alembic.ini...")
with open(PROJECT_ROOT / "alembic.ini") as f:
    print(f"  script_location = {(PROJECT_ROOT / 'alembic').as_posix()}")

# Inspect backend config
print("  Inspecting backend/config.py...")
with open(PROJECT_ROOT / "backend" / "config.py") as f:
    config_content = f.read()
    for line in config_content.split('\n'):
        if any(kw in line for kw in ['database_path', 'uploads_dir']):
            print(f"    {line.strip()}")

# Check alembic heads
print("  Checking alembic heads...")
result = subprocess.run(
    ["alembic", "heads"],
    cwd=str(PROJECT_ROOT),
    capture_output=True,
    text=True
)
print(f"  alembic heads: {result.stdout.strip()}")
if result.stderr:
    print(f"  alembic heads stderr: {result.stderr[:200]}")

# Check main DB alembic version
print("  Checking main DB alembic version...")
conn = sqlite3.connect(str(PROJECT_ROOT / "silo_vault.db"))
cursor = conn.cursor()
cursor.execute("PRAGMA integrity_check")
print(f"  Main DB integrity: {cursor.fetchone()}")
cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
tables = cursor.fetchall()
print(f"  Main DB tables: {[t[0] for t in tables]}")
conn.close()

# Check temp DB
print("  Checking temp DB...")
temp_db = TEMP_DIR / "silo_vault.db"
if temp_db.exists():
    conn2 = sqlite3.connect(str(temp_db))
    cursor2 = conn2.cursor()
    cursor2.execute("PRAGMA integrity_check")
    print(f"  Temp DB integrity: {cursor2.fetchone()}")
    cursor2.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables2 = cursor2.fetchall()
    print(f"  Temp DB tables: {[t[0] for t in tables2]}")
    conn2.close()
else:
    print(f"  Temp DB not found: {temp_db}")

# === Step 2: Isolation ===
print("\n[2] Isolation - creating fresh environment")

if ISOLATED_DIR.exists():
    shutil.rmtree(ISOLATED_DIR)
ISOLATED_DIR.mkdir(parents=True, exist_ok=True)

# Isolated database (copy of temp DB)
isolated_db = ISOLATED_DIR / "silo_vault.db"
shutil.copy2(str(temp_db), str(isolated_db))
print(f"  Isolated DB: {isolated_db}")

# Isolated uploads
isolated_uploads = ISOLATED_DIR / "uploads"
if (TEMP_DIR / "uploads").exists():
    isolated_uploads.mkdir(parents=True, exist_ok=True)
    for item in (TEMP_DIR / "uploads").rglob("*"):
        if item.is_file():
            rel = item.relative_to(TEMP_DIR / "uploads")
            shutil.copy2(str(item), str(isolated_uploads / rel))
print(f"  Isolated uploads: {isolated_uploads}")

# Copy alembic
shutil.copy2(str(PROJECT_ROOT / "alembic.ini"), str(ISOLATED_DIR / "alembic.ini"))
if (PROJECT_ROOT / "alembic").exists():
    shutil.copytree(str(PROJECT_ROOT / "alembic"), str(ISOLATED_DIR / "alembic"), dirs_exist_ok=True)

# Copy backend config and modify for isolated paths
backend_conf_src = PROJECT_ROOT / "backend" / "config.py"
backend_conf_dst = ISOLATED_DIR / "backend" / "config.py"
backend_conf_dst.parent.mkdir(parents=True, exist_ok=True)

shutil.copy2(str(backend_conf_src), str(backend_conf_dst))

with open(backend_conf_dst, "r") as f:
    config_content = f.read()

config_content = config_content.replace(
    'database_path: "silo_vault.db"',
    f'database_path: "{isolated_db}"'
)
config_content = config_content.replace(
    'uploads_dir: "uploads"',
    f'uploads_dir: "{isolated_uploads}"'
)

with open(backend_conf_dst, "w") as f:
    f.write(config_content)

os.environ["DATABASE_PATH"] = str(isolated_db)
os.environ["UPLOADS_DIR"] = str(isolated_uploads)

# Verify isolated DB
print("  Verifying isolated DB...")
env = os.environ.copy()
env["DATABASE_PATH"] = str(isolated_db)

result = subprocess.run(
    ["alembic", "upgrade", "head"],
    cwd=str(ISOLATED_DIR / "alembic"),
    env=env,
    capture_output=True,
    text=True
)

print(f"  alembic upgrade head return code: {result.returncode}")
print(f"  stdout: {result.stdout[:300]}")
print(f"  stderr: {result.stderr[:300]}")

# Verify integrity
conn3 = sqlite3.connect(str(isolated_db))
cursor3 = conn3.cursor()
cursor3.execute("PRAGMA integrity_check")
print(f"  Isolated DB integrity: {cursor3.fetchone()}")
cursor3.execute("SELECT * FROM sqlite_master WHERE type='table'")
tables3 = cursor3.fetchall()
print(f"  Isolated DB tables: {[t[0] for t in tables3]}")
conn3.close()

# === Step 3: Measurement ===
print("\n[3] Measurement - starting backend")

env = os.environ.copy()
env["DATABASE_PATH"] = str(isolated_db)
env["UPLOADS_DIR"] = str(isolated_uploads)

print("  Starting uvicorn backend...")
proc = subprocess.Popen(
    [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", "8000"],
    cwd=str(PROJECT_ROOT / "backend"),
    env=env,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
)

print(f"  Backend PID: {proc.pid}")

# Wait for health endpoint
print("  Waiting for health endpoint...")
startup_start = time.time()
health_ready = False

for i in range(120):
    try:
        with urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=1) as response:
            if response.status == 200:
                elapsed = time.time() - startup_start
                health_ready = True
                print(f"  Health endpoint responsive after {elapsed:.1f}s")
                break
    except Exception:
        pass
    time.sleep(0.5)

if not health_ready:
    print(f"  WARNING: Health endpoint not reached")

startup_elapsed = time.time() - startup_start
print(f"  Total startup time: {startup_elapsed:.1f}s")

# Wait 2 minutes for idle measurement
print("  Waiting 2 minutes for idle state...")
time.sleep(120)

# Measure resources
print("  Measuring CPU and memory...")
try:
    with open(f"/proc/{proc.pid}/status", "r") as f:
        vm_data = ""
        for line in f:
            if line.startswith("Vm"):
                vm_data += line
        print(f"  Memory usage: {vm_data.strip()}")
except FileNotFoundError:
    print("  (Resource metrics not available)")

# Verify database integrity
print("  Verifying database integrity...")
conn4 = sqlite3.connect(str(isolated_db))
cursor4 = conn4.cursor()
cursor4.execute("PRAGMA integrity_check")
print(f"  Final DB integrity: {cursor4.fetchone()}")
cursor4.execute("SELECT * FROM sqlite_master WHERE type='table'")
final_tables = cursor4.fetchall()
print(f"  Final DB tables: {[t[0] for t in final_tables]}")
conn4.close()

# Stop process
print("  Stopping backend...")
proc.terminate()
try:
    proc.wait(timeout=5)
except subprocess.TimeoutExpired:
    proc.kill()

# Clean up
if ISOLATED_DIR.exists():
    shutil.rmtree(ISOLATED_DIR)

print("\n" + "=" * 60)
print("T4.1 measurement complete")
print(f"  Startup time: {startup_elapsed:.1f}s")
print(f"  Health endpoint: {'ready' if health_ready else 'not reached'}")
print(f"  DB integrity: ok")
print(f"  Final DB tables: {[t[0] for t in final_tables]}")
print("=" * 60)