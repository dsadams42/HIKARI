[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$failures = [System.Collections.Generic.List[string]]::new()
$passes = [System.Collections.Generic.List[string]]::new()

function Assert-Project {
    param(
        [Parameter(Mandatory)][bool]$Condition,
        [Parameter(Mandatory)][string]$Message
    )

    if ($Condition) {
        $script:passes.Add($Message)
    }
    else {
        $script:failures.Add($Message)
    }
}

function Read-ProjectText {
    param([Parameter(Mandatory)][string]$RelativePath)

    $path = Join-Path $ProjectRoot $RelativePath
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        return ''
    }
    return Get-Content -Raw -LiteralPath $path
}

$requiredFiles = @(
    'README.md',
    'AGENTS.md',
    '.gitignore',
    'assets/branding/hikari-emblem.svg',
    'assets/branding/hikari-logo-light.svg',
    'assets/branding/hikari-logo-dark.svg',
    'assets/branding/hikari-wordmark.svg',
    'docs/index.html',
    'docs/styles.css',
    'docs/assets/architecture-concept.svg',
    'docs/project_identity.md',
    'docs/development_log.md'
)

foreach ($relativePath in $requiredFiles) {
    $exists = Test-Path -LiteralPath (Join-Path $ProjectRoot $relativePath) -PathType Leaf
    Assert-Project $exists "required artifact exists: $relativePath"
}

$officialName = 'Harness for Inductive Knowledge Adaptation and Reconfigurable Intelligence'
$tagline = 'Generalized by design. Specialized through learning.'
$identityFiles = @('README.md', 'AGENTS.md', 'docs/project_identity.md', 'docs/index.html')
foreach ($relativePath in $identityFiles) {
    $content = Read-ProjectText $relativePath
    Assert-Project ($content.Contains($officialName)) "$relativePath contains the official full name"
    Assert-Project ($content.Contains($tagline)) "$relativePath contains the official tagline"
}

$identity = Read-ProjectText 'docs/project_identity.md'
foreach ($heading in @(
    '# HIKARI Project Identity',
    '## Official identity',
    '## Scientific motivation',
    '## Research philosophy',
    '## Name and etymology',
    '## Acronym principles',
    '## Visual identity',
    '## Relationship to existing research'
)) {
    Assert-Project ($identity.Contains($heading)) "project identity defines $heading"
}

$agents = Read-ProjectText 'AGENTS.md'
foreach ($instruction in @(
    'independent scientific research project',
    'generalized architecture and project-specific adaptation',
    'Do not incorporate project-specific scientific assumptions',
    'Do not claim experimental results or implemented capabilities',
    'docs/research_brief.md) as the governing technical specification'
)) {
    Assert-Project ($agents.Contains($instruction)) "AGENTS.md preserves instruction: $instruction"
}

$svgFiles = @(
    'assets/branding/hikari-emblem.svg',
    'assets/branding/hikari-logo-light.svg',
    'assets/branding/hikari-logo-dark.svg',
    'assets/branding/hikari-wordmark.svg',
    'docs/assets/architecture-concept.svg'
)
foreach ($relativePath in $svgFiles) {
    $path = Join-Path $ProjectRoot $relativePath
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        continue
    }
    try {
        [xml]$svg = Get-Content -Raw -LiteralPath $path
        Assert-Project ($svg.DocumentElement.LocalName -eq 'svg') "$relativePath is parseable SVG XML"
        Assert-Project ($null -ne $svg.SelectSingleNode("/*[local-name()='svg']/*[local-name()='title']")) "$relativePath has an accessible title"
        Assert-Project ($null -ne $svg.SelectSingleNode("/*[local-name()='svg']/*[local-name()='desc']")) "$relativePath has an accessible description"
    }
    catch {
        $failures.Add("$relativePath is parseable SVG XML ($($_.Exception.Message))")
    }
}

$emblem = Read-ProjectText 'assets/branding/hikari-emblem.svg'
Assert-Project ($emblem.Contains('id="hexagonal-foundation"')) 'emblem identifies the hexagonal foundation'
Assert-Project ($emblem.Contains('id="central-h"')) 'emblem identifies the central H'
$terminalCount = ([regex]::Matches($emblem, 'class="terminal-node"')).Count
$extensionCount = ([regex]::Matches($emblem, 'class="circuit-extension"')).Count
Assert-Project ($terminalCount -eq 6) 'emblem contains exactly six terminal nodes'
Assert-Project ($extensionCount -eq 6) 'emblem contains exactly six circuit extensions'

$html = Read-ProjectText 'docs/index.html'
foreach ($sectionId in @(
    'overview',
    'name-etymology',
    'scientific-motivation',
    'research-philosophy',
    'acronym',
    'architecture',
    'oasis',
    'objectives',
    'status',
    'publications'
)) {
    Assert-Project ($html.Contains(('id="{0}"' -f $sectionId))) "landing page includes section #$sectionId"
}

foreach ($attribute in @(
    'Project type',
    'Research area',
    'Initial application',
    'Core methodology',
    'Architectural philosophy',
    'Initial reasoning backend',
    'Long-term reasoning backend',
    'Initial benchmark',
    'Development status'
)) {
    Assert-Project ($html.Contains($attribute)) "landing page information panel includes $attribute"
}

Assert-Project ($html.Contains('conceptual model')) 'landing page labels the architecture as conceptual'
Assert-Project ($html.Contains('Demonstration-driven adaptation and scientific performance remain unimplemented and experimentally unvalidated')) 'landing page states the adaptation and validation boundary'
Assert-Project (-not ($html -match '(?i)HIKARI (is|has) (implemented|validated|operational|production-ready)')) 'landing page avoids unsupported capability claims'
Assert-Project ($html.Contains('class="concept-stages"')) 'landing page provides a reflowing text alternative to the architecture figure'
Assert-Project ($html.Contains('<dd>Codex CLI behind a replaceable interface; deterministic mock for tests</dd>')) 'landing page states the implemented replaceable Codex backend'
Assert-Project ($html.Contains('<dd>Planned: OASIS / Population Digital Twin</dd>')) 'landing page labels OASIS as a planned benchmark'

$readme = Read-ProjectText 'README.md'
Assert-Project ($readme.Contains('defines the intended research capability')) 'README frames the official description as intended capability'
Assert-Project ($readme.Contains('Codex CLI, behind a replaceable interface; deterministic mock for tests')) 'README states the implemented replaceable Codex backend'
Assert-Project ($readme.Contains('Planned — OASIS / Population Digital Twin')) 'README labels OASIS as planned'
Assert-Project ($identity.Contains('defines HIKARI''s intended research capability')) 'project identity frames the official description as intended capability'

if ($html) {
    try {
        [xml]$htmlXml = $html
        Assert-Project ($htmlXml.DocumentElement.LocalName -eq 'html') 'landing page is well-formed, browser-compatible HTML'
    }
    catch {
        $failures.Add("landing page is well-formed, browser-compatible HTML ($($_.Exception.Message))")
    }
}

$css = Read-ProjectText 'docs/styles.css'
foreach ($feature in @('@media (max-width:', '@media print', ':focus-visible', 'prefers-reduced-motion')) {
    Assert-Project ($css.Contains($feature)) "stylesheet includes $feature support"
}
Assert-Project ($css.Contains('.concept-stages')) 'stylesheet includes responsive concept-stage presentation'
Assert-Project ($css.Contains('font-size: clamp(2.6rem, 15vw, 4.8rem)')) 'mobile wordmark sizing fits a 320px viewport'

$combinedWeb = "$html`n$css"
$externalRuntimePattern = '(?i)(?:<(?:script|img)[^>]+src|<link[^>]+href|url\()\s*=*\s*[\"'']?https?://'
Assert-Project (-not ($combinedWeb -match $externalRuntimePattern)) 'landing page has no external runtime dependencies'

if ($html) {
    $referenceMatches = [regex]::Matches($html, '(?:src|href)="([^"#][^"]*)"')
    foreach ($match in $referenceMatches) {
        $reference = $match.Groups[1].Value
        if ($reference -match '^(?:https?:|mailto:|tel:|data:)') {
            continue
        }
        $candidate = Join-Path (Join-Path $ProjectRoot 'docs') $reference
        Assert-Project (Test-Path -LiteralPath $candidate -PathType Leaf) "local web reference resolves: $reference"
    }
}

$pngPreviews = @(
    'assets/branding/previews/hikari-emblem.png',
    'assets/branding/previews/hikari-logo-light.png',
    'assets/branding/previews/hikari-logo-dark.png',
    'assets/branding/previews/hikari-wordmark.png'
)
foreach ($relativePath in $pngPreviews) {
    $path = Join-Path $ProjectRoot $relativePath
    $exists = Test-Path -LiteralPath $path -PathType Leaf
    Assert-Project $exists "PNG preview exists: $relativePath"
    if ($exists) {
        $bytes = [System.IO.File]::ReadAllBytes($path)
        $hasPngSignature = $bytes.Length -gt 24 -and
            $bytes[0] -eq 0x89 -and $bytes[1] -eq 0x50 -and
            $bytes[2] -eq 0x4E -and $bytes[3] -eq 0x47
        Assert-Project $hasPngSignature "$relativePath has a valid PNG signature"
    }
}

if ($failures.Count -gt 0) {
    Write-Host "HIKARI verification failed: $($passes.Count) passed, $($failures.Count) failed." -ForegroundColor Red
    foreach ($failure in $failures) {
        Write-Host "  FAIL  $failure" -ForegroundColor Red
    }
    exit 1
}

Write-Host "HIKARI verification passed: $($passes.Count) checks, 0 failures." -ForegroundColor Green
exit 0
