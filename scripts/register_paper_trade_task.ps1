# PaperTradeLoop タスクスケジューラー登録スクリプト
# 管理者権限で実行すること: powershell -ExecutionPolicy Bypass -File register_paper_trade_task.ps1

$taskName = "PaperTradeLoop"
$cmdPath   = "C:\_dev\repos\ai-agents\scripts\tasks\PaperTradeLoop.cmd"
$workDir   = "C:\_dev\repos\ai-agents"

# 既存タスクを削除（冪等性）
Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue

# アクション: cmd.exe 経由で実行
$action = New-ScheduledTaskAction `
    -Execute "cmd.exe" `
    -Argument "/c `"$cmdPath`"" `
    -WorkingDirectory $workDir

# トリガー: 今日0時から6時間おき（繰り返し）
$startTime = (Get-Date -Hour 0 -Minute 0 -Second 0).AddDays(0)
$trigger = New-ScheduledTaskTrigger `
    -Once `
    -At $startTime `
    -RepetitionInterval (New-TimeSpan -Hours 6) `
    -RepetitionDuration ([TimeSpan]::MaxValue)

# 設定
$settings = New-ScheduledTaskSettingsSet `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1) `
    -StartWhenAvailable `
    -RunOnlyIfNetworkAvailable `
    -WakeToRun:$false

# 登録（現在のユーザーで実行）
Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -RunLevel Highest `
    -Force

Write-Host "✅ タスク '$taskName' を登録しました（6時間おき）" -ForegroundColor Green
Write-Host "   次回実行: $(Get-ScheduledTask -TaskName $taskName | Get-ScheduledTaskInfo | Select-Object -ExpandProperty NextRunTime)" -ForegroundColor Cyan
