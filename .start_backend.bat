@echo off
cd /d "c:\Projects\SiloVault"
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
