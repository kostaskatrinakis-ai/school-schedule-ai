param([string]$Action='dump',[string]$Window='School Schedule AI',[int]$Index=-1,[string]$ExpectedName='',[string]$Value='')
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$p=@(Get-Process SchoolScheduleAI -ErrorAction Stop)
if($p.Count -ne 1){throw 'Expected one isolated QA app process.'}
$root=[System.Windows.Automation.AutomationElement]::RootElement
$pc=New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ProcessIdProperty,$p[0].Id)
$windows=$root.FindAll([System.Windows.Automation.TreeScope]::Children,$pc)
$main=@($windows | Where-Object {$_.Current.Name -eq 'School Schedule AI'})[0]
$guard=New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty,'My School')
if(-not $main.FindFirst([System.Windows.Automation.TreeScope]::Descendants,$guard)){throw 'QA school guard failed; refusing to interact.'}
$w=@($windows | Where-Object {$_.Current.Name -eq $Window})[0]
if(-not $w){$wc=New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty,$Window);$w=@($main.FindAll([System.Windows.Automation.TreeScope]::Descendants,$wc) | Where-Object {$_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Window})[0]}
if(-not $w){$windows | ForEach-Object {$_.Current.Name}; throw "Window not found: $Window"}
$all=$w.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)
if($Action -eq 'closeWindow'){([System.Windows.Automation.WindowPattern]$w.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern)).Close(); Write-Output '{"closed":true}';exit}
if($Action -eq 'dump') {
  $i=0
  @($all | ForEach-Object {
    $a=$_; $v=$null; $t=$null
    if($a.Current.ControlType -eq [System.Windows.Automation.ControlType]::Edit){try{$v=([System.Windows.Automation.ValuePattern]$a.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)).Current.Value}catch{}}
    if($a.Current.ControlType -eq [System.Windows.Automation.ControlType]::CheckBox){try{$t=([System.Windows.Automation.TogglePattern]$a.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern)).Current.ToggleState.ToString()}catch{}}
    [pscustomobject]@{Index=$i;Type=$a.Current.ControlType.ProgrammaticName.Replace('ControlType.','');Name=$a.Current.Name;Id=$a.Current.AutomationId;Enabled=$a.Current.IsEnabled;Value=$v;Toggle=$t};$i++
  }) | ConvertTo-Json -Compress
  exit
}
if($Index -lt 0 -or $Index -ge $all.Count){throw 'Invalid observed index'}
$el=$all[$Index]
if($el.Current.Name -ne $ExpectedName){throw "Stale index: expected '$ExpectedName', found '$($el.Current.Name)'"}
switch($Action){
 'invoke' {([System.Windows.Automation.InvokePattern]$el.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)).Invoke()}
 'toggle' {([System.Windows.Automation.TogglePattern]$el.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern)).Toggle()}
 'set' {([System.Windows.Automation.ValuePattern]$el.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)).SetValue($Value)}
 'expand' {([System.Windows.Automation.ExpandCollapsePattern]$el.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern)).Expand()}
 'choose' {
  ([System.Windows.Automation.ExpandCollapsePattern]$el.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern)).Expand()
  Start-Sleep -Milliseconds 200
  $allProcess=$root.FindAll([System.Windows.Automation.TreeScope]::Descendants,$pc)
  $items=@($allProcess | Where-Object {$_.Current.Name -eq $Value -and $_.Current.ControlType -eq [System.Windows.Automation.ControlType]::ListItem})
  if($items.Count -ne 1){$allProcess | Where-Object {$_.Current.ControlType -eq [System.Windows.Automation.ControlType]::ListItem} | ForEach-Object {$_.Current.Name};throw "Expected one selection item $Value, found $($items.Count)"}
  ([System.Windows.Automation.SelectionItemPattern]$items[0].GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern)).Select()
  ([System.Windows.Automation.ExpandCollapsePattern]$el.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern)).Collapse()
 }
 'select' {([System.Windows.Automation.SelectionItemPattern]$el.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern)).Select()}
 default {throw 'Unsupported action'}
}
[pscustomobject]@{Action=$Action;Name=$ExpectedName;Index=$Index;Pid=$p[0].Id} | ConvertTo-Json -Compress
