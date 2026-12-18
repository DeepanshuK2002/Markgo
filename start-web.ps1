# Start the Markgo web API together with a Cloudflare tunnel.
#
#   .\start-web.ps1                          # free quick tunnel (random URL)
#   .\start-web.ps1 -TunnelName markgo        # named tunnel (fixed URL, needs login)
#
# A named tunnel needs, once:
#   cloudflared tunnel login
#   cloudflared tunnel create markgo
#   cloudflared tunnel route dns markgo api.yourdomain.com
# and a config.yml with an ingress rule pointing api.yourdomain.com at
# http://localhost:8000.
param(
    [int]$Port = 8000,
    [string]$TunnelName = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$python = (Get-Command python).Source
$cloudflared = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
if (-not $cloudflared) {
    $cloudflared = 'C:\Program Files (x86)\cloudflared\cloudflared.exe'
}
if (-not (Test-Path $cloudflared)) {
    throw "cloudflared not found. Install it with: winget install Cloudflare.cloudflared"
}

$api = Start-Process -FilePath $python `
    -ArgumentList @('-m', 'uvicorn', 'web.server:app', '--port', "$Port", '--host', '127.0.0.1') `
    -WorkingDirectory $root -PassThru -WindowStyle Hidden
Write-Host "Markgo API running at http://127.0.0.1:$Port (pid $($api.Id))"
Start-Sleep -Seconds 2

try {
    if ($TunnelName) {
        Write-Host "Starting named tunnel '$TunnelName'... (Ctrl+C stops both)"
        & $cloudflared tunnel run $TunnelName
    } else {
        Write-Host "Starting a quick tunnel... (Ctrl+C stops both)"
        & $cloudflared tunnel --url "http://localhost:$Port"
    }
}
finally {
    Stop-Process -Id $api.Id -Force -ErrorAction SilentlyContinue
    Write-Host "Markgo API stopped."
}
