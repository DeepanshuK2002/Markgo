# Build the standalone Windows executable
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

python -m pip install --quiet -r requirements.txt pyinstaller
python -m PyInstaller --noconfirm pdf_cleaner.spec

Write-Host ""
Write-Host "Built: dist\PDFCleaner\PDFCleaner.exe"
