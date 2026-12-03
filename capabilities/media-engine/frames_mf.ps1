<#
.SYNOPSIS
  Still frames through Windows Media Foundation (Windows.Media.Editing). No libav.

.DESCRIPTION
  Invoked only by media_frames.py with a JSON request file:
    { "source": "<abs path>", "frames": [ { "seconds": 1.5, "output": "<abs path>",
      "width": 640, "height": 360, "format": "png" | "jpg" } ] }
  Writes one image per entry and prints one compact JSON line. Never plays audio,
  opens a window or touches the network. Requires Windows PowerShell 5.1 (Desktop),
  because PowerShell 7 does not project WinRT types.
#>
param([Parameter(Mandatory = $true)][string]$Request)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3

function Write-Result([hashtable]$Packet, [int]$Code) {
    [Console]::Out.WriteLine(($Packet | ConvertTo-Json -Compress -Depth 4))
    exit $Code
}

if ($PSVersionTable.PSEdition -ne 'Desktop') {
    Write-Result @{ status = 'BLOCKED'; failure = 'WINDOWS_POWERSHELL_5_REQUIRED' } 2
}

try {
    $req = Get-Content -LiteralPath $Request -Raw -Encoding UTF8 | ConvertFrom-Json
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    Add-Type -AssemblyName System.Drawing
    $null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
    $null = [Windows.Media.Editing.MediaClip, Windows.Media, ContentType = WindowsRuntime]
    $null = [Windows.Media.Editing.MediaComposition, Windows.Media, ContentType = WindowsRuntime]
    $null = [Windows.Media.Editing.VideoFramePrecision, Windows.Media, ContentType = WindowsRuntime]
    $null = [Windows.Graphics.Imaging.ImageStream, Windows.Graphics, ContentType = WindowsRuntime]

    $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1

    function Await($Operation, [Type]$ResultType) {
        $task = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($Operation))
        if (-not $task.Wait(60000)) { throw 'MF_TIMEOUT' }
        return $task.Result
    }

    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync([string]$req.source)) ([Windows.Storage.StorageFile])
    $clip = Await ([Windows.Media.Editing.MediaClip]::CreateFromFileAsync($file)) ([Windows.Media.Editing.MediaClip])
    $composition = New-Object Windows.Media.Editing.MediaComposition
    # WinRT IVector projects as IList, but PowerShell cannot call .Add on the raw
    # System.__ComObject. Insert via the declared IList`1 property type works.
    $clipsProperty = [Windows.Media.Editing.MediaComposition].GetProperty('Clips')
    $clipsProperty.PropertyType.GetMethod('Insert').Invoke(
        $clipsProperty.GetValue($composition), @([int]0, $clip))

    $written = @()
    foreach ($frame in $req.frames) {
        $at = [TimeSpan]::FromSeconds([double]$frame.seconds)
        $operation = $composition.GetThumbnailAsync($at, [int]$frame.width, [int]$frame.height,
            [Windows.Media.Editing.VideoFramePrecision]::NearestFrame)
        $imageStream = Await $operation ([Windows.Graphics.Imaging.ImageStream])
        $netStream = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($imageStream)
        try {
            $image = [System.Drawing.Image]::FromStream($netStream)
            try {
                $format = if ([string]$frame.format -eq 'png') { [System.Drawing.Imaging.ImageFormat]::Png } else { [System.Drawing.Imaging.ImageFormat]::Jpeg }
                $image.Save([string]$frame.output, $format)
            } finally { $image.Dispose() }
        } finally {
            $netStream.Dispose()
            $imageStream.Dispose()
        }
        $written += @{ file = [System.IO.Path]::GetFileName([string]$frame.output); bytes = (Get-Item -LiteralPath ([string]$frame.output)).Length }
    }
    Write-Result @{ status = 'FRAMES_WRITTEN'; backend = 'windows-media-foundation'; frames = $written } 0
}
catch {
    # Never echo exception text: it can contain the private source path.
    Write-Result @{ status = 'BLOCKED'; failure = 'MEDIA_FOUNDATION_FAILED' } 2
}
