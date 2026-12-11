param([string]$Label='scroll-editor-visible')
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$qa=Join-Path $env:LOCALAPPDATA 'SchoolScheduleAI-QA-Sequence-20261017\runtime\school_data.json'
$data=Get-Content -Raw -Encoding UTF8 $qa|ConvertFrom-Json
if($data.school_name -ne 'My School' -or (@($data.teachers.id|Sort-Object)-join ',') -ne 'QA_T1,QA_T2,QA_T3'){throw 'Wrong isolated fixture'}
$process=@(Get-Process SchoolScheduleAI)
if($process.Count -ne 1){throw 'Expected one QA application'}
$condition=New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ProcessIdProperty,$process[0].Id)
$windows=[System.Windows.Automation.AutomationElement]::RootElement.FindAll([System.Windows.Automation.TreeScope]::Children,$condition)
$main=@($windows|Where-Object {$_.Current.Name -eq 'School Schedule AI'})[0]
$name=New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty,'My School')
if(-not $main.FindFirst([System.Windows.Automation.TreeScope]::Descendants,$name)){throw 'QA UI school guard failed'}
function Rect($r){@{x=$r.X;y=$r.Y;width=$r.Width;height=$r.Height;right=$r.Right;bottom=$r.Bottom}}
$window=$main.Current.BoundingRectangle
$results=@()
foreach($id in @('card-disclosure-Αλλαγή σειράς μαθημάτων','sequence-section','sequence-subject-1','sequence-subject-2','sequence-subject-3')){
 $condition=New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty,$id)
 $element=$main.FindFirst([System.Windows.Automation.TreeScope]::Descendants,$condition)
 if(-not $element){throw "Missing selector: $id"}
 $r=$element.Current.BoundingRectangle
 $visible=(-not $element.Current.IsOffscreen -and $r.Width -gt 0 -and $r.Height -gt 0 -and $r.Left -ge $window.Left -and $r.Right -le $window.Right -and $r.Top -ge ($window.Top+30) -and $r.Bottom -le $window.Bottom)
 $parent=[System.Windows.Automation.TreeWalker]::ControlViewWalker.GetParent($element)
 $scrollBounds=@()
 while($parent -and $parent -ne $main){
  [object]$pattern=$null
  if($parent.TryGetCurrentPattern([System.Windows.Automation.ScrollPattern]::Pattern,[ref]$pattern)){
   $sr=$parent.Current.BoundingRectangle
   $scrollBounds+=@(Rect $sr)
   if($r.Top -lt $sr.Top -or $r.Bottom -gt $sr.Bottom){$visible=$false}
  }
  $parent=[System.Windows.Automation.TreeWalker]::ControlViewWalker.GetParent($parent)
 }
 $results+=@{id=$id;name=$element.Current.Name;is_offscreen=$element.Current.IsOffscreen;bounds=(Rect $r);ancestor_scroll_viewports=$scrollBounds;visible=$visible}
}
$result=@{pid=$process[0].Id;window=(Rect $window);selectors=$results;all_visible=(@($results|Where-Object {-not $_.visible}).Count -eq 0)}
$result|ConvertTo-Json -Depth 8|Set-Content (Join-Path $PSScriptRoot "evidence\$Label.json") -Encoding UTF8
$result|ConvertTo-Json -Depth 8 -Compress
if(-not $result.all_visible){throw 'Sequence editor starts outside the visible viewport'}
