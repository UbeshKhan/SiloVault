Write-Host "=== Port 8000 ===" 
$p8000 = netstat -an | Select-String ":8000" | Select-String "LISTEN"
if ($p8000) { $p8000 | ForEach-Object { Write-Host $_ } } else { Write-Host "NOT LISTENING" }

Write-Host "=== Port 3000 ==="
$p3000 = netstat -an | Select-String ":3000" | Select-String "LISTEN"
if ($p3000) { $p3000 | ForEach-Object { Write-Host $_ } } else { Write-Host "NOT LISTENING" }
