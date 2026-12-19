param([string]$ExistingUid)
$ErrorActionPreference = 'Stop'
$base = 'http://localhost:3000/api'
$cred = Get-Credential -Message 'Local Grafana login'
$auth = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(($cred.UserName + ':' + $cred.GetNetworkCredential().Password)))
$headers = @{Authorization="Basic $auth"}
$template = Get-Content -Raw "$PSScriptRoot/dashboards/support.json" | ConvertFrom-Json
$found = @(Invoke-RestMethod "$base/search?type=dash-db&limit=5000" -Headers $headers | ForEach-Object { $_ } | Where-Object { $_.uid })
$uid = $template.uid
if ($ExistingUid) {
    if ($ExistingUid -notin $found.uid) { throw 'Unknown dashboard UID' }
    $uid = $ExistingUid
}
if ($found.Count -and !($found.uid -contains $uid)) {
    $found | Format-Table title,uid
    throw 'Existing dashboards found. Review before importing any panels.'
}
if ($found.uid -contains $uid) {
    $existing = Invoke-RestMethod "$base/dashboards/uid/$uid" -Headers $headers
    $dashboard = $existing.dashboard
    $folder = $existing.meta.folderUid
    $id = ($dashboard.panels | Measure-Object id -Maximum).Maximum
    $y = ($dashboard.panels | ForEach-Object { $_.gridPos.y + $_.gridPos.h } | Measure-Object -Maximum).Maximum
    foreach ($panel in $template.panels) {
        if ($dashboard.panels.title -contains $panel.title) { continue }
        $id++
        $panel.id = $id
        $panel.gridPos.y += $y
        $dashboard.panels += $panel
    }
} else {
    $dashboard = $template
    $folder = ''
}
$body = @{dashboard=$dashboard;folderUid=$folder;overwrite=$false} | ConvertTo-Json -Depth 80
Invoke-RestMethod "$base/dashboards/db" -Headers $headers -Method Post -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
