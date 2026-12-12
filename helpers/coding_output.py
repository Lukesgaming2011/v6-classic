"""Visible completion for background coding, including questions and failures."""
def ground_verification_status(reply,checks=None):
    """Correct generated status fields using host evidence, without editing code."""
    import re
    checks=checks or {};parts=re.split(r'(```[\s\S]*?```)',str(reply or ''))
    for i in range(0,len(parts),2):
        syntax='Yes' if checks.get('syntax_checked') else 'Not verified'
        tested=bool(checks.get('behavior_tested') and checks.get('tests_run',0)>0)
        behavior=(f"Yes ({checks['tests_run']} tests ran; {'passed' if checks.get('tests_passed') else 'failed'})" if tested else 'Not run (code inspection is not a behavioral test)')
        parts[i]=re.sub(r'(?im)^(\s*[-*]?\s*\*{0,2}Syntax checked\*{0,2}\s*:\s*).+$',lambda m:m.group(1)+syntax,parts[i])
        parts[i]=re.sub(r'(?im)^(\s*[-*]?\s*\*{0,2}Behavior(?:al)? tested\*{0,2}\s*:\s*).+$',lambda m:m.group(1)+behavior,parts[i])
    return ''.join(parts)

def format_coding_result(reply, saved_path=None, checks=None, metrics=None, debug=None):
    from helpers import output_mode
    debug=output_mode.is_debug() if debug is None else debug
    text=ground_verification_status(reply,checks).strip()
    if not text:
        text='No response was returned. Please retry your request.'
    lines=['\r\033[2K\nGemma: '+text]
    if saved_path:
        lines.append('Saved: '+str(saved_path))
    if checks and debug:
        if checks.get('syntax_checked'):
            lines.append('[Verification] Python syntax passed; behavioral tests were not run.')
        else:
            lines.append('[Verification] Syntax verification unavailable or failed: '+str(checks.get('error','See verification result.')))
    if metrics:lines.append(output_mode.format_speed(metrics,debug=debug))
    return '\n'.join(lines)+'\nYou: '
