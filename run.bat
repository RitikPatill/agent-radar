@echo off
REM Run the orchestrator loop. Used by Task Scheduler and for manual launches.
cd /d "%~dp0"
python orchestrator.py run
