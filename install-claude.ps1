# Claude Code — cold install (Windows)
# Run in PowerShell as Administrator:
# Set-ExecutionPolicy Bypass -Scope Process -Force; irm https://raw.githubusercontent.com/avantifellows/avanti-crm/main/install-claude.ps1 | iex

$ErrorActionPreference = "Stop"

Write-Host ""
Write-Host "============================================"
Write-Host "  Claude Code — cold install (Windows)"
Write-Host "============================================"
Write-Host ""

# 1. Git
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host "-> Installing Git..."
    winget install --id Git.Git -e --source winget --accept-package-agreements --accept-source-agreements
    # Refresh PATH
    $env:PATH = [System.Environment]::GetEnvironmentVariable("PATH", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("PATH", "User")
    Write-Host "OK Git installed"
} else {
    Write-Host "OK Git already installed"
}

# 2. Node.js
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    Write-Host "-> Installing Node.js..."
    winget install --id OpenJS.NodeJS.LTS -e --source winget --accept-package-agreements --accept-source-agreements
    # Refresh PATH
    $env:PATH = [System.Environment]::GetEnvironmentVariable("PATH", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("PATH", "User")
    Write-Host "OK Node.js installed"
} else {
    Write-Host "OK Node.js already installed ($((node --version)))"
}

# 3. Claude Code
if (-not (Get-Command claude -ErrorAction SilentlyContinue)) {
    Write-Host "-> Installing Claude Code..."
    npm install -g @anthropic-ai/claude-code
    Write-Host "OK Claude Code installed"
} else {
    Write-Host "OK Claude Code already installed"
}

Write-Host ""
Write-Host "============================================"
Write-Host "  All done!"
Write-Host ""
Write-Host "  IMPORTANT: Close and reopen PowerShell"
Write-Host "  so PATH changes take effect, then run:"
Write-Host ""
Write-Host "      claude"
Write-Host ""
Write-Host "  Follow the login prompt to connect"
Write-Host "  your Anthropic / Claude account."
Write-Host "============================================"
Write-Host ""
