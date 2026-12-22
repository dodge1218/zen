# Windows PowerShell 5.1. Fresh CLI calls from one warm shell. No workload launches.
param([string]$Zen = 'zen')
$ErrorActionPreference = 'Stop'
if (-not ('ZenComparisonCounters' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class ZenComparisonCounters {
    [DllImport("kernel32.dll")] static extern bool GetSystemTimes(out long idle,out long kernel,out long user);
    [DllImport("psapi.dll")] static extern bool GetPerformanceInfo(IntPtr[] info,int size);
    public static long[] Read() {
        long idle,kernel,user;
        var info=new IntPtr[16];
        if (!GetSystemTimes(out idle,out kernel,out user) || !GetPerformanceInfo(info,info.Length*IntPtr.Size))
            throw new Exception("counter query failed");
        long page=info[10].ToInt64();
        return new long[]{idle,kernel+user,info[5].ToInt64()*page/1048576,
            (info[2].ToInt64()-info[1].ToInt64())*page/1048576};
    }
}
'@
}
function Get-LocalAssessment([string]$Kind) {
    $a=[ZenComparisonCounters]::Read()
    Start-Sleep -Milliseconds 250
    $b=[ZenComparisonCounters]::Read()
    $busy=[Math]::Round(100*(1-($b[0]-$a[0])/($b[1]-$a[1])),1)
    $answer=@{AvailableMiB=$b[2]; CommitFreeMiB=$b[3]; BusyPct=$busy}
    if ($Kind -in 'doctor','both') {
        $answer.Top = @(Get-Process | Sort-Object WorkingSet64 -Descending |
            Select-Object -First 5 Id, WorkingSet64)
    }
    if ($Kind -in 'check','both') {
        $memory=[Math]::Min($b[2],$b[3])-4096
        $cpu=[Environment]::ProcessorCount*(1-$busy/100)-1
        $answer.FreeMiB=[Math]::Max(0L,$memory)
        $answer.FreeCores=[Math]::Max(0.0,$cpu)
        $answer.Fit=[Math]::Max(0.0,[Math]::Min(4.0,[Math]::Min([Math]::Floor($memory/2048),[Math]::Floor($cpu))))
    }
    [pscustomobject]$answer
}
function Invoke-ZenComparison([string]$Kind) {
    if ($Kind -eq 'status') { & $Zen status --json; if ($LASTEXITCODE) { throw 'status failed' } }
    if ($Kind -in 'doctor','both') { & $Zen doctor; if ($LASTEXITCODE) { throw 'doctor failed' } }
    if ($Kind -in 'check','both') {
        & $Zen check --mib 2048 --workers 4 --json
        if ($LASTEXITCODE -notin 0,75) { throw 'check failed' }
    }
}
if ($env:ZEN_STATE_DIR -and (Test-Path (Join-Path $env:ZEN_STATE_DIR 'queue-v1.sqlite3'))) {
    throw 'Use an empty isolated state directory'
}
if (-not $env:ZEN_STATE_DIR) { throw 'Set ZEN_STATE_DIR to an unused local path' }
$rows=foreach ($block in 0..6) {
    foreach ($kind in 'status','doctor','check','both') {
        $order=if ($block % 2) { 'native','zen' } else { 'zen','native' }
        foreach ($tool in $order) {
            $timer=[Diagnostics.Stopwatch]::StartNew()
            if ($tool -eq 'native') { $value=Get-LocalAssessment $kind }
            else { $value=@(Invoke-ZenComparison $kind) }
            $timer.Stop()
            $fit=$null
            if ($tool -eq 'native') {
                if ($kind -in 'doctor','both' -and $value.Top.Count -ne 5) { throw 'native inventory' }
                $free=$value.AvailableMiB; $commit=$value.CommitFreeMiB; $busy=$value.BusyPct; $fit=$value.Fit
            } else {
                if ($kind -in 'doctor','both' -and @($value -match '^  PID ').Count -ne 5) { throw 'Zen inventory' }
                if ($kind -eq 'doctor') {
                    $free=$null; $commit=$null; $busy=$null
                } else {
                    $s=$value[-1] | ConvertFrom-Json
                    if ($kind -ne 'status') { $fit=$s.workers_fit; $s=$s.sample }
                    $free=$s.available_mib; $commit=$s.commit_free_mib; $busy=$s.cpu_busy_pct
                }
            }
            if ($block) {
                [pscustomobject]@{block=$block; task=$kind; tool=$tool; ms=[Math]::Round($timer.Elapsed.TotalMilliseconds,2)
                    available_mib=$free; commit_free_mib=$commit; busy_pct=$busy; workers_fit=$fit}
            }
        }
    }
}
$rows | ConvertTo-Json -Depth 3
