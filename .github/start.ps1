$ErrorActionPreference = 'Stop'
$env:DESKWEAVE_DISCOVERY_TARGETS = ''
$base = Join-Path ([IO.Path]::GetTempPath()) 'dws'
$late = 0
"RESULT an empty handle counts as: $([bool][IntPtr]::Zero)"
foreach ($n in 1..40) {
    # Odd numbers: programs that Windows has never seen in this place. Even ones: the same again.
    $folder = if ($n % 2) { (New-Item -ItemType Directory "$base\p$n").FullName } else { "$base\p$($n - 1)" }
    if ($n % 2) { Copy-Item prog\*.exe $folder }
    foreach ($part in 'RUNTIME', 'CONFIG', 'DATA') { Set-Item "env:DESKWEAVE_${part}_DIR" "$base\d$n\$part" }
    $env:DESKWEAVE_UDP_PORT, $env:DESKWEAVE_MDNS_PORT = 17160, 17161
    $begin = Get-Date
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $p = Start-Process "$folder\deskweave-ui.exe" -PassThru
    $null = $p.Handle
    $started = $clock.ElapsedMilliseconds
    while ($p.MainWindowHandle -eq [IntPtr]::Zero -and $clock.Elapsed.TotalSeconds -lt 20) { Start-Sleep -Milliseconds 5; $p.Refresh() }
    $handle = $clock.ElapsedMilliseconds
    while (!$p.MainWindowTitle -and $clock.Elapsed.TotalSeconds -lt 20) { Start-Sleep -Milliseconds 5; $p.Refresh() }
    $shown = $clock.ElapsedMilliseconds
    $title = $p.MainWindowTitle
    $cpu = [int]$p.TotalProcessorTime.TotalMilliseconds
    $d = $null
    while (!$d -and $clock.Elapsed.TotalSeconds -lt 25) { $d = Get-Process deskweaved -ErrorAction SilentlyContinue | Select-Object -First 1; if (!$d) { Start-Sleep -Milliseconds 10 } }
    $born = if ($d) { [int]($d.StartTime - $begin).TotalMilliseconds } else { -1 }
    $ui = [int]($p.StartTime - $begin).TotalMilliseconds
    foreach ($t in 1..200) { $null = & "$folder\deskweave.exe" status 2>&1; if (!$LASTEXITCODE) { break }; Start-Sleep -Milliseconds 20 }
    $answers = $clock.ElapsedMilliseconds
    if ($shown -gt 250) { $late++ }
    "RESULT $n new=$($n % 2) call=$started ui_born=$ui handle=$handle shown=$shown own=$($shown - $started) title=$title cpu=$cpu daemon_born=$born answers=$answers"
    Stop-Process $p -Force
    $null = & "$folder\deskweave.exe" stop 2>&1
    foreach ($t in 1..100) { if (!(Get-Process deskweaved, deskweave-ui -ErrorAction SilentlyContinue)) { break }; Start-Sleep -Milliseconds 50 }
}
"RESULT late: $late of 40"
exit 0
