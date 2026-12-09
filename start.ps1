param(
    [switch]$Docker,
    [switch]$RemoteApi
)

$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $RootDir "backend"
$FrontDir = Join-Path $RootDir "prototipo-front"
$EnvFile = Join-Path $RootDir ".env"

Write-Host "=== AcessiBus - Inicialização ===" -ForegroundColor Cyan

if (-not (Test-Path $EnvFile)) {
    Write-Host "[AVISO] Arquivo .env não encontrado na raiz. Copie .env.example para .env e preencha as chaves." -ForegroundColor Yellow
}

if ($Docker) {
    Write-Host "[1/2] Gerando build do frontend..." -ForegroundColor Cyan
    Push-Location $FrontDir
    try {
        if (-not (Test-Path (Join-Path $FrontDir "node_modules"))) {
            npm install
        }
        npm run build
    } finally {
        Pop-Location
    }

    Write-Host "[2/2] Subindo containers com Docker Compose..." -ForegroundColor Cyan
    Push-Location $RootDir
    try {
        docker compose up --build -d
        Write-Host "AcessiBus rodando via Docker Compose!" -ForegroundColor Green
    } finally {
        Pop-Location
    }
    exit 0
}

# --- Modo Desenvolvimento Local ---
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "[Setup] Criando ambiente virtual Python em backend\.venv..." -ForegroundColor Yellow
    Push-Location $BackendDir
    try {
        python -m venv .venv
        if ($LASTEXITCODE -ne 0) {
            throw "Falha ao criar o ambiente virtual do backend."
        }
    } finally {
        Pop-Location
    }
}

if (-not $RemoteApi) {
    & $VenvPython -m pip show uvicorn *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[Setup] Instalando dependencias do backend..." -ForegroundColor Yellow
        & $VenvPython -m pip install -r (Join-Path $BackendDir "requirements.txt")
        if ($LASTEXITCODE -ne 0) {
            throw "Falha ao instalar as dependencias do backend."
        }
    }
}

if (-not (Test-Path (Join-Path $FrontDir "node_modules"))) {
    Write-Host "[Setup] Instalando dependências do frontend..." -ForegroundColor Yellow
    Push-Location $FrontDir
    try {
        npm install
    } finally {
        Pop-Location
    }
}

$backendProc = $null

try {
    if (-not $RemoteApi) {
        Write-Host "[1/2] Iniciando backend FastAPI (porta 8000)..." -ForegroundColor Green
        $backendProc = Start-Process -FilePath $VenvPython `
            -ArgumentList "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--reload" `
            -WorkingDirectory $BackendDir `
            -PassThru

        $env:VITE_API_TARGET = "http://127.0.0.1:8000"
        $env:VITE_WS_TARGET = "ws://127.0.0.1:8000"
        Write-Host "      Backend PID: $($backendProc.Id) | http://localhost:8000/health" -ForegroundColor DarkGray
        Write-Host "      App:         http://localhost:5173" -ForegroundColor Cyan
        Write-Host "      Backoffice:  http://localhost:5173/backoffice/" -ForegroundColor Cyan
    } else {
        Write-Host "[1/2] Modo RemoteApi ativo (usando proxy padrão em acessibus.org)." -ForegroundColor Yellow
        Remove-Item Env:VITE_API_TARGET -ErrorAction SilentlyContinue
        Remove-Item Env:VITE_WS_TARGET -ErrorAction SilentlyContinue
    }

    Write-Host "[2/2] Iniciando frontend Vite (Ctrl+C encerra tudo)..." -ForegroundColor Green
    Push-Location $FrontDir
    try {
        npm run dev
    } finally {
        Pop-Location
    }
} finally {
    if ($backendProc -and -not $backendProc.HasExited) {
        Write-Host "`nEncerrando backend (PID $($backendProc.Id))..." -ForegroundColor Yellow
        Stop-Process -Id $backendProc.Id -Force -ErrorAction SilentlyContinue
    }
    Write-Host "AcessiBus encerrado." -ForegroundColor Cyan
}
