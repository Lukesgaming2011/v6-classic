"""
ui_automation.py - Native Windows UI Automation (Accessibility Tree) Helper.
Enables inspect-and-interact capabilities with Windows desktop application controls
(buttons, input fields, tabs, menus, sliders) without relying on OCR or screen coordinates.
"""

import os
import sys
import json
import subprocess
import time

script_dir = os.path.dirname(os.path.abspath(__file__))

def inspect_window_elements(target_window_title: str = None, max_depth: int = 3, max_elements: int = 35, timeout: float = 8, *, url_browser=None) -> list:
    """
    Inspects the accessibility tree of the target window (or active foreground window)
    and returns a structured list of interactive UI elements.
    """
    safe_title=str(target_window_title or '').replace("'","''")
    browser_process={'Chrome':'chrome','Edge':'msedge','Firefox':'firefox'}.get(url_browser)
    process_query=f"Get-Process -Name '{browser_process}' -ErrorAction SilentlyContinue" if browser_process else 'Get-Process'
    url_only='$true' if browser_process else '$false'
    max_depth=max(1,min(30,int(max_depth)));max_elements=max(1,min(1000,int(max_elements)))
    ps_script = f"""
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    Add-Type -AssemblyName UIAutomationClient
    Add-Type -AssemblyName UIAutomationTypes

    $targetTitle = '{safe_title}'
    $element = $null
    $urlOnly = {url_only}

    if ($targetTitle -ne "") {{
        $procs = {process_query} | Where-Object {{ $_.MainWindowTitle.IndexOf($targetTitle, [StringComparison]::OrdinalIgnoreCase) -ge 0 }} | Select-Object -First 1
        if ($procs -and $procs.MainWindowHandle -ne [IntPtr]::Zero) {{
            $element = [System.Windows.Automation.AutomationElement]::FromHandle($procs.MainWindowHandle)
        }}
    }} else {{
        Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public class WinUserUI {{ [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow(); }}' -ErrorAction SilentlyContinue
        $fgHwnd = [WinUserUI]::GetForegroundWindow()
        if ($fgHwnd -and $fgHwnd -ne [IntPtr]::Zero) {{
            try {{
                $candidate = [System.Windows.Automation.AutomationElement]::FromHandle($fgHwnd)
                if ($candidate -and $candidate.Current.Name -ne "") {{
                    $element = $candidate
                }}
            }} catch {{}}
        }}
        if (-not $element) {{
            # Find the top visible application window
            $root = [System.Windows.Automation.AutomationElement]::RootElement
            $winCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Window)
            $windows = $root.FindAll([System.Windows.Automation.TreeScope]::Children, $winCond)
            foreach ($w in $windows) {{
                if ($w.Current.Name -ne "" -and (-not $w.Current.BoundingRectangle.IsEmpty)) {{
                    $element = $w
                    break
                }}
            }}
        }}
    }}

    if (-not $element) {{
        if ($targetTitle -ne '') {{ Write-Output '[]'; exit }}
        $element = [System.Windows.Automation.AutomationElement]::RootElement
    }}

    $condition = [System.Windows.Automation.Condition]::TrueCondition
    $rawTreeWalker = [System.Windows.Automation.TreeWalker]::ControlViewWalker

    $results = @()
    $visited = 0

    function Traverse-Element($curr, $depth) {{
        if (-not $curr -or $depth -gt {max_depth} -or $script:visited -ge {max_elements}) {{ return }}
        
        try {{
            $ctrlType = $curr.Current.ControlType.ProgrammaticName.Replace("ControlType.", "")
            if ($urlOnly) {{
                $script:visited++
                if ($ctrlType -in @('Document', 'Edit') -or $depth -eq 0) {{
                    $value = ''
                    try {{ $value = $curr.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value }} catch {{}}
                    $script:results += [PSCustomObject]@{{
                        Name = $curr.Current.Name
                        ControlType = $ctrlType
                        AutomationId = $curr.Current.AutomationId
                        IsOffscreen = $curr.Current.IsOffscreen
                        Value = $value
                    }}
                }}
                if ($ctrlType -eq 'Document' -and ($value -or $curr.Current.Name.IndexOf($targetTitle, [StringComparison]::OrdinalIgnoreCase) -ge 0)) {{ return }}
            }} else {{
            $name = $curr.Current.Name
            $autoId = $curr.Current.AutomationId
            $rect = $curr.Current.BoundingRectangle
            $isEnabled = $curr.Current.IsEnabled
            $value = ''
            try {{ $value = $curr.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value }} catch {{}}

            $interactiveTypes = @("Button", "Edit", "MenuItem", "TabItem", "CheckBox", "RadioButton", "ComboBox", "Hyperlink", "ListItem", "TreeItem", "ToolBar", "Window", "Document")
            
            if ($name -ne "" -or $autoId -ne "" -or ($interactiveTypes -contains $ctrlType)) {{
                $item = [PSCustomObject]@{{
                    Name = $name
                    ControlType = $ctrlType
                    AutomationId = $autoId
                    IsEnabled = $isEnabled
                    IsOffscreen = $curr.Current.IsOffscreen
                    Value = $value
                    BoundingBox = if ($rect.IsEmpty) {{ "" }} else {{ "$([int]$rect.X),$([int]$rect.Y),$([int]$rect.Width),$([int]$rect.Height)" }}
                }}
                $script:results += $item
                $script:visited++
            }}
            }}

            $child = $rawTreeWalker.GetFirstChild($curr)
            while ($child -and $script:visited -lt {max_elements}) {{
                Traverse-Element $child ($depth + 1)
                $child = $rawTreeWalker.GetNextSibling($child)
            }}
        }} catch {{}}
    }}

    Traverse-Element $element 0
    $results | ConvertTo-Json -Compress
    """

    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace"
        )
        out = res.stdout.strip()
        if not out:
            return []
        data = json.loads(out)
        if isinstance(data, dict):
            return [data]
        elif isinstance(data, list):
            return data
        return []
    except Exception as e:
        return [{"error": f"UI Automation inspect failed: {e}"}]

def click_element_by_name(target_name: str, target_window_title: str = None, exact=False) -> tuple:
    """
    Finds and invokes an interactive UI control by its accessible name or automation ID.
    Returns (success: bool, message: str).
    """
    safe_name=str(target_name).replace("'","''");safe_title=str(target_window_title or '').replace("'","''")
    ps_script = f"""
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    Add-Type -AssemblyName UIAutomationClient
    Add-Type -AssemblyName UIAutomationTypes
    Add-Type -AssemblyName System.Windows.Forms

    $targetName = '{safe_name}'
    $targetTitle = '{safe_title}'
    $root = $null

    if ($targetTitle -ne "") {{
        $proc = Get-Process | Where-Object {{ $_.MainWindowTitle.IndexOf($targetTitle, [StringComparison]::OrdinalIgnoreCase) -ge 0 }} | Select-Object -First 1
        if ($proc) {{
            $root = [System.Windows.Automation.AutomationElement]::FromHandle($proc.MainWindowHandle)
        }}
    }}
    if (-not $root) {{
        if ($targetTitle -ne '') {{ Write-Output 'NOT_FOUND'; exit }}
        Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public class V6Foreground {{ [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow(); }}'
        $handle = [V6Foreground]::GetForegroundWindow()
        if ($handle -eq [IntPtr]::Zero) {{ Write-Output 'NOT_FOUND'; exit }}
        $root = [System.Windows.Automation.AutomationElement]::FromHandle($handle)
    }}

    $nameCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, $targetName)
    $autoIdCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, $targetName)
    $orCond = New-Object System.Windows.Automation.OrCondition($nameCond, $autoIdCond)

    $targetEl = $root.FindFirst([System.Windows.Automation.TreeScope]::Subtree, $orCond)

    if (-not $targetEl -and {'$false' if exact else '$true'}) {{
        # Fuzzy scan
        $allCond = [System.Windows.Automation.Condition]::TrueCondition
        $allChildren = $root.FindAll([System.Windows.Automation.TreeScope]::Subtree, $allCond)
        foreach ($child in $allChildren) {{
            if ($child.Current.Name -like "*$targetName*" -or $child.Current.AutomationId -like "*$targetName*") {{
                $targetEl = $child
                break
            }}
        }}
    }}

    if ($targetEl) {{
        if ($targetEl.Current.IsOffscreen -or -not $targetEl.Current.IsEnabled) {{ Write-Output 'NOT_FOUND'; exit }}
        $invPattern = $null
        try {{
            $invPattern = $targetEl.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
        }} catch {{}}

        $rect = $targetEl.Current.BoundingRectangle
        $coordsStr = ""
        if (-not $rect.IsEmpty) {{
            $cx = [int]($rect.X + ($rect.Width / 2))
            $cy = [int]($rect.Y + ($rect.Height / 2))
            $coordsStr = "$cx,$cy"
        }}

        if ($invPattern) {{
            $invPattern.Invoke()
            Write-Output "INVOKED::$($targetEl.Current.Name)::$($targetEl.Current.ControlType.ProgrammaticName)::$coordsStr"
        }} else {{
            # Fallback to center bounding rectangle click
            if ($coordsStr -ne "") {{
                Write-Output "CLICKED_RECT::$($targetEl.Current.Name)::$coordsStr"
            }} else {{
                Write-Output "NO_PATTERN_OR_RECT"
            }}
        }}
    }} else {{
        Write-Output "NOT_FOUND"
    }}
    """

    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True, text=True, timeout=8, encoding="utf-8", errors="replace"
        )
        out = res.stdout.strip()
        if "INVOKED::" in out:
            parts = out.split("::")
            if len(parts) >= 4 and "," in parts[3]:
                try:
                    cx, cy = map(int, parts[3].split(",")[:2])
                    from helpers import visual_computer_use
                    visual_computer_use.smooth_move_mouse(cx, cy, label=f"UI: {parts[1]}")
                    visual_computer_use.overlay.show_click_ripple(cx, cy, click_type="left", label=f"UI: {parts[1]}")
                except Exception:
                    pass
            return True, f"Successfully invoked UI element '{parts[1]}' via UIAutomation Pattern ({parts[2]})."
        elif "CLICKED_RECT::" in out:
            parts = out.split("::")
            if len(parts) >= 3 and "," in parts[2]:
                try:
                    cx, cy = map(int, parts[2].split(",")[:2])
                    from helpers import visual_computer_use
                    visual_computer_use.visual_click(cx, cy, click_type="left", label=f"UI: {parts[1]}")
                except Exception as exc:
                    return False, f"UI coordinate click failed: {exc}"
            return True, f"Successfully clicked center coordinate of UI element '{parts[1]}' at ({parts[2]})."
        elif "NOT_FOUND" in out:
            return False, f"UI element matching '{target_name}' was not found in accessibility tree."
        else:
            return False, f"UI Automation action result: {out}"
    except Exception as e:
        return False, f"UI Automation click error: {e}"

def set_element_text(target_name: str, text_to_set: str, target_window_title: str = None) -> tuple:
    """
    Finds an editable UI control by name or automation ID and directly sets its value pattern.
    """
    safe_name=str(target_name).replace("'","''")
    safe_title=str(target_window_title or '').replace("'","''")
    safe_text=str(text_to_set).replace("'","''")
    ps_script = f"""
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    Add-Type -AssemblyName UIAutomationClient
    Add-Type -AssemblyName UIAutomationTypes

    $targetName = '{safe_name}'
    $textVal = '{safe_text}'
    $targetTitle = '{safe_title}'
    $root = $null

    if ($targetTitle -ne "") {{
        $proc = Get-Process | Where-Object {{ $_.MainWindowTitle.IndexOf($targetTitle, [StringComparison]::OrdinalIgnoreCase) -ge 0 }} | Select-Object -First 1
        if ($proc) {{
            $root = [System.Windows.Automation.AutomationElement]::FromHandle($proc.MainWindowHandle)
        }}
    }}
    if (-not $root) {{
        if ($targetTitle -ne '') {{ Write-Output 'NOT_FOUND'; exit }}
        Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public class V6Foreground {{ [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow(); }}'
        $handle = [V6Foreground]::GetForegroundWindow()
        if ($handle -eq [IntPtr]::Zero) {{ Write-Output 'NOT_FOUND'; exit }}
        $root = [System.Windows.Automation.AutomationElement]::FromHandle($handle)
    }}

    $nameCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, $targetName)
    $targetEl = $root.FindFirst([System.Windows.Automation.TreeScope]::Subtree, $nameCond)

    if (-not $targetEl) {{
        $allCond = [System.Windows.Automation.Condition]::TrueCondition
        $allChildren = $root.FindAll([System.Windows.Automation.TreeScope]::Subtree, $allCond)
        foreach ($child in $allChildren) {{
            if ($child.Current.Name -like "*$targetName*" -or $child.Current.AutomationId -like "*$targetName*") {{
                $targetEl = $child
                break
            }}
        }}
    }}

    if ($targetEl) {{
        try {{
            $valPattern = $targetEl.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
            if ($valPattern) {{
                $valPattern.SetValue($textVal)
                Write-Output "SET_VALUE_SUCCESS"
            }} else {{
                Write-Output "NO_VALUE_PATTERN"
            }}
        }} catch {{
            Write-Output "PATTERN_ERROR::$($_.Exception.Message)"
        }}
    }} else {{
        Write-Output "NOT_FOUND"
    }}
    """

    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True, text=True, timeout=8, encoding="utf-8", errors="replace"
        )
        out = res.stdout.strip()
        if "SET_VALUE_SUCCESS" in out:
            return True, f"Successfully set text value in UI control '{target_name}'."
        elif "NOT_FOUND" in out:
            return False, f"Editable UI element '{target_name}' not found."
        else:
            return False, f"UI Automation set value result: {out}"
    except Exception as e:
        return False, f"Error setting UI element text: {e}"
