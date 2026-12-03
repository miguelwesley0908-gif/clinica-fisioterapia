param([int]$Port = 8010)

$ErrorActionPreference = "Stop"
$listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $listener) {
    Write-Output "Não há servidor escutando na porta $Port."
    exit 0
}

$process = Get-CimInstance Win32_Process -Filter "ProcessId = $($listener.OwningProcess)"
if (-not $process -or $process.CommandLine -notmatch 'app\.py') {
    throw "A porta $Port pertence a outro programa; nenhum processo foi encerrado."
}

Stop-Process -Id $listener.OwningProcess -Force
Write-Output "Servidor da Clínica encerrado na porta $Port."
