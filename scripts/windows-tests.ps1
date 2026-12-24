param([Parameter(Mandatory)][string] $Features)
if (!$env:CI -or !$env:GITHUB_ACTIONS) { throw 'only for a machine of CI' }
Set-NetFirewallProfile -All -NotifyOnListen False
if (Get-Process UserOOBEBroker, WWAHost, CloudExperienceHost* -ErrorAction SilentlyContinue) {
    $null = New-Item -Force HKLM:\SOFTWARE\Policies\Microsoft\Windows\OOBE
    Set-ItemProperty HKLM:\SOFTWARE\Policies\Microsoft\Windows\OOBE DisablePrivacyExperience 1 -Type DWord
    Stop-Process -Force -Name UserOOBEBroker, WWAHost, CloudExperienceHost*, explorer -ErrorAction SilentlyContinue
}
$env:DESKWEAVE_TEST_KVM = 'windows'
cargo test -p deskweave --locked --no-default-features --features $Features --test kvm --no-run
if ($LASTEXITCODE) { exit 1 }
$env:DW_MUT = '0'
cargo test -p deskweave --locked --no-default-features --features $Features --test kvm -- --test-threads=1 | Select-String 'test result|FAILED'
foreach ($m in 0, 0, 0, 0, 0, 11, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 0) {
    $env:DW_MUT = "$m"
    $out = cargo test -p deskweave --locked --no-default-features --features $Features --test kvm caps_lock -- --nocapture --test-threads=1 2>&1
    Write-Output "MUTANT $m code $LASTEXITCODE $(($out | Select-String 'SEEN|panicked at|left:|right:' | Select-Object -First 3) -join ' | ')"
}
exit 0
