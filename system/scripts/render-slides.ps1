# Render a registered local PPTX copy into the raw media store, never the source tree.
param(
    [Parameter(Mandatory)][string]$Deck,
    [Parameter(Mandatory)][string]$AssetId,
    [Parameter(Mandatory)][int[]]$Pages,
    [string]$DataDir = (Join-Path (Split-Path -Parent $PSScriptRoot) 'data')
)
$ErrorActionPreference = 'Stop'
$raw = (Resolve-Path -LiteralPath (Join-Path $DataDir 'raw')).Path
$path = (Resolve-Path -LiteralPath $Deck).Path
if (-not $path.StartsWith($raw + '\', [StringComparison]::OrdinalIgnoreCase) -or
    [IO.Path]::GetExtension($path) -ne '.pptx') { throw 'Use a local .pptx copy under raw.' }
$hash = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
$folder = Join-Path $raw "previews\$hash"
New-Item -ItemType Directory -Force -Path $folder | Out-Null
$powerpoint = New-Object -ComObject PowerPoint.Application
$deckFile = $null
try {
    $deckFile = $powerpoint.Presentations.Open($path, -1, 0, 0)
    $width = 1440
    $height = [int]($width * $deckFile.PageSetup.SlideHeight / $deckFile.PageSetup.SlideWidth)
    $entries = foreach ($page in ($Pages | Sort-Object -Unique)) {
        if ($page -lt 1 -or $page -gt $deckFile.Slides.Count) { throw "Invalid slide $page." }
        $file = Join-Path $folder "$page.png"
        if (-not (Test-Path -LiteralPath $file)) {
            $deckFile.Slides.Item($page).Export($file, 'PNG', $width, $height)
        }
        [ordered]@{asset_id=$AssetId;source_hash=$hash;page=$page;path="previews/$hash/$page.png"
            sha256=(Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()}
    }
    $manifest = Join-Path $folder 'media.local.json'
    ConvertTo-Json -InputObject @($entries) | Set-Content -Encoding utf8NoBOM -LiteralPath $manifest
    Write-Output $manifest
} finally {
    if ($null -ne $deckFile) { $deckFile.Close() }
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($powerpoint)
}
