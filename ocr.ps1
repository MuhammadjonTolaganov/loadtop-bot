# Windows'ning o'z OCR'i bilan rasm yoki PDF dagi matnni o'qiydi (bepul, internet kerak emas).
# Ishlatish: powershell -NoProfile -ExecutionPolicy Bypass -File ocr.ps1 fayl.png|fayl.pdf
param([string]$Path, [int]$MaxPages = 10)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]

$ext = [System.WindowsRuntimeSystemExtensions].GetMethods()
$asTaskT = $ext | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$asTaskA = $ext | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1
function Wait-Op($op, [Type]$t) {
    $task = $asTaskT.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait() | Out-Null; $task.Result
}
function Wait-Act($op) { $task = $asTaskA.Invoke($null, @($op)); $task.Wait() | Out-Null }

$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('en-US'))

function Read-Stream($stream) {
    $dec = Wait-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bmp = Wait-Op ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    if ($bmp.PixelWidth -gt [Windows.Media.Ocr.OcrEngine]::MaxImageDimension -or
        $bmp.PixelHeight -gt [Windows.Media.Ocr.OcrEngine]::MaxImageDimension) {
        $s = [Windows.Media.Ocr.OcrEngine]::MaxImageDimension / [math]::Max($bmp.PixelWidth, $bmp.PixelHeight)
        $t = [Windows.Graphics.Imaging.BitmapTransform]::new()
        $t.ScaledWidth = [uint32]($bmp.PixelWidth * $s); $t.ScaledHeight = [uint32]($bmp.PixelHeight * $s)
        $bmp = Wait-Op ($dec.GetSoftwareBitmapAsync($bmp.BitmapPixelFormat, $bmp.BitmapAlphaMode, $t,
            [Windows.Graphics.Imaging.ExifOrientationMode]::IgnoreExifOrientation,
            [Windows.Graphics.Imaging.ColorManagementMode]::DoNotColorManage)) ([Windows.Graphics.Imaging.SoftwareBitmap])
    }
    $res = Wait-Op ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    # So'zlarni Y bo'yicha guruhlab, jadvalning har bir satrini bitta qatorga yig'amiz
    $words = foreach ($l in $res.Lines) { foreach ($w in $l.Words) {
        [pscustomobject]@{ X = $w.BoundingRect.X; Y = $w.BoundingRect.Y + $w.BoundingRect.Height / 2
                           H = $w.BoundingRect.Height; T = $w.Text } } }
    $rows = [System.Collections.ArrayList]::new()
    foreach ($w in ($words | Sort-Object Y)) {
        $r = $rows | Where-Object { [math]::Abs($_.Y - $w.Y) -lt ($w.H * 0.6) } | Select-Object -First 1
        if ($r) { $r.W.Add($w) | Out-Null } else {
            $l = [System.Collections.ArrayList]::new(); $l.Add($w) | Out-Null
            $rows.Add([pscustomobject]@{ Y = $w.Y; W = $l }) | Out-Null }
    }
    foreach ($r in $rows) {
        $parts = @(); $prev = $null
        foreach ($w in ($r.W | Sort-Object X)) {
            # katta bo'shliq = boshqa ustun
            if ($prev -and ($w.X - $prev) -gt ($w.H * 2)) { $parts += '|' }
            $parts += $w.T; $prev = $w.X + ($w.T.Length * $w.H * 0.5)
        }
        $parts -join ' '
    }
}

$file = Wait-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync((Resolve-Path $Path).Path)) ([Windows.Storage.StorageFile])
if ($Path.ToLower().EndsWith('.pdf')) {
    $doc = Wait-Op ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument])
    $n = [math]::Min([int]$doc.PageCount, $MaxPages)
    for ($i = 0; $i -lt $n; $i++) {
        $page = $doc.GetPage($i)
        $ms = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
        $opt = [Windows.Data.Pdf.PdfPageRenderOptions]::new()
        $opt.DestinationWidth = [uint32][math]::Min(2400, [math]::Max(1600, $page.Size.Width * 2.5))
        Wait-Act ($page.RenderToStreamAsync($ms, $opt))
        Read-Stream $ms
    }
} else {
    $stream = Wait-Op ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    Read-Stream $stream
}
