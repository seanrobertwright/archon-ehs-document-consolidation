# Regenerates the synthetic legacy-format fixtures in tests/fixtures/legacy with Microsoft Office.
# Every word in them is invented. The files are committed, so the tests never need Office;
# run this only to rebuild them: pwsh tools/make_legacy_fixtures.ps1
$ErrorActionPreference = 'Stop'
$out = Join-Path $PSScriptRoot '..\tests\fixtures\legacy'
New-Item -ItemType Directory -Force $out | Out-Null
$out = (Resolve-Path $out).Path

# Word 97-2003 (.doc): heading, body, a table and a footnote.
$word = New-Object -ComObject Word.Application
$word.Visible = $false
try {
    $doc = $word.Documents.Add()
    $sel = $word.Selection
    $sel.Style = $doc.Styles.Item(-2)  # wdStyleHeading1
    $sel.TypeText('Hot Work Permit Procedure HW-07')
    $sel.TypeParagraph()
    $sel.Style = $doc.Styles.Item(-1)  # wdStyleNormal
    $sel.TypeText('Purpose: a hot work permit shall be issued before welding, cutting or grinding outside the maintenance shop. A fire watch shall remain for 60 minutes after the work ends.')
    $sel.TypeParagraph()
    $table = $doc.Tables.Add($sel.Range, 2, 2)
    $table.Cell(1, 1).Range.Text = 'Role'
    $table.Cell(1, 2).Range.Text = 'Responsibility'
    $table.Cell(2, 1).Range.Text = 'Fire watch'
    $table.Cell(2, 2).Range.Text = 'Monitor sparks and keep an extinguisher ready'
    $doc.Footnotes.Add($doc.Paragraphs.Item(2).Range, [Type]::Missing, 'Synthetic footnote for fixture testing.') | Out-Null
    $doc.SaveAs([ref](Join-Path $out 'hot-work-legacy.doc'), [ref]0)  # wdFormatDocument
    $doc.Close([ref]0)
} finally { $word.Quit() }

# Excel 97-2003 (.xls): two sheets, strings, numbers and a formula.
$excel = New-Object -ComObject Excel.Application
$excel.Visible = $false
$excel.DisplayAlerts = $false
try {
    $wb = $excel.Workbooks.Add()
    while ($wb.Worksheets.Count -lt 2) { $wb.Worksheets.Add() | Out-Null }
    $s1 = $wb.Worksheets.Item(1); $s1.Name = 'Inspections'
    $s1.Cells.Item(1, 1).Value2 = 'Fire extinguisher monthly inspection log'
    $s1.Cells.Item(2, 1).Value2 = 'Location'; $s1.Cells.Item(2, 2).Value2 = 'Count'
    $s1.Cells.Item(3, 1).Value2 = 'Shipping dock'; $s1.Cells.Item(3, 2).Value2 = 4
    $s1.Cells.Item(4, 1).Value2 = 'Quality lab'; $s1.Cells.Item(4, 2).Value2 = 2.5
    $s1.Cells.Item(5, 1).Value2 = 'Total'; $s1.Cells.Item(5, 2).Formula = '=SUM(B3:B4)'
    $s2 = $wb.Worksheets.Item(2); $s2.Name = 'Notes'
    $s2.Cells.Item(1, 1).Value2 = 'Inspector initials are required for every extinguisher entry.'
    $wb.SaveAs((Join-Path $out 'extinguisher-log-legacy.xls'), 56)  # xlExcel8
    $wb.Close($false)
} finally { $excel.Quit() }

# PowerPoint 97-2003 (.ppt): two slides, speaker notes on the second.
$ppt = New-Object -ComObject PowerPoint.Application
try {
    $pres = $ppt.Presentations.Add(0)  # msoFalse: no window
    $s1 = $pres.Slides.Add(1, 1)  # ppLayoutTitle
    $s1.Shapes.Item(1).TextFrame.TextRange.Text = 'Forklift Safety Refresher'
    $s1.Shapes.Item(2).TextFrame.TextRange.Text = 'Annual training for powered industrial trucks'
    $s2 = $pres.Slides.Add(2, 2)  # ppLayoutText
    $s2.Shapes.Item(1).TextFrame.TextRange.Text = 'Daily pre-use inspection'
    $s2.Shapes.Item(2).TextFrame.TextRange.Text = 'Check forks, chains, horn and brakes before each shift'
    $s2.NotesPage.Shapes.Placeholders.Item(2).TextFrame.TextRange.Text = 'Speaker note: remind operators to tag out a failed truck.'
    $pres.SaveAs((Join-Path $out 'forklift-training-legacy.ppt'), 1)  # ppSaveAsPresentation
    $pres.Close()
} finally { $ppt.Quit() }

# Outlook .msg is not generated here: Outlook COM needs a classic mail profile. tests/synth.py
# writes the .msg fixture as an OLE compound file, and the test suite checks it with extract-msg.

# Office stamps the user's name into the metadata (author, last saved by, Excel write access).
# Overwrite it with an equal-length placeholder so no stream length or offset changes.
$who = [Environment]::UserName
foreach ($candidate in @((New-Object -ComObject Word.Application).UserName, $who)) {
    if (-not $candidate) { continue }
    $from = [Text.Encoding]::GetEncoding(1252).GetBytes($candidate)
    $to = [Text.Encoding]::ASCII.GetBytes(('EHS fixture'.PadRight($from.Length)).Substring(0, $from.Length))
    foreach ($file in Get-ChildItem $out) {
        $bytes = [IO.File]::ReadAllBytes($file.FullName)
        for ($i = 0; $i -le $bytes.Length - $from.Length; $i++) {
            $match = $true
            for ($k = 0; $k -lt $from.Length; $k++) { if ($bytes[$i + $k] -ne $from[$k]) { $match = $false; break } }
            if ($match) { [Array]::Copy($to, 0, $bytes, $i, $to.Length) }
        }
        [IO.File]::WriteAllBytes($file.FullName, $bytes)
    }
}

Get-ChildItem $out | Select-Object Name, Length
