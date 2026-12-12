"""Native background HandBrake job tool."""
name = 'transcode_movie'
description = "Queue movie or TV transcoding with HandBrakeCLI. Returns immediately; queued does not mean complete. Use status to inspect verified completion or cancel with job_id. Preserve the user's exact paths and selected preset. Blu-ray requests default to Blue-ray basic."
arguments = "action: start (default), plan, status, list, cancel. src_dir: absolute source folder. dst_root: absolute destination, defaults to user Videos. preset: exact HandBrake built-in/custom preset (DVD default; Blue-ray basic for Blu-ray). commit: false for plan only. job_id: for cancel. rf: optional quality override. Main feature (largest video) per movie folder by default; include_extras=true for all tracks. clean_name and year optional. "
def execute(args):
    from helpers.transcode_jobs import tool
    return tool(args, 'movie')
