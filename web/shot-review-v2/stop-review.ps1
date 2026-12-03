param([int]$Port=8768)
$env:PYTHONUTF8='1'
& python (Join-Path $PSScriptRoot 'review_server.py') --port $Port stop
exit $LASTEXITCODE
