param([Parameter(Mandatory=$true)][int]$ExpectedPid)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$process=Get-Process -Id $ExpectedPid -ErrorAction SilentlyContinue
if(-not $process){@{already_closed=$ExpectedPid}|ConvertTo-Json -Compress;exit}
if($process.ProcessName -ne 'SchoolScheduleAI'){throw 'Unexpected process'}
$condition=New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ProcessIdProperty,$ExpectedPid)
$windows=[System.Windows.Automation.AutomationElement]::RootElement.FindAll([System.Windows.Automation.TreeScope]::Children,$condition)
$window=@($windows|Where-Object {$_.Current.Name -eq 'School Schedule AI'})[0]
$items=$window.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)
$generate=@($items|Where-Object {$_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button -and $_.Current.Name -eq 'Δημιουργία' -and $_.Current.IsEnabled})
$pending=@($items|Where-Object {$_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Window -or ($_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button -and $_.Current.Name -match 'Αποθήκευση αλλαγών|Διακοπή δημιουργίας|Ακύρωση')})
if($generate.Count -ne 1 -or $pending.Count -gt 0){throw ('Schedule state changed: generate='+$generate.Count+', pending='+$pending.Count)}
([System.Windows.Automation.WindowPattern]$window.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern)).Close()
Start-Sleep -Milliseconds 600
if(Get-Process -Id $ExpectedPid -ErrorAction SilentlyContinue){throw 'App did not exit normally'}
@{closed=$ExpectedPid;method='WindowPattern.Close'}|ConvertTo-Json -Compress
