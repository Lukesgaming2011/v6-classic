"""Reject local-file success claims that have no current-turn evidence."""
import json
import re
import ntpath

PATH=re.compile(r'\b[A-Za-z]:[\\/][^<>"\r\n`|*]+?\.[A-Za-z0-9]{1,10}(?=$|[\s.,;:)\]`*])')
CLAIM=re.compile(r'\b(?:successfully (?:created|saved|moved|edited|processed|updated)|(?:i(?: have|\x27ve)?|file (?:was|has been))\s+(?:successfully\s+)?(?:created|saved|moved|edited|processed|updated)|(?:verified|confirmed|located|exists|is there|is located))\b',re.I)
ACTION=re.compile(r'\b(?:created|saved|moved|edited|processed|updated)\b',re.I)


def feedback(reply,observed,mutation_seen,runner=None):
    if not isinstance(reply,str) or not CLAIM.search(reply):return ''
    paths=list(dict.fromkeys(match.group().strip() for match in PATH.finditer(reply)))
    if not paths:return ''
    if ACTION.search(reply) and not mutation_seen:
        return 'No file-changing action was observed in this request. Do not claim a file was created, edited, moved or saved. Perform the requested action or report that it remains undone.'
    for path in paths:
        if ntpath.normcase(ntpath.normpath(path)) in observed:continue
        if runner is None:return 'The claimed file has no current observation. Use file_management stat on the exact output path before confirming it exists.'
        try:
            result=runner('file_management',{'action':'stat','path':path})
            data=result if isinstance(result,dict) else json.loads(result)
        except Exception:return 'The exact claimed output could not be checked. Report it as unverified instead of confirming success.'
        if not isinstance(data,dict) or data.get('exists') is not True or data.get('kind')!='file':
            return f'The exact claimed file was not found or could not be verified: {path}. Do not say it exists or that the task succeeded. Inspect and repair the requested output, or report the missing file.'
    return ''
