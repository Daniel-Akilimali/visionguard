# Starts the monitoring agent and opens its console window.
& "$(Split-Path $PSScriptRoot)\agent\.venv\Scripts\python.exe" -m visionguard_agent @args
