Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($WinRtTask, $ResultType) {
    if (-not $WinRtTask) { return $null }
    try {
        $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
        $netTask = $asTask.Invoke($null, @($WinRtTask))
        if ($netTask.Wait(1200)) { return $netTask.Result }
    } catch {}
    return $null
}
$mgr = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
$s = $mgr.GetCurrentSession()
if (-not $s) {
    $all = $mgr.GetSessions()
    if ($all.Count -gt 0) { $s = $all[0] }
}
if ($s) {
    $pb = $s.GetPlaybackInfo()
    $tl = $s.GetTimelineProperties()
    $props = Await ($s.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
    Write-Output "App: $($s.SourceAppUserModelId)"
    Write-Output "Title: $($props.Title)"
    Write-Output "Artist: $($props.Artist)"
    Write-Output "Status: $($pb.PlaybackStatus)"
    Write-Output "Position: $($tl.Position.TotalMilliseconds)"
    Write-Output "EndTime: $($tl.EndTime.TotalMilliseconds)"
    Write-Output "LastUpdatedTime: $($tl.LastUpdatedTime)"
    Write-Output "CanSeek: $($pb.Controls.IsPlaybackPositionEnabled)"
}
